"""Update the VPS Compose deployment from a published Filament Tracker release."""

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import subprocess
import sys
import tempfile
import time
import tomllib
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.desktop_backups import create_snapshot
from app.releases import REPOSITORY, UpdateCheckError, latest_release, version_parts

SERVICES = ("backend", "frontend")


def run(*args, capture=False):
    return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE if capture else None).stdout


def write_json(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def image_overrides(images):
    return {"services": {service: {"image": image} for service, image in images.items()}}


def snapshot_database(source, destination):
    temporary = destination.with_suffix(".tmp")
    temporary.unlink(missing_ok=True)
    create_snapshot(source, temporary)
    temporary.replace(destination)


class Deployment:
    def __init__(self, root):
        self.root = root
        self.state = root / ".deploy"
        self.active = self.state / "active.json"
        self.pending = self.state / "pending.json"
        self.previous = self.state / "previous.json"

    @contextmanager
    def lock(self):
        import fcntl

        self.state.mkdir(exist_ok=True)
        with (self.state / "lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise UpdateCheckError("Уже выполняется обновление или откат.") from error
            yield

    def compose(self, *args, overlay=None, capture=False):
        files = ["-f", str(self.root / "docker-compose.yml")]
        if overlay is not None:
            files.extend(["-f", str(overlay)])
        return run("docker", "compose", "--project-directory", str(self.root), "--env-file", str(self.root / ".env"),
                   *files, *args, capture=capture)

    def deployed_version(self, overlay=None):
        command = ("exec", "-T", "frontend", "wget", "-qO-", "-T", "3")
        self.compose(*command, "http://127.0.0.1/", overlay=overlay, capture=True)
        health = self.compose(*command, "http://127.0.0.1/api/health", overlay=overlay, capture=True)
        version = self.compose(*command, "http://127.0.0.1/api/version", overlay=overlay, capture=True)
        health, version = json.loads(health), json.loads(version)
        if not isinstance(health, dict) or health.get("status") != "ok":
            raise UpdateCheckError("Backend не прошёл проверку готовности.")
        if not isinstance(version, dict) or not isinstance(version.get("version"), str):
            raise UpdateCheckError("Не удалось определить версию запущенного backend.")
        current = version["version"]
        version_parts(current)
        return current

    def start(self, overlay, expected):
        self.compose("up", "-d", "--no-build", "--pull", "never", *SERVICES, overlay=overlay)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            try:
                if self.deployed_version(overlay) == expected:
                    break
            except (subprocess.CalledProcessError, UpdateCheckError, ValueError, KeyError):
                pass
            time.sleep(2)
        else:
            raise UpdateCheckError(f"Версия {expected} не прошла проверку готовности за 60 секунд.")
        self.compose("up", "-d", "--no-build", "--pull", "never", "--wait", "--wait-timeout", "30", "caddy",
                     overlay=overlay)

    def check(self):
        current = self.deployed_version()
        tag, _ = latest_release(current)
        if version_parts(tag) <= version_parts(current):
            print(f"Установлена актуальная версия {current}. Последний релиз {tag}.")
            return current, None
        print(f"Доступно обновление с версии {current} до {tag[1:]}.", flush=True)
        return current, tag

    def running(self, service):
        container = self.compose("ps", "-q", service, capture=True).strip()
        return json.loads(run("docker", "inspect", "--type", "container", container, capture=True))[0]

    def database_path(self, backend):
        prefix = "DATABASE_URL=sqlite:///./data/"
        env = backend["Config"]["Env"]
        url = next((entry for entry in env if entry.startswith(prefix)), "")
        filename = PurePosixPath(url.removeprefix(prefix)).name
        database = self.root / "data" / filename
        expected = f"{prefix}{filename}"
        if (not re.fullmatch(r"[A-Za-z0-9_.-]+", filename) or url != expected
                or not database.is_file() or database.is_symlink()
                or not any(mount["Type"] == "bind" and mount["Destination"] == "/app/data"
                           and Path(mount["Source"]).resolve() == database.parent
                           for mount in backend["Mounts"])):
            raise UpdateCheckError("Для обновления требуется SQLite в штатном bind mount ./data.")
        if not os.access(database.parent, os.W_OK):
            raise UpdateCheckError("Каталог data должен быть доступен на запись оператору деплоя.")
        # Validate the proposed runtime as well as the currently running container.
        config = json.loads(self.compose("config", "--format", "json", capture=True))["services"]["backend"]
        if (f"DATABASE_URL={config['environment']['DATABASE_URL']}" != expected
                or not any(mount["type"] == "bind" and mount["target"] == "/app/data"
                           and Path(mount["source"]).resolve() == database.parent for mount in config["volumes"])):
            raise UpdateCheckError("Конфигурация Compose должна использовать ту же базу, что работающий backend.")
        return database

    def build(self, tag, directory, project):
        git = ("git", "-C", str(self.root))
        run(*git, "-c", "fetch.fsckObjects=true", "-c", "http.sslVerify=true", "fetch", "--no-tags",
            f"{REPOSITORY}.git", f"refs/tags/{tag}")
        commit = run(*git, "rev-parse", "--verify", "FETCH_HEAD^{commit}", capture=True).strip()
        with tempfile.TemporaryDirectory(dir=self.state) as staging:
            source = Path(staging)
            archive = source / "source.zip"
            run(*git, "archive", "--format=zip", "-o", str(archive), commit, *SERVICES)
            with ZipFile(archive) as files:
                files.extractall(source)
            backend = tomllib.loads((source / "backend/pyproject.toml").read_text(encoding="utf-8"))
            frontend = read_json(source / "frontend/package.json")
            if backend["project"]["version"] != tag[1:] or frontend["version"] != tag[1:]:
                raise UpdateCheckError("Версии исходников не совпадают с тегом GitHub Release.")
            overrides = image_overrides({s: f"{project}-{s}:{tag}-{commit[:12]}" for s in SERVICES})
            build_config = source / "build.json"
            write_json(build_config, {"services": {
                service: {**config, "build": {"context": str(source / service)}}
                for service, config in overrides["services"].items()
            }})
            self.compose("build", *SERVICES, overlay=build_config)
        candidate = directory / "candidate.json"
        write_json(candidate, overrides)
        return candidate

    def apply(self, current, tag):
        running = {service: self.running(service) for service in SERVICES}
        project = running["backend"]["Config"]["Labels"]["com.docker.compose.project"]
        database = self.database_path(running["backend"])
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        directory = self.root / "backups" / f"deploy-{stamp}"
        directory.mkdir(parents=True, mode=0o700)
        candidate = self.build(tag, directory, project)
        images = {}
        for service, container in running.items():
            images[service] = f"{project}-{service}:rollback-{stamp}"
            run("docker", "image", "tag", container["Image"], images[service])
        write_json(directory / "rollback.json", image_overrides(images))
        transaction = {"directory": str(directory), "database": str(database), "version": current}
        write_json(self.pending, transaction)

        try:
            self.compose("stop", "caddy", "frontend", "backend")
            snapshot = directory / "before-update.db"
            snapshot_database(database, snapshot)
            self.start(candidate, tag[1:])
            write_json(self.active, read_json(candidate))
            write_json(self.previous, transaction)
            self.pending.unlink()
        except (Exception, KeyboardInterrupt):
            print("Обновление прервано. Восстанавливаем прежнюю версию.", file=sys.stderr, flush=True)
            self.restore(transaction)
            self.pending.unlink()
            raise
        print(f"Установлена версия {tag[1:]}. Копия перед обновлением: {snapshot}")

    def restore(self, transaction):
        directory = Path(transaction["directory"])
        database = Path(transaction["database"])
        snapshot = directory / "before-update.db"
        overlay = directory / "rollback.json"
        self.compose("stop", "caddy", "frontend", "backend")
        before_rollback = directory / "before-rollback.db"
        if transaction.get("preserve_current") and not before_rollback.exists():
            snapshot_database(database, before_rollback)
        if snapshot.exists():
            with tempfile.TemporaryDirectory(dir=database.parent) as staging:
                restored = Path(staging) / "restore.db"
                create_snapshot(snapshot, restored)
                for suffix in ("-wal", "-shm", "-journal"):
                    Path(str(database) + suffix).unlink(missing_ok=True)
                restored.replace(database)
        self.start(overlay, transaction["version"])
        write_json(self.active, read_json(overlay))

    def rollback(self):
        if self.pending.exists():
            transaction = read_json(self.pending)
        elif self.previous.exists():
            transaction = {**read_json(self.previous), "preserve_current": True}
            write_json(self.pending, transaction)
        else:
            raise UpdateCheckError("Нет сохранённого деплоя для отката.")
        self.restore(transaction)
        if self.previous.exists() and read_json(self.previous)["directory"] == transaction["directory"]:
            self.previous.unlink()
        self.pending.unlink()
        print(f"Восстановлена версия {transaction['version']}.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "apply", "rollback"))
    args = parser.parse_args()
    deploy = Deployment(ROOT)
    try:
        with deploy.lock():
            if args.action == "rollback":
                deploy.rollback()
                return 0
            if deploy.pending.exists():
                raise UpdateCheckError("Прерван предыдущий деплой. Выполните команду rollback.")
            current, tag = deploy.check()
            if args.action == "apply" and tag:
                deploy.apply(current, tag)
    except (OSError, subprocess.CalledProcessError, sqlite3.Error, UpdateCheckError, ValueError, KeyError, KeyboardInterrupt) as error:
        print(f"Ошибка деплоя: {error}", file=sys.stderr)
        if deploy.pending.exists():
            print("Восстановление можно возобновить командой rollback.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
