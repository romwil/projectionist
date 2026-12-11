"""Live Antenna: channel logos cached on the server, uploads, and the logo fill on a scan."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).parent / "fixtures"))

from projectionist.library.db import Database  # noqa: E402
from projectionist.live_ota import store  # noqa: E402
from projectionist.live_ota.drivers import DeviceInfo, TunerChannel  # noqa: E402
from projectionist.live_ota.logos import (  # noqa: E402
    LogoError,
    fetch_logo,
    logo_file,
    public_logo_path,
    save_upload,
    sniff,
)

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def logo_server(calls: list):
    app = FastAPI()

    @app.get("/logo.png")
    def logo() -> Response:
        calls.append("png")
        return Response(PNG, media_type="image/png")

    @app.get("/logo.svg")
    def svg() -> Response:
        return Response(SVG, media_type="image/svg+xml")

    @app.get("/big.png")
    def big() -> Response:
        return Response(PNG + b"\x00" * (2 * 1024 * 1024), media_type="image/png")

    return lambda: TestClient(app)


class LogoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "logos"
        self.calls: list = []
        self.factory = logo_server(self.calls)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_sniff(self) -> None:
        self.assertEqual(sniff(PNG), ("png", "image/png"))
        self.assertEqual(sniff(b"\xff\xd8\xff\xe0rest"), ("jpg", "image/jpeg"))
        self.assertEqual(sniff(b"RIFF\x00\x00\x00\x00WEBPVP8 "), ("webp", "image/webp"))
        self.assertIsNone(sniff(SVG))

    def test_fetch_caches_for_a_week(self) -> None:
        path = fetch_logo("http://10.0.0.60:9981/logo.png", self.folder, client_factory=self.factory, now=1000.0)
        self.assertEqual(path.read_bytes(), PNG)
        fetch_logo("http://10.0.0.60:9981/logo.png", self.folder, client_factory=self.factory, now=1000.0)
        self.assertEqual(self.calls, ["png"])

    def test_refuses_svg_big_and_public(self) -> None:
        with self.assertRaises(LogoError):
            fetch_logo("http://10.0.0.60/logo.svg", self.folder, client_factory=self.factory)
        with self.assertRaises(LogoError):
            fetch_logo("http://10.0.0.60/big.png", self.folder, client_factory=self.factory)
        with self.assertRaises(LogoError):
            fetch_logo("http://203.0.113.9/logo.png", self.folder, client_factory=self.factory)
        with self.assertRaises(LogoError):
            fetch_logo("file:///etc/passwd", self.folder, client_factory=self.factory)
        fetch_logo("http://203.0.113.9/logo.png", self.folder, client_factory=self.factory, allow_public=True)

    def test_upload(self) -> None:
        value = save_upload(Path(self.tmp.name), "ota:6-1-kaaa", PNG)
        self.assertTrue(value.startswith("upload:upload-"))
        path = logo_file(None, {"logo_url": value}, Path(self.tmp.name))
        self.assertEqual(path.read_bytes(), PNG)
        with self.assertRaises(LogoError):
            save_upload(Path(self.tmp.name), "ota:6-1-kaaa", SVG)
        with self.assertRaises(LogoError):
            logo_file(None, {"logo_url": "upload:../../settings.json"}, Path(self.tmp.name))

    def test_public_path_changes_with_the_logo(self) -> None:
        a = public_logo_path("ota:6-1-kaaa", "http://10.0.0.60/a.png")
        b = public_logo_path("ota:6-1-kaaa", "http://10.0.0.60/b.png")
        self.assertTrue(a.startswith("/api/live-ota/logos/ota:6-1-kaaa?v="))
        self.assertNotEqual(a, b)


class LineupLogoTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.tmp.name) / "ota.db")
        info = DeviceInfo(driver="m3u", device_id="abc", name="Src", base_url="http://10.0.0.50", lineup_url="http://10.0.0.50/p.m3u")
        self.tuner_id = store.adopt_tuner(self.db, info)

    def tearDown(self) -> None:
        self.db.close()
        self.tmp.cleanup()

    def _merge(self, logo: str) -> None:
        store.merge_lineup(
            self.db, self.tuner_id, [TunerChannel("6.1", "KAAA", "http://10.0.0.50/s", is_hd=True, logo_url=logo)]
        )

    def test_scan_fills_a_missing_logo_but_never_an_owner_choice(self) -> None:
        self._merge("")
        channel = store.list_channels(self.db)[0]
        self.assertIsNone(channel["logo_url"])
        self._merge("http://10.0.0.50/kaaa.png")
        self.assertEqual(store.list_channels(self.db)[0]["logo_url"], "http://10.0.0.50/kaaa.png")
        store.patch_channels(self.db, [{"id": channel["id"], "logo_url": "http://10.0.0.50/mine.png"}])
        self._merge("http://10.0.0.50/other.png")
        self.assertEqual(store.list_channels(self.db)[0]["logo_url"], "http://10.0.0.50/mine.png")

    def test_viewers_get_the_cached_path(self) -> None:
        self._merge("http://10.0.0.50/kaaa.png")
        viewer = store.list_channels(self.db, viewer=True)[0]
        self.assertTrue(viewer["logo_url"].startswith("/api/live-ota/logos/"))
        self.assertNotIn("10.0.0.50", viewer["logo_url"])


if __name__ == "__main__":
    unittest.main()
