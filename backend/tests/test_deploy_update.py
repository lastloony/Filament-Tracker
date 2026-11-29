from contextlib import closing
import importlib.util
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("deploy_update", ROOT / "scripts/deploy-update.py")
deploy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(deploy)


class DeploymentTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.deployment = deploy.Deployment(self.root)
        self.deployment.state.mkdir()
        self.database = self.root / "filament.db"
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute("CREATE TABLE stock (grams INTEGER)")
            connection.execute("INSERT INTO stock VALUES (400)")
            connection.commit()

    def test_check_reports_current_update_and_unavailable_source(self):
        with patch.object(self.deployment, "deployed_version", return_value="0.4.9"), \
                patch.object(deploy, "latest_release") as latest, patch("builtins.print"):
            latest.return_value = "v0.4.10", {}
            self.assertEqual(self.deployment.check(), ("0.4.9", "v0.4.10"))
            latest.return_value = "v0.4.9", {}
            self.assertEqual(self.deployment.check(), ("0.4.9", None))
            latest.side_effect = deploy.UpdateCheckError("GitHub unavailable")
            with self.assertRaises(deploy.UpdateCheckError):
                self.deployment.check()

    def test_build_failure_leaves_services_and_database_running(self):
        with patch.object(self.deployment, "running"), \
                patch.object(self.deployment, "database_path", return_value=self.database), \
                patch.object(self.deployment, "compose") as compose, \
                patch.object(self.deployment, "build", side_effect=subprocess.CalledProcessError(1, "build")):
            with self.assertRaises(subprocess.CalledProcessError):
                self.deployment.apply("0.4.9", "v0.4.10")
        compose.assert_not_called()
        self.assertFalse(self.deployment.pending.exists())
        self.assertEqual(self.grams(self.database), 400)

    def test_readiness_failure_restores_database_and_running_images(self):
        self.exercise_update(fail=True)

    def test_confirmed_rollback_keeps_changes_since_update_in_separate_backup(self):
        self.exercise_update(fail=False)

    def exercise_update(self, fail):
        updated_images = deploy.image_overrides({service: f"{service}:new" for service in deploy.SERVICES})

        def build(tag, directory, project):
            candidate = directory / "candidate.json"
            deploy.write_json(candidate, updated_images)
            return candidate

        def start(overlay, version):
            if version == "0.4.10":
                with closing(sqlite3.connect(self.database)) as connection:
                    connection.execute("UPDATE stock SET grams = 200")
                    connection.commit()
                if fail:
                    raise deploy.UpdateCheckError("backend not ready")
            else:
                self.assertEqual(self.grams(self.database), 400)
                self.assertTrue(deploy.read_json(overlay)["services"]["backend"]["image"].startswith(
                    "filament-tracker-backend:rollback-"))

        with patch.object(self.deployment, "running", return_value={
                "Image": "sha256:old", "Config": {"Labels": {"com.docker.compose.project": "filament-tracker"}}}), \
                patch.object(self.deployment, "database_path", return_value=self.database), \
                patch.object(self.deployment, "compose"), patch.object(deploy, "run"), \
                patch.object(self.deployment, "build", side_effect=build), \
                patch.object(self.deployment, "start", side_effect=start) as starting, patch("builtins.print"):
            if fail:
                with self.assertRaisesRegex(deploy.UpdateCheckError, "backend not ready"):
                    self.deployment.apply("0.4.9", "v0.4.10")
            else:
                self.deployment.apply("0.4.9", "v0.4.10")
                self.assertEqual(self.grams(self.database), 200)
                self.assertEqual(deploy.read_json(self.deployment.active), updated_images)
                self.deployment.rollback()
                (backup,) = (self.root / "backups").glob("*/before-rollback.db")
                self.assertEqual(self.grams(backup), 200)

        self.assertEqual([args.args[1] for args in starting.call_args_list], ["0.4.10", "0.4.9"])
        self.assertFalse(self.deployment.pending.exists())
        self.assertFalse(self.deployment.previous.exists())
        self.assertEqual(self.grams(self.database), 400)
        (rollback,) = (self.root / "backups").glob("*/rollback.json")
        self.assertEqual(deploy.read_json(self.deployment.active), deploy.read_json(rollback))

    @staticmethod
    def grams(path):
        with closing(sqlite3.connect(path)) as connection:
            return connection.execute("SELECT grams FROM stock").fetchone()[0]
