import hashlib
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import desktop_updates, releases

INSTALLER_BYTES = b"test installer bytes"
SHA256 = hashlib.sha256(INSTALLER_BYTES).hexdigest()


def payload(tag):
    return {
        "tag_name": tag, "draft": False, "prerelease": False,
        "assets": [{"name": f"Filament.Tracker_{tag[1:]}_x64-setup.exe", "state": "uploaded",
                    "size": len(INSTALLER_BYTES), "digest": f"sha256:{SHA256}"}],
    }


def response(data):
    body = io.BytesIO(data)
    body.geturl = lambda: releases.LATEST_API
    return body


class UpdatesTest(unittest.TestCase):
    def release(self, tag, current="0.3.8"):
        with patch("app.releases.urlopen", return_value=response(json.dumps(payload(tag)).encode())):
            return desktop_updates.check_for_updates(current)

    def test_numeric_version_ordering(self):
        available = self.release("v0.3.10")
        self.assertTrue(available["update_available"])
        self.assertEqual(available["sha256"], SHA256)
        self.assertFalse(self.release("v0.3.8")["update_available"])
        self.assertFalse(self.release("v0.3.7")["update_available"])

    def test_network_and_unavailable_release(self):
        errors = [URLError("offline"), TimeoutError(), *[HTTPError("url", code, "Error", {}, None)
                                                       for code in (403, 404, 500)]]
        for error in errors:
            with self.subTest(error=error), patch("app.releases.urlopen", side_effect=error):
                with self.assertRaises(releases.UpdateCheckError):
                    desktop_updates.check_for_updates("0.3.8")

    def test_invalid_release_or_missing_installer(self):
        for data in (b"not json", b"[]", b'{}', b'{"tag_name":"v0.4.0-beta"}',
                     b'{"tag_name":"v0.4.0","prerelease":true}', b'{"tag_name":"v0.4.0"}'):
            with self.subTest(data=data), patch("app.releases.urlopen", return_value=response(data)):
                with self.assertRaises(releases.UpdateCheckError):
                    desktop_updates.check_for_updates("0.3.8")

    def test_download_checks_hash_and_size(self):
        installer = desktop_updates.select_installer("v0.4.0", payload("v0.4.0"))
        for binary in (INSTALLER_BYTES, INSTALLER_BYTES[:-1], INSTALLER_BYTES + b"!", b"x" * installer.size):
            with self.subTest(binary=binary), tempfile.TemporaryDirectory() as temp:
                destination = Path(temp) / "setup.exe"
                with patch("app.desktop_updates.build_opener") as opener:
                    opener.return_value.open.return_value = io.BytesIO(binary)
                    if binary == INSTALLER_BYTES:
                        desktop_updates.download_installer(installer, destination)
                        self.assertEqual(destination.read_bytes(), binary)
                    else:
                        with self.assertRaises(releases.UpdateCheckError):
                            desktop_updates.download_installer(installer, destination)

    def test_download_rejects_redirect_outside_github(self):
        redirect = desktop_updates.ReleaseAssetRedirect()
        for url in ("http://release-assets.githubusercontent.com/file", "https://example.test/swap.exe"):
            with self.subTest(url=url), self.assertRaises(releases.UpdateCheckError):
                redirect.redirect_request(Request(releases.REPOSITORY), None, 302, "Found", {}, url)

    def test_replacement_after_confirmation_is_rejected(self):
        request = desktop_updates.InstallRequest(version="0.4.0", sha256="0" * 64)
        with patch("app.desktop_updates.latest_release", return_value=("v0.4.0", payload("v0.4.0"))), \
                patch("app.desktop_updates.download_installer") as download:
            with self.assertRaisesRegex(releases.UpdateCheckError, "изменился"):
                desktop_updates.launch_update("0.3.8", request, Path("unused"))
            download.assert_not_called()

    def test_failed_download_or_launch_leaves_database_intact(self):
        request = desktop_updates.InstallRequest(version="0.4.0", sha256=SHA256)
        for failure in ("download", "launch", "none"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temp:
                data = Path(temp)
                staging = data / "tmp-download"
                staging.mkdir()
                with sqlite3.connect(data / "filament.db") as connection:
                    connection.execute("CREATE TABLE stock (grams INTEGER)")
                    connection.execute("INSERT INTO stock VALUES (400)")
                connection.close()

                def download(installer, destination):
                    destination.write_bytes(INSTALLER_BYTES)
                    if failure == "download":
                        raise releases.UpdateCheckError("Повреждённый установщик")

                process = Mock(spec=subprocess.Popen)
                with patch("app.desktop_updates.sys", platform="win32"), \
                        patch("app.desktop_updates.subprocess") as processes, \
                        patch("app.desktop_updates.latest_release", return_value=("v0.4.0", payload("v0.4.0"))), \
                        patch("app.desktop_updates.tempfile.mkdtemp", return_value=str(staging)), \
                        patch("app.desktop_updates.download_installer", side_effect=download):
                    processes.DETACHED_PROCESS = 8
                    processes.CREATE_NEW_PROCESS_GROUP = 512
                    processes.Popen.return_value = process
                    if failure == "download":
                        with self.assertRaises(releases.UpdateCheckError):
                            desktop_updates.launch_update("0.3.8", request, data)
                        processes.Popen.assert_not_called()
                    elif failure == "launch":
                        processes.Popen.side_effect = OSError("could not launch NSIS")
                        with self.assertRaises(OSError):
                            desktop_updates.launch_update("0.3.8", request, data)
                    else:
                        self.assertIs(desktop_updates.launch_update("0.3.8", request, data), process)
                if failure != "none":
                    self.assertFalse(staging.exists())
                if failure != "download":
                    (snapshot,) = (data / "backups").glob("before-update-*.db")
                    self.assertEqual(self.grams(snapshot), 400)
                self.assertEqual(self.grams(data / "filament.db"), 400)

    @staticmethod
    def grams(path):
        connection = sqlite3.connect(path)
        try:
            return connection.execute("SELECT grams FROM stock").fetchone()[0]
        finally:
            connection.close()


if __name__ == "__main__":
    unittest.main()
