"""Stable releases published by the project's GitHub workflow."""

from http.client import HTTPException as HTTPTransportError
import json
import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

REPOSITORY = "https://github.com/lastloony/Filament-Tracker"
LATEST_API = "https://api.github.com/repos/lastloony/Filament-Tracker/releases/latest"
RELEASES_URL = f"{REPOSITORY}/releases/latest"
MAX_METADATA_BYTES = 1024 * 1024


class UpdateCheckError(Exception):
    pass


def version_parts(version: str) -> tuple[int, int, int]:
    match = re.fullmatch(r"v?([0-9]{1,9})\.([0-9]{1,9})\.([0-9]{1,9})", version)
    if match is None:
        raise UpdateCheckError("Некорректный номер версии.")
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def latest_release(current_version: str) -> tuple[str, dict]:
    request = Request(LATEST_API, headers={
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": f"Filament-Tracker/{current_version}",
    })
    try:
        with urlopen(request, timeout=8) as response:
            if response.geturl() != LATEST_API:
                raise UpdateCheckError("Неожиданный адрес источника релизов.")
            data = response.read(MAX_METADATA_BYTES + 1)
        if len(data) > MAX_METADATA_BYTES:
            raise UpdateCheckError("Ответ GitHub слишком большой. Попробуйте позже.")
        release = json.loads(data)
        if not isinstance(release, dict) or release.get("draft") or release.get("prerelease"):
            raise UpdateCheckError("GitHub вернул неподдерживаемый релиз.")
        tag = release.get("tag_name")
        if not isinstance(tag, str) or not tag.startswith("v"):
            raise UpdateCheckError("В ответе GitHub отсутствует тег версии.")
        version_parts(tag)
        return tag, release
    except HTTPError as error:
        if error.code == 404:
            raise UpdateCheckError("Последний стабильный релиз GitHub недоступен.") from error
        if error.code in (403, 429):
            raise UpdateCheckError("GitHub временно ограничил запросы. Попробуйте позже.") from error
        raise UpdateCheckError("GitHub недоступен. Попробуйте позже.") from error
    except (URLError, OSError, HTTPTransportError) as error:
        raise UpdateCheckError("Не удалось связаться с GitHub. Проверьте подключение к интернету.") from error
    except (ValueError, UnicodeError) as error:
        raise UpdateCheckError("Не удалось прочитать информацию о релизе GitHub.") from error
