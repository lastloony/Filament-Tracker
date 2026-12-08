from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app import crud, schemas
from app.auth import get_current_user
from app.database import get_db

router = APIRouter(prefix="/filaments", tags=["filaments"], dependencies=[Depends(get_current_user)])


def _get_or_404(db: Session, filament_id: int):
    filament = crud.get_filament(db, filament_id)
    if filament is None:
        raise HTTPException(status_code=404, detail="Filament not found")
    return filament


@router.get("", response_model=list[schemas.FilamentRead])
def list_filaments(
    brand: str | None = None,
    material: str | None = None,
    rating_min: int | None = Query(default=None, ge=1, le=5),
    sort: str = "created_at",
    order: str = "desc",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    return crud.list_filaments(
        db,
        brand=brand,
        material=material,
        rating_min=rating_min,
        sort=sort,
        order=order,
        limit=limit,
        offset=offset,
    )


@router.post("", response_model=schemas.FilamentRead, status_code=201)
def create_filament(data: schemas.FilamentCreate, db: Session = Depends(get_db)):
    return crud.create_filament(db, data)


@router.get("/consumption", response_model=schemas.FilamentConsumptionPage)
def list_consumption(
    filament_id: int | None = Query(default=None, gt=0),
    before_id: int | None = Query(default=None, gt=0),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    rows = crud.list_filament_consumption(db, filament_id=filament_id, before_id=before_id, limit=limit + 1)
    return {
        "items": rows[:limit],
        "next_before_id": rows[limit - 1].id if len(rows) > limit else None,
    }


@router.get("/{filament_id}", response_model=schemas.FilamentRead)
def get_filament(filament_id: int, db: Session = Depends(get_db)):
    return _get_or_404(db, filament_id)


@router.patch("/{filament_id}", response_model=schemas.FilamentRead)
def update_filament(filament_id: int, data: schemas.FilamentUpdate, db: Session = Depends(get_db)):
    filament = _get_or_404(db, filament_id)
    weights = data.model_dump(exclude_unset=True)
    total = weights.get("weight_total_g", filament.weight_total_g)
    remaining = weights.get("weight_remaining_g", filament.weight_remaining_g)
    if remaining > total:
        raise HTTPException(status_code=422, detail="Остаток не может превышать вес катушки")
    return crud.update_filament(db, filament, data)


@router.delete("/{filament_id}", status_code=204)
def delete_filament(filament_id: int, db: Session = Depends(get_db)):
    filament = _get_or_404(db, filament_id)
    crud.delete_filament(db, filament)


@router.post("/{filament_id}/consume", response_model=schemas.FilamentRead)
def consume_filament(filament_id: int, data: schemas.FilamentConsume, db: Session = Depends(get_db)):
    _get_or_404(db, filament_id)
    filament = crud.consume_filament(db, filament_id, data.weight_used_g)
    if filament is None:
        raise HTTPException(status_code=409, detail="Недостаточно пластика на катушке. Обновите список и проверьте остаток.")
    return filament


@router.post("/{filament_id}/consume-all", response_model=schemas.FilamentRead)
def consume_all_filament(filament_id: int, db: Session = Depends(get_db)):
    filament = crud.consume_filament(db, filament_id, weight_used_g=None)
    if filament is None:
        raise HTTPException(status_code=404, detail="Filament not found")
    return filament
