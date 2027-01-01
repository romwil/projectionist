"""Verify that security headers are present on all HTTP responses."""

from __future__ import annotations

import importlib
import os
import tempfile
import unittest

from fastapi.testclient import TestClient


class SecurityHeadersTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        os.environ["DATA_DIR"] = self._tmpdir.name
        os.environ["PROJECTIONIST_SKIP_DOTENV"] = "1"
        os.environ["LLM_PROVIDER"] = "ollama"
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        self.client = TestClient(app_mod.app)

    def tearDown(self) -> None:
        import projectionist.web.jobs as jobs

        jobs._manager = None
        for key in ("PROJECTIONIST_SKIP_DOTENV", "LLM_PROVIDER", "DATA_DIR"):
            os.environ.pop(key, None)
        self._tmpdir.cleanup()

    def _get_health_headers(self) -> dict[str, str]:
        resp = self.client.get("/api/health")
        self.assertEqual(resp.status_code, 200)
        return dict(resp.headers)

    def test_x_frame_options_deny(self) -> None:
        headers = self._get_health_headers()
        self.assertEqual(headers.get("x-frame-options"), "DENY")

    def test_x_content_type_options_nosniff(self) -> None:
        headers = self._get_health_headers()
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")

    def test_x_xss_protection_disabled(self) -> None:
        headers = self._get_health_headers()
        self.assertEqual(headers.get("x-xss-protection"), "0")

    def test_content_security_policy_present(self) -> None:
        headers = self._get_health_headers()
        csp = headers.get("content-security-policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("img-src", csp)
        self.assertIn("image.tmdb.org", csp)

    def test_content_security_policy_allows_hls_mse_blob_media(self) -> None:
        """hls.js plays via MediaSource blob: URLs on <video> — CSP must allow them."""
        headers = self._get_health_headers()
        csp = headers.get("content-security-policy", "")
        self.assertIn("media-src 'self' blob:", csp)
        self.assertIn("worker-src 'self' blob:", csp)

    def test_content_security_policy_allows_no_frames_from_other_sites(self) -> None:
        headers = self._get_health_headers()
        csp = headers.get("content-security-policy", "")
        # Trailers open on TMDB in a new tab, so no page here frames another site.
        self.assertIn("frame-src 'none'", csp)
        self.assertNotIn("youtube", csp)

    def test_referrer_policy(self) -> None:
        headers = self._get_health_headers()
        self.assertEqual(
            headers.get("referrer-policy"),
            "strict-origin-when-cross-origin",
        )

    def test_permissions_policy(self) -> None:
        headers = self._get_health_headers()
        policy = headers.get("permissions-policy", "")
        self.assertIn("camera=()", policy)
        self.assertIn("microphone=(self)", policy)
        self.assertIn("geolocation=()", policy)

    def test_headers_on_api_endpoint(self) -> None:
        resp = self.client.get("/api/features")
        self.assertEqual(resp.status_code, 200)
        headers = dict(resp.headers)
        self.assertEqual(headers.get("x-frame-options"), "DENY")
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")
        self.assertIn("content-security-policy", headers)

    def test_headers_on_error_response(self) -> None:
        resp = self.client.get("/api/jobs/nonexistent-id")
        self.assertEqual(resp.status_code, 404)
        headers = dict(resp.headers)
        self.assertEqual(headers.get("x-frame-options"), "DENY")
        self.assertEqual(headers.get("x-content-type-options"), "nosniff")

    def test_all_required_headers_present(self) -> None:
        expected = {
            "x-frame-options",
            "x-content-type-options",
            "x-xss-protection",
            "content-security-policy",
            "referrer-policy",
            "permissions-policy",
        }
        headers = self._get_health_headers()
        missing = expected - set(headers.keys())
        self.assertFalse(missing, f"Missing security headers: {missing}")

    def test_openapi_docs_hidden_by_default(self) -> None:
        os.environ.pop("PROJECTIONIST_EXPOSE_OPENAPI", None)
        import projectionist.web.jobs as jobs

        jobs._manager = None
        import projectionist.web.app as app_mod

        importlib.reload(app_mod)
        client = TestClient(app_mod.app)
        for path in ("/docs", "/redoc", "/openapi.json"):
            resp = client.get(path)
            self.assertEqual(resp.status_code, 404, path)


if __name__ == "__main__":
    unittest.main()
