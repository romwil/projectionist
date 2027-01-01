"""Unknown pages boot the app; API and file 404s stay as they were (UX-008, ARCH-010)."""

from __future__ import annotations

import importlib
import os
import tempfile
import unittest

from fastapi.testclient import TestClient

from projectionist.library.admin_execution import reset_admin_execution_for_tests


class SpaNotFoundTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        import projectionist.web.jobs as jobs

        jobs._manager = None
        reset_admin_execution_for_tests()
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        reset_admin_execution_for_tests()
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("LLM_PROVIDER", None)
        self._tmpdir.cleanup()

    def test_unknown_page_returns_the_app_shell(self) -> None:
        for path in ("/this-route-does-not-exist", "/explore/nope/deeper", "/titles/42"):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 404)
                self.assertIn("text/html", resp.headers.get("content-type", ""))
                self.assertEqual(resp.headers.get("cache-control"), "no-cache")
                self.assertNotIn('"detail"', resp.text)
                self.assertIn("<", resp.text)

    def test_admin_sub_pages_open_directly(self) -> None:
        for path in ("/admin", "/admin/home", "/admin/system/tasks", "/admin/live/channels/some-id"):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)

    def test_unknown_api_path_stays_json(self) -> None:
        for path in ("/api/does-not-exist", "/api/nope"):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 404)
                self.assertIn("application/json", resp.headers.get("content-type", ""))
                self.assertEqual(resp.json(), {"detail": "Not Found"})

    def test_missing_files_and_assets_are_not_pages(self) -> None:
        for path in ("/robots.txt", "/assets/missing-chunk.js", "/mcp/missing"):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertNotIn("text/html", resp.headers.get("content-type", ""))

    def test_post_to_unknown_page_is_not_the_shell(self) -> None:
        resp = self.client.post("/this-route-does-not-exist", json={})
        self.assertNotIn("text/html", resp.headers.get("content-type", ""))

    def test_known_routes_are_unchanged(self) -> None:
        for path in ("/chat", "/whisper", "/explore/related"):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 200)
                self.assertIn("text/html", resp.headers.get("content-type", ""))
        tour = self.client.get("/tour", follow_redirects=False)
        self.assertIn(tour.status_code, {302, 307})

    def test_login_shell_is_noindex_with_share_preview_meta(self) -> None:
        """GRO-012: invite links get a brand preview; crawlers stay out."""
        from pathlib import Path

        resp = self.client.get("/login")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.headers.get("x-robots-tag"), "noindex, nofollow")
        # Dist may be unbuilt in unit tests — assert the Vite shell source of truth.
        shell = Path(__file__).resolve().parents[1] / "frontend" / "index.html"
        html = shell.read_text(encoding="utf-8")
        self.assertIn('name="robots" content="noindex, nofollow"', html)
        self.assertIn('property="og:title" content="Projectionist"', html)
        self.assertIn('property="og:image" content="/og-card.jpg"', html)
        self.assertIn('name="description"', html)
        og = self.client.get("/og-card.png")
        self.assertEqual(og.status_code, 200)
        self.assertEqual(og.headers.get("content-type"), "image/png")
        self.assertTrue(og.content.startswith(b"\x89PNG"))
        jpg = self.client.get("/og-card.jpg")
        self.assertEqual(jpg.status_code, 200)
        self.assertEqual(jpg.headers.get("content-type"), "image/jpeg")

    def test_brand_icons_are_served_with_their_types(self) -> None:
        """design/specs/brand.md: favicon, apple-touch and maskable icons load (200)."""
        expected = {
            "/favicon.svg": ("image/svg+xml", b"<svg"),
            "/favicon.ico": ("image/x-icon", b"\x00\x00\x01\x00"),
            "/favicon-16.png": ("image/png", b"\x89PNG"),
            "/favicon-32.png": ("image/png", b"\x89PNG"),
            "/favicon-48.png": ("image/png", b"\x89PNG"),
            "/apple-touch-icon.png": ("image/png", b"\x89PNG"),
            "/icon-192.png": ("image/png", b"\x89PNG"),
            "/icon-512.png": ("image/png", b"\x89PNG"),
            "/icon-maskable-512.png": ("image/png", b"\x89PNG"),
        }
        for path, (media, magic) in expected.items():
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 200)
                self.assertTrue(resp.headers.get("content-type", "").startswith(media))
                self.assertIn(magic, resp.content[:64])

    def test_manifest_has_a_real_maskable_icon(self) -> None:
        import json
        from pathlib import Path

        manifest = json.loads(
            (Path(__file__).resolve().parents[1] / "frontend" / "public" / "manifest.webmanifest").read_text("utf-8")
        )
        maskable = [icon["src"] for icon in manifest["icons"] if icon.get("purpose") == "maskable"]
        self.assertEqual(maskable, ["/icon-maskable-512.png"])
        self.assertEqual(manifest["theme_color"], "#15110e")
        self.assertEqual(manifest["background_color"], "#15110e")

    def test_self_hosted_fonts_are_served_and_missing_fonts_stay_404(self) -> None:
        """VIS-014 / Brand v2: self-hosted woff2 fonts and OFL texts serve cleanly from /fonts/."""
        for path in (
            "/fonts/instrument-sans-latin-400-normal.woff2",
            "/fonts/big-shoulders-display-latin-700-normal.woff2",
            "/fonts/ibm-plex-mono-latin-400-normal.woff2",
            "/fonts/ibm-plex-serif-latin-400-italic.woff2",
        ):
            with self.subTest(path=path):
                resp = self.client.get(path)
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.headers.get("content-type"), "font/woff2")
                self.assertIn("immutable", resp.headers.get("cache-control", ""))
                self.assertEqual(resp.content[:4], b"wOF2")

        ofl = self.client.get("/fonts/OFL-instrument-sans.txt")
        self.assertEqual(ofl.status_code, 200)
        self.assertIn("text/plain", ofl.headers.get("content-type", ""))
        self.assertIn("SIL Open Font License", ofl.text)

        missing = self.client.get("/fonts/does-not-exist.woff2")
        self.assertEqual(missing.status_code, 404)
        self.assertNotIn("text/html", missing.headers.get("content-type", ""))

        blocked = self.client.get("/fonts/..%2Ffavicon.svg")
        self.assertEqual(blocked.status_code, 404)
        self.assertNotIn("text/html", blocked.headers.get("content-type", ""))


if __name__ == "__main__":
    unittest.main()
