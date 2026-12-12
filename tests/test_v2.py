"""V2 wire format, session renewal and measurement regression tests."""

import asyncio
import time
import unittest
from urllib.parse import urlsplit

from custom_components.dream_maker_cloud.api import (
    AccountDenied, ApplicationDenied, CloudError, DreamMakerClient, SessionDenied,
    hardware_key, parse_readings, password_digest,
)

APP = {"app_name": "test-project", "auth_key": "test-application-authorization"}
PHONE = "00000000000"
DIGEST = password_digest("test-password")


def room(device_id, now, **readings):
    return {
        "checker": {"device_id": device_id, "is_online": True},
        "checker_status": {"device_id": device_id, "is_online": True, "update_time": now, "status": readings},
    }


class Reply:
    status = 200

    def __init__(self, body):
        self.body = body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def json(self, *, content_type):
        await asyncio.sleep(0)
        return self.body


class Vendor:
    """Simulate one account on the HTTP boundary, including a room without a monitor."""

    def __init__(self):
        now = int(time.time())
        self.rooms = {
            "room-a": room("00:11:22:33:44:55", now, temp=19.5, rh=44, pm25=6, co2=765),
            "room-b": room("vendor-id-b", now, temp=20.5, rh=51, pm25=0, co2=835),
            "empty": {"checker": None},
        }
        self.login_count = 0
        self.allowed = True
        self.reads = []
        self.login_reply = None

    def get(self, url, *, params, headers, timeout, allow_redirects):
        assert not allow_redirects
        assert url.startswith("https://api.dream-maker.com:8444/APIServerV2/")
        path = urlsplit(url).path.removeprefix("/APIServerV2")
        if path == "/user/account":
            self.login_count += 1
            assert not headers and params == {**APP, "telephone": PHONE, "password_md5": DIGEST}
            if self.login_reply:
                return Reply(self.login_reply)
            return Reply({"code": 0, "data": {"app_key": f"session-{self.login_count}"}})
        assert params == ({"creatorOnly": "false"} if path == "/room/list" else None)
        self.reads.append((path, headers["app_key"]))
        if not self.allowed or headers["app_key"] != f"session-{self.login_count}":
            return Reply({"code": 5, "msg": "App无调用接口权限"})
        if path == "/room/list":
            listings = [{"room_id": k, "room_name": k} for k in self.rooms]
            listings[0]["checker"] = self.rooms[list(self.rooms)[0]]["checker"]
            return Reply({"code": 0, "data": listings})
        return Reply({"code": 0, "data": self.rooms[path.removeprefix("/room/info/")]})


class V2Tests(unittest.IsolatedAsyncioTestCase):
    async def test_discovery_and_refresh(self):
        vendor = Vendor()
        vendor.rooms["room-a"]["checker"].update(sn="DEVICE-SERIAL-1", nickname="Living room")
        client = DreamMakerClient(vendor, APP, PHONE, DIGEST)
        first, second = await client.monitors()
        self.assertEqual(first.device_id, "00:11:22:33:44:55")
        self.assertEqual(first.serial_number, "DEVICE-SERIAL-1")
        self.assertEqual((await client.readings(second))["pm25"], 0)
        self.assertEqual(vendor.login_count, 1)
        vendor.login_count += 1  # The original session has expired.
        reports = await asyncio.gather(client.readings(first), client.readings(second))
        self.assertEqual([r["co2"] for r in reports], [765, 835])
        self.assertEqual(vendor.login_count, 3)  # One renewal shared by both reads.
        vendor.allowed = False
        with self.assertRaises(SessionDenied):
            await client.readings(first)
        self.assertEqual(vendor.login_count, 4)

    async def test_auth_errors_are_distinct(self):
        vendor = Vendor()
        for message, expected in (("请输入auth_key", ApplicationDenied), ("密码错误", AccountDenied)):
            vendor.login_reply = {"code": 101, "msg": message}
            with self.assertRaises(expected):
                await DreamMakerClient(vendor, APP, PHONE, DIGEST).monitors()
        self.assertFalse(vendor.reads)

    def test_readings_freshness_and_identity(self):
        source = room("00:11:22:33:44:55", 3000, temp=-1.5, rh=0, pm25=0, co2=800)
        self.assertEqual(hardware_key("00-11-22-33-44-55"), hardware_key(source["checker"]["device_id"]))
        self.assertEqual(parse_readings(source, "001122334455", 3000), {"temp": -1.5, "rh": 0, "pm25": 0, "co2": 800})
        self.assertFalse(parse_readings(source, "001122334455", 3901))
        source["checker_status"]["status"].update(rh=101, pm25=float("nan"), co2=False)
        self.assertEqual(parse_readings(source, "001122334455", 3000), {"temp": -1.5})
        with self.assertRaises(CloudError):
            parse_readings(source, "someone-else", 3000)
        source["checker"]["is_online"] = False
        self.assertFalse(parse_readings(source, "001122334455", 3000))
