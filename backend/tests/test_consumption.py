import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

os.environ.setdefault('SECRET_KEY', 'test-only')
os.environ.setdefault('ADMIN_USERNAME', 'test')
os.environ.setdefault('ADMIN_PASSWORD_HASH', 'test-only')
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fastapi import HTTPException
from app import crud, schemas
from app.database import Base
from app.routers.filaments import consume_all_filament, consume_filament, list_consumption, update_filament
from app.routers.stats import overview, overview_by_brand

class ConsumptionTest(unittest.TestCase):
    def test_history_keeps_only_successful_consumption_and_preserves_deleted_spools(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            data = schemas.FilamentCreate(
                brand='A', material='PLA', color='White', weight_total_g=1000, weight_remaining_g=100,
            )
            spool = crud.create_filament(db, data)
            spool_id = spool.id
            other_id = crud.create_filament(db, data).id

            def history(filament_id=None, before_id=None, limit=50):
                return list_consumption(filament_id=filament_id, before_id=before_id, limit=limit, db=db)

            self.assertEqual(history()['items'], [])
            consume_filament(spool_id, schemas.FilamentConsume(weight_used_g=25), db)
            with self.assertRaises(HTTPException):
                consume_filament(spool_id, schemas.FilamentConsume(weight_used_g=76), db)
            update_filament(spool_id, schemas.FilamentUpdate(color='Black', weight_remaining_g=50), db)
            consume_all_filament(spool_id, db)
            consume_all_filament(spool_id, db)
            consume_filament(other_id, schemas.FilamentConsume(weight_used_g=10), db)

            rows = history(spool_id)['items']
            self.assertEqual(
                [(row.color, row.weight_used_g, row.weight_remaining_g) for row in rows],
                [('Black', 50, 0), ('White', 25, 75)],
            )
            page = history(limit=2)
            self.assertEqual([row.filament_id for row in page['items']], [other_id, spool_id])
            self.assertEqual([row.id for row in history(before_id=page['next_before_id'])['items']], [rows[1].id])

            crud.delete_filament(db, spool)
            self.assertEqual(history(spool_id)['items'], [])
            self.assertEqual([row.filament_id for row in history()['items']], [other_id, None, None])

    def test_concurrent_partial_and_full_consumption_share_current_stock(self):
        with TemporaryDirectory() as temp_dir:
            engine = create_engine(f"sqlite:///{Path(temp_dir, 'history.db').as_posix()}")
            try:
                Base.metadata.create_all(engine)
                with Session(engine) as db:
                    spool_id = crud.create_filament(db, schemas.FilamentCreate(
                        material='PLA', color='White', weight_total_g=1000, weight_remaining_g=100,
                    )).id

                start = Barrier(2, timeout=5)

                def consume(weight_used_g):
                    with Session(engine) as db:
                        self.assertEqual(crud.get_filament(db, spool_id).weight_remaining_g, 100)
                        start.wait()
                        return crud.consume_filament(db, spool_id, weight_used_g) is not None

                with ThreadPoolExecutor(max_workers=2) as pool:
                    partial = pool.submit(consume, 40)
                    full = pool.submit(consume, None)
                    self.assertTrue(full.result())
                    partial_succeeded = partial.result()

                with Session(engine) as db:
                    rows = crud.list_filament_consumption(db, filament_id=spool_id, before_id=None, limit=10)
                    self.assertEqual(sum(row.weight_used_g for row in rows), 100)
                    self.assertEqual(rows[0].weight_used_g, 60 if partial_succeeded else 100)
                    self.assertEqual(rows[0].weight_remaining_g, 0)
                    self.assertEqual(crud.get_filament(db, spool_id).weight_remaining_g, 0)
            finally:
                engine.dispose()

    def test_consumption(self):
        engine = create_engine('sqlite://')
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            spool = crud.create_filament(db, schemas.FilamentCreate(material='PLA', color='White', weight_total_g=1000, weight_remaining_g=100, price=900, currency='RUB'))
            spool_id = spool.id
            def consume(amount):
                return consume_filament(spool_id, schemas.FilamentConsume(weight_used_g=amount), db)
            self.assertEqual(consume(60).weight_remaining_g, 40)
            with self.assertRaises(HTTPException) as error:
                consume(60)
            self.assertEqual(error.exception.status_code, 409)
            db.refresh(spool)
            self.assertEqual(spool.weight_remaining_g, 40)
            updated = consume(40)
            self.assertEqual(updated.weight_remaining_g, 0)
            self.assertEqual(updated.weight_total_g, 1000)
            self.assertEqual(updated.price, 900)
            self.assertEqual(crud.stats_summary(db)[0], 0)
            self.assertEqual(overview(db=db).by_material_color, [])
            with self.assertRaises(HTTPException):
                consume(1)
            with self.assertRaises(HTTPException) as error:
                consume_filament(999, schemas.FilamentConsume(weight_used_g=1), db)
            self.assertEqual(error.exception.status_code, 404)
        engine.dispose()

    def test_consume_all_excludes_empty_spools_from_inventory(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        Base.metadata.create_all(engine)
        with Session(engine) as db:
            spools = [
                crud.create_filament(db, schemas.FilamentCreate(
                    brand=brand, material='PLA', color='White',
                    weight_total_g=1000, weight_remaining_g=weight, price=900, currency='RUB',
                ))
                for brand, weight in [('A', 100), ('A', 50), ('B', 30)]
            ]
            for spool in spools[1:]:
                self.assertEqual(consume_all_filament(spool.id, db).weight_remaining_g, 0)

            inventory = overview(db=db)
            self.assertEqual([(row.remaining_g, row.spool_count) for row in inventory.by_material_color], [(100, 1)])
            self.assertEqual([(row.brand, row.spool_count) for row in overview_by_brand('PLA', 'White', db)], [('A', 1)])
            self.assertEqual(inventory.reorder[0].spool_count, 1)

            for _ in range(2):
                self.assertEqual(consume_all_filament(spools[0].id, db).weight_remaining_g, 0)
            self.assertEqual(overview(db=db).by_material_color, [])
            self.assertEqual(overview(db=db).reorder[0].spool_count, 0)
            self.assertEqual(len(crud.list_filaments(db)), 3)
            self.assertEqual(crud.stats_summary(db)[2], [('RUB', 2700)])
            with self.assertRaises(HTTPException) as error:
                consume_all_filament(999, db)
            self.assertEqual(error.exception.status_code, 404)

    def test_invalid_amounts(self):
        for value in [0, -1, 1.5, True, '10']:
            with self.subTest(value=value), self.assertRaises(ValidationError):
                schemas.FilamentConsume(weight_used_g=value)
