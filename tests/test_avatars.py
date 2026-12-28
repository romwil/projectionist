"""Tests for local avatar storage and validation."""

from __future__ import annotations

import importlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from projectionist.web.avatars import (
    detect_avatar_extension,
    find_local_avatar_file,
    local_avatar_api_path,
    resolve_avatar_url,
    safe_user_id,
    save_avatar_bytes,
)
from projectionist.web.rate_limit import clear_rate_limits
from projectionist.web.session_tokens import clear_session_secret_cache
from tests.owner_claim_helpers import grant_owner_claim
from tests.plex_sign_in import sign_in_plex_token


# Minimal valid PNG (1x1)
_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
    b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
)


class RemoteAvatarTests(unittest.TestCase):
    """SEC-063: a sign-in picture is fetched from the internet, never from the home network."""

    ADDRESSES = {"pictures.example": "8.8.8.8", "inside.example": "10.0.0.8"}

    def _fetch(self, url: str, handler):
        import httpx

        from projectionist.web import avatars

        asked: list[str] = []

        def answer(request):
            asked.append(str(request.url))
            return handler(request)

        real = httpx.Client

        def resolve(host, port, *_rest):
            return [(2, 1, 6, "", (self.ADDRESSES.get(host, host), port or 443))]

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch("projectionist.connectors.outbound_guard._resolve", side_effect=resolve),
            patch.object(
                avatars.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(answer), **kw)
            ),
        ):
            return avatars.cache_remote_avatar("plex-9", url, root=Path(tmp)), asked

    @staticmethod
    def _picture(_request):
        import httpx

        return httpx.Response(200, content=_PNG, headers={"content-type": "image/png"})

    def test_a_public_picture_is_kept(self) -> None:
        saved, asked = self._fetch("https://pictures.example/a.png", self._picture)
        self.assertEqual(saved, local_avatar_api_path("plex-9"))
        self.assertEqual(len(asked), 1)

    def test_an_address_inside_the_house_is_never_asked(self) -> None:
        for url in ("http://inside.example/a.png", "http://10.0.0.8/a.png", "http://169.254.169.254/a.png"):
            saved, asked = self._fetch(url, self._picture)
            self.assertIsNone(saved, url)
            self.assertEqual(asked, [], url)

    def test_a_redirect_into_the_house_is_not_followed(self) -> None:
        import httpx

        saved, asked = self._fetch(
            "https://pictures.example/a.png",
            lambda _r: httpx.Response(302, headers={"location": "http://inside.example/a.png"}),
        )
        self.assertIsNone(saved)
        self.assertEqual(asked, ["https://pictures.example/a.png"])

    def test_a_public_redirect_is_followed_but_not_forever(self) -> None:
        import httpx

        def once(request):
            if request.url.path == "/a.png":
                return httpx.Response(302, headers={"location": "/b.png"})
            return self._picture(request)

        saved, asked = self._fetch("https://pictures.example/a.png", once)
        self.assertIsNotNone(saved)
        self.assertEqual(asked[-1], "https://pictures.example/b.png")
        saved, asked = self._fetch(
            "https://pictures.example/a.png", lambda _r: httpx.Response(302, headers={"location": "/a.png"})
        )
        self.assertIsNone(saved)
        self.assertLessEqual(len(asked), 4)

    def test_an_oversized_picture_is_dropped(self) -> None:
        import httpx

        saved, _ = self._fetch(
            "https://pictures.example/a.png",
            lambda _r: httpx.Response(200, content=b"x" * (2 * 1024 * 1024 + 1), headers={"content-type": "image/png"}),
        )
        self.assertIsNone(saved)


class AvatarHelpersTests(unittest.TestCase):
    def test_safe_user_id_rejects_path_traversal(self) -> None:
        with self.assertRaises(ValueError):
            safe_user_id("../etc/passwd")
        with self.assertRaises(ValueError):
            safe_user_id("foo/bar")
        self.assertEqual(safe_user_id("plex-12345"), "plex-12345")

    def test_detect_avatar_extension_rejects_bad_types(self) -> None:
        with self.assertRaises(ValueError):
            detect_avatar_extension(b"not-an-image" * 4, "text/plain")
        with self.assertRaises(ValueError):
            detect_avatar_extension(b"tiny", "image/png")
        with self.assertRaises(ValueError):
            detect_avatar_extension(b"x" * (2 * 1024 * 1024 + 1), "image/png")

    def test_save_and_resolve_local_avatar(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            api_path = save_avatar_bytes("plex-9", _PNG, "image/png", root=root)
            self.assertEqual(api_path, local_avatar_api_path("plex-9"))
            found = find_local_avatar_file("plex-9", root=root)
            self.assertIsNotNone(found)
            self.assertTrue(found.is_file())
            self.assertEqual(
                resolve_avatar_url("plex-9", "https://plex.test/broken.jpg", root=root),
                api_path,
            )

    def test_resolve_falls_back_to_stored_remote(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertEqual(
                resolve_avatar_url("plex-1", "https://plex.test/a.jpg", root=root),
                "https://plex.test/a.jpg",
            )


class AvatarUploadApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        os.environ["PROJECTIONIST_SESSION_SECRET"] = "test-avatar-session-secret-value"
        clear_session_secret_cache()
        clear_rate_limits()
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)
        grant_owner_claim(self.client)
        path = Path(self._tmpdir.name) / "settings.json"
        path.write_text(
            json.dumps(
                {
                    "features": {"multi_user_enabled": True},
                    "auth": {"mode": "plex", "plex_login_enabled": True},
                    "llm_provider": "ollama",
                }
            ),
            encoding="utf-8",
        )
        profile = {
            "id": 99,
            "title": "Avatar User",
            "email": "avatar@example.com",
            "thumb": "https://plex.test/broken.jpg",
        }
        with patch("projectionist.web.auth.fetch_plex_account", return_value=profile), patch(
            "projectionist.web.avatars.cache_remote_avatar",
            return_value=None,
        ):
            login = sign_in_plex_token(self.client, "tok")
        self.assertEqual(login.status_code, 200)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        clear_session_secret_cache()
        clear_rate_limits()
        os.environ.pop("PROJECTIONIST_SKIP_DOTENV", None)
        os.environ.pop("LLM_PROVIDER", None)
        os.environ.pop("PROJECTIONIST_SESSION_SECRET", None)
        self._tmpdir.cleanup()

    def test_upload_avatar_rejects_non_image(self) -> None:
        resp = self.client.post(
            "/api/auth/me/avatar",
            files={"file": ("notes.txt", b"hello world " * 8, "text/plain")},
        )
        self.assertEqual(resp.status_code, 400)

    def test_upload_and_fetch_avatar(self) -> None:
        resp = self.client.post(
            "/api/auth/me/avatar",
            files={"file": ("me.png", _PNG, "image/png")},
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertTrue(body["user"]["avatar_url"].startswith("/api/auth/avatar/"))
        avatar = self.client.get(body["user"]["avatar_url"])
        self.assertEqual(avatar.status_code, 200)
        self.assertEqual(avatar.headers.get("content-type"), "image/png")


if __name__ == "__main__":
    unittest.main()
