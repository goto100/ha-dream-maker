"""Read account-owned air quality monitors from Dream Maker's V2 room API."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import hashlib
import logging
import math
import re
import time
from urllib.parse import quote

from aiohttp import ClientError, ClientSession, ClientTimeout

from .const import MAX_SAMPLE_AGE, MEASUREMENTS

BASE_URL = "https://api.dream-maker.com:8444/APIServerV2"
_LOGGER = logging.getLogger(__name__)
MAC_PATTERN = re.compile(r"[0-9a-f]{12}|(?:[0-9a-f]{2}:){5}[0-9a-f]{2}")


class CloudError(Exception):
    """A request failed or the vendor returned an invalid response."""


class TransportError(CloudError):
    """No complete HTTP response was received."""


class ApplicationDenied(CloudError):
    """The vendor rejected the installation's application authorization."""


class ApplicationConfigError(CloudError):
    """The HA installation's local application configuration could not be read."""


class AccountDenied(CloudError):
    """The vendor rejected the account credentials."""


class SessionDenied(CloudError):
    """The vendor rejected an authenticated read."""


@dataclass(frozen=True)
class Monitor:
    device_id: str
    room_id: str
    name: str
    serial_number: str | None = None


def password_digest(password: str) -> str:
    """Encode the password once in the representation expected by V2."""
    return hashlib.md5(password.encode(), usedforsecurity=False).hexdigest()[8:24]


def hardware_key(identifier: str) -> str:
    """Normalize MAC-form identifiers and preserve opaque vendor identifiers."""
    value = identifier.lower().replace("-", ":")
    if MAC_PATTERN.fullmatch(value):
        return value.replace(":", "")
    return identifier


def parse_readings(room: dict, device_id: str, now: float) -> dict[str, float]:
    """Return only measurements belonging to this monitor and a fresh sample."""
    checker, report = room.get("checker"), room.get("checker_status")
    if checker is None or report is None:
        return {}
    for section in (checker, report):
        if not isinstance(section, dict) or not section.get("device_id"):
            raise CloudError("Room response is missing a monitor identifier")
        if hardware_key(str(section["device_id"])) != hardware_key(device_id):
            raise CloudError("The room now reports a different monitor")
        if str(section.get("is_online")).lower() in ("false", "0"):
            return {}
    try:
        sampled_at = float(report["update_time"])
    except (KeyError, TypeError, ValueError, OverflowError):
        raise CloudError("Invalid monitor sample time") from None
    if not 0 <= now - sampled_at <= MAX_SAMPLE_AGE.total_seconds():
        return {}
    values = report.get("status")
    if not isinstance(values, dict):
        raise CloudError("Room response is missing monitor readings")
    result = {}
    for key in MEASUREMENTS:
        raw = values.get(key)
        if raw is None:
            continue
        try:
            if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
                raise ValueError("not a number")
            number = float(raw)
            if not math.isfinite(number) or (key != "temp" and number < 0) or (key == "rh" and number > 100):
                raise ValueError("outside the measurement range")
        except (ValueError, OverflowError):
            _LOGGER.warning("Ignoring invalid V2 measurement for %s on monitor %s", key, device_id)
            continue
        result[key] = number
    return result


class DreamMakerClient:
    def __init__(self, session: ClientSession, app: dict, username: str, digest: str):
        self._session = session
        self._app = app
        self._username = username
        self._digest = digest
        self._token: str | None = None
        self._generation = 0
        self._login_lock = asyncio.Lock()

    async def _get(self, path: str, *, params=None, token=None):
        login = path == "/user/account"
        try:
            async with self._session.get(
                BASE_URL + path, params=params, headers={"app_key": token} if token else {},
                timeout=ClientTimeout(total=15), allow_redirects=False,
            ) as response:
                if response.status in (401, 403):
                    if login:
                        raise ApplicationDenied("V2 refused the sign-in request")
                    raise SessionDenied("V2 refused the session")
                if response.status != 200:
                    raise CloudError(f"V2 returned HTTP {response.status}")
                body = await response.json(content_type=None)
        except (ClientError, TimeoutError) as err:
            # A request exception may include the full sign-in URL and its credentials.
            raise TransportError(f"Could not read V2 response ({type(err).__name__})") from None
        except ValueError:
            raise CloudError("V2 returned malformed JSON") from None

        if not isinstance(body, dict) or "code" not in body:
            raise CloudError("Invalid V2 response")
        code = str(body["code"])
        if code == "0" and body.get("data") is not None:
            return body["data"]
        message = str(body.get("msg", "")).lower().replace("_", "")
        if login:
            if code == "5" or any(word in message for word in ("authkey", "appname", "app无调用接口权限")):
                raise ApplicationDenied("V2 rejected the application authorization")
            if any(word in message for word in ("密码", "账号", "帐号", "手机号", "用户不存在", "password", "telephone")):
                raise AccountDenied("V2 rejected the phone number or password")
        elif code == "5" or any(word in message for word in ("未登录", "请先登录", "appkey", "token", "过期")):
            raise SessionDenied("V2 rejected the session")
        safe_code = code if re.fullmatch(r"-?\d{1,6}", code) else "unknown"
        raise CloudError(f"V2 returned application error {safe_code}")

    async def _authorize(self, generation: int) -> None:
        async with self._login_lock:
            if self._generation != generation:
                return
            account = await self._get("/user/account", params={
                "app_name": self._app["app_name"], "auth_key": self._app["auth_key"],
                "telephone": self._username, "password_md5": self._digest,
            })
            token = account.get("app_key") if isinstance(account, dict) else None
            if not isinstance(token, str) or not token:
                raise CloudError("V2 sign-in returned no session")
            self._token = token
            self._generation += 1

    async def _read(self, path: str, *, params=None):
        if self._token is None:
            await self._authorize(self._generation)
        generation = self._generation
        try:
            return await self._get(path, params=params, token=self._token)
        except SessionDenied:
            await self._authorize(generation)
            return await self._get(path, params=params, token=self._token)

    async def _room(self, room_id: str) -> dict:
        room = await self._read("/room/info/" + quote(room_id, safe=""))
        if not isinstance(room, dict):
            raise CloudError("Invalid V2 room response")
        return room

    async def monitors(self) -> list[Monitor]:
        rooms = await self._read("/room/list", params={"creatorOnly": "false"})
        if not isinstance(rooms, list):
            raise CloudError("Invalid V2 room list")
        found = {}
        for room in rooms:
            if not isinstance(room, dict) or room.get("room_id") in (None, ""):
                raise CloudError("V2 room has no room ID")
            room_id = str(room["room_id"])
            checker = room.get("checker")
            if not isinstance(checker, dict) or not checker.get("sn"):
                room = await self._room(room_id)
                checker = room.get("checker")
            if checker is None:
                continue
            if not isinstance(checker, dict) or not checker.get("device_id"):
                raise CloudError("V2 monitor has no device ID")
            device_id = str(checker["device_id"])
            key = hardware_key(device_id)
            if key in found and found[key].room_id != room_id:
                raise CloudError("V2 listed the same monitor in multiple rooms")
            name = checker.get("nickname") or room.get("name") or "Dream Maker"
            serial = checker.get("sn")
            found[key] = Monitor(device_id, room_id, str(name), str(serial) if serial else None)
        return list(found.values())

    async def readings(self, monitor: Monitor) -> dict[str, float]:
        room = await self._room(monitor.room_id)
        return parse_readings(room, monitor.device_id, time.time())
