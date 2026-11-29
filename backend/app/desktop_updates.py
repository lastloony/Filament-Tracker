"""Download verified NSIS updates from GitHub for the local desktop session."""

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from http.client import HTTPException as HTTPTransportError
import logging
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tempfile
from threading import Lock
import time
from urllib.parse import quote, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import webbrowser

from pydantic import BaseModel, Field

from app.desktop_backups import create_snapshot
from app.releases import REPOSITORY, RELEASES_URL, UpdateCheckError, latest_release, version_parts

MAX_INSTALLER_BYTES = 250 * 1024 * 1024


@dataclass(frozen=True)
class Installer:
    url: str
    size: int
    sha256: str


class InstallRequest(BaseModel):
    version: str = Field(pattern=r"^[0-9]{1,9}\.[0-9]{1,9}\.[0-9]{1,9}$")
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class ReleaseAssetRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urlsplit(newurl)
        if (url.scheme != "https" or url.netloc not in {
            "release-assets.githubusercontent.com", "objects.githubusercontent.com",
        }):
            raise UpdateCheckError("GitHub перенаправил загрузку на неожиданный адрес.")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def select_installer(tag: str, release: dict) -> Installer:
    version = re.escape(tag[1:])
    assets = release.get("assets")
    if not isinstance(assets, list):
        assets = []
    candidates = [asset for asset in assets if isinstance(asset, dict)
                  and isinstance(asset.get("name"), str)
                  and re.fullmatch(rf"Filament[. ]Tracker_{version}_x64-setup\.exe", asset["name"])
                  and asset.get("state") == "uploaded"]
    if len(candidates) != 1:
        raise UpdateCheckError("В релизе GitHub отсутствует однозначный установщик Windows x64.")
    asset = candidates[0]
    digest, size = asset.get("digest"), asset.get("size")
    if (not isinstance(digest, str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", digest)
            or type(size) is not int or not 0 < size <= MAX_INSTALLER_BYTES):
        raise UpdateCheckError("В GitHub отсутствуют данные для проверки установщика.")
    url = f"{REPOSITORY}/releases/download/{tag}/{quote(asset['name'])}"
    return Installer(url, size, digest.removeprefix("sha256:"))


def check_for_updates(current_version: str) -> dict:
    tag, release = latest_release(current_version)
    available = version_parts(tag) > version_parts(current_version)
    installer = select_installer(tag, release) if available else None
    return {
        "current_version": current_version,
        "latest_version": tag[1:],
        "update_available": available,
        "sha256": installer.sha256 if installer else None,
    }


def download_installer(installer: Installer, destination: Path) -> None:
    request = Request(installer.url, headers={"User-Agent": "Filament-Tracker"})
    digest = hashlib.sha256()
    remaining = installer.size
    deadline = time.monotonic() + 180
    with build_opener(ReleaseAssetRedirect()).open(request, timeout=15) as source:
        with destination.open("xb") as file:
            while block := source.read1(min(128 * 1024, remaining + 1)):
                remaining -= len(block)
                if remaining < 0:
                    raise UpdateCheckError("Размер установщика отличается от указанного в GitHub.")
                if time.monotonic() > deadline:
                    raise UpdateCheckError("Истекло время загрузки установщика.")
                digest.update(block)
                file.write(block)
    if remaining != 0 or digest.hexdigest() != installer.sha256:
        raise UpdateCheckError("Установщик повреждён: размер или SHA-256 не совпали.")


def launch_update(current: str, confirmed: InstallRequest, data_dir: Path) -> subprocess.Popen:
    tag, release = latest_release(current)
    if tag != f"v{confirmed.version}" or version_parts(tag) <= version_parts(current):
        raise UpdateCheckError("Доступная версия изменилась. Проверьте обновления ещё раз.")
    installer = select_installer(tag, release)
    if installer.sha256 != confirmed.sha256:
        raise UpdateCheckError("Установщик релиза изменился. Проверьте обновления ещё раз.")
    if sys.platform != "win32":
        raise UpdateCheckError("Установщик предназначен для Windows.")

    # NSIS uses the setup file after the parent application closes. Keep it in
    # a private temporary directory and leave Windows free to clean it later.
    directory = Path(tempfile.mkdtemp(prefix="filament-update-"))
    destination = directory / "Filament-Tracker-setup.exe"
    try:
        download_installer(installer, destination)
        backups = data_dir / "backups"
        backups.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
        snapshot = backups / f"before-update-{current}-to-{confirmed.version}-{stamp}.db"
        try:
            create_snapshot(data_dir / "filament.db", snapshot)
        except (OSError, sqlite3.Error) as error:
            snapshot.unlink(missing_ok=True)
            raise UpdateCheckError("Не удалось сохранить резервную копию. Установка отменена.") from error
        return subprocess.Popen(
            [str(destination)], cwd=directory,
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
        )
    except Exception:
        try:
            destination.unlink(missing_ok=True)
            directory.rmdir()
        except OSError:
            logging.warning("Could not remove the temporary update directory", exc_info=True)
        raise


def register_updates(app, desktop_user, data_dir: Path) -> None:
    from fastapi import Depends, HTTPException

    lock = Lock()
    process = None

    @app.get("/api/desktop/updates", dependencies=[Depends(desktop_user)])
    def updates():
        try:
            return check_for_updates(app.version)
        except UpdateCheckError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error

    @app.post("/api/desktop/updates/install", dependencies=[Depends(desktop_user)])
    def install(confirmed: InstallRequest):
        nonlocal process
        if not lock.acquire(blocking=False):
            raise HTTPException(status_code=409, detail="Обновление уже загружается.")
        try:
            if process is not None and process.poll() is None:
                raise HTTPException(status_code=409, detail="Установщик уже запущен.")
            process = launch_update(app.version, confirmed, data_dir)
            return {"status": "started"}
        except UpdateCheckError as error:
            raise HTTPException(status_code=503, detail=str(error)) from error
        except (OSError, sqlite3.Error, HTTPTransportError) as error:
            logging.exception("Desktop update failed")
            raise HTTPException(
                status_code=503, detail="Не удалось скачать или запустить установщик. Повторите попытку.",
            ) from error
        finally:
            lock.release()

    @app.get("/api/desktop/updates/installation", dependencies=[Depends(desktop_user)])
    def installation():
        code = process.poll() if process is not None else None
        if code is None:
            return {"status": "started"}
        return {"status": "finished" if code == 0 else "failed"}

    @app.post("/api/desktop/updates/open", dependencies=[Depends(desktop_user)])
    def open_release():
        try:
            opened = webbrowser.open(RELEASES_URL)
        except (OSError, webbrowser.Error):
            opened = False
        if not opened:
            raise HTTPException(status_code=503, detail="Не удалось открыть браузер. Откройте GitHub Releases вручную.")
        return {"status": "ok"}
