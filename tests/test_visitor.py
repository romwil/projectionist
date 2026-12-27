"""Who is visiting: each kind of proxy, invented headers, and installs without a login."""

from __future__ import annotations

import json
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.requests import Request

from projectionist.web.ingress import (
    proxy_unknown_blocks,
    request_is_external,
    wan_interlock_blocks,
)
from projectionist.web.rate_limit import client_ip
from projectionist.web.visitor import (
    PeerMiddleware,
    clear_unrecognised_proxies,
    proxy_kind,
    unrecognised_proxy,
)
from tests.test_tunnel_external import _AppCase

PROXY = "172.18.0.5"
OUTSIDE = "8.8.8.8"
HOME = "192.168.1.20"


def _request(peer: str | None, headers: list[tuple[str, str]] | None = None) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/settings",
            "scheme": "http",
            "query_string": b"",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers or []],
            "client": (peer, 1234) if peer else None,
            "server": ("127.0.0.1", 8788),
        }
    )


def _env(kind: str = "", proxies: str = "") -> dict[str, str]:
    return {"PROJECTIONIST_PROXY_KIND": kind, "PROJECTIONIST_TRUSTED_PROXIES": proxies}


class ForwardedProxyTests(unittest.TestCase):
    def setUp(self) -> None:
        patcher = patch.dict(os.environ, _env("forwarded", PROXY))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_visitors_are_told_apart(self) -> None:
        one = _request(PROXY, [("X-Forwarded-For", OUTSIDE)])
        two = _request(PROXY, [("X-Forwarded-For", "1.1.1.1")])
        self.assertEqual(client_ip(one), OUTSIDE)
        self.assertEqual(client_ip(two), "1.1.1.1")
        self.assertTrue(request_is_external(one))

    def test_an_invented_first_hop_is_ignored(self) -> None:
        request = _request(PROXY, [("X-Forwarded-For", f"{HOME}, {OUTSIDE}")])
        self.assertEqual(client_ip(request), OUTSIDE)
        self.assertTrue(request_is_external(request))

    def test_an_invented_header_line_is_ignored(self) -> None:
        request = _request(PROXY, [("X-Forwarded-For", HOME), ("X-Forwarded-For", OUTSIDE)])
        self.assertEqual(client_ip(request), OUTSIDE)

    def test_cloudflare_headers_mean_nothing_here(self) -> None:
        request = _request(
            PROXY, [("CF-Connecting-IP", "9.9.9.9"), ("CF-Ray", "x"), ("X-Forwarded-For", OUTSIDE)]
        )
        self.assertEqual(client_ip(request), OUTSIDE)

    def test_two_trusted_proxies_in_a_row(self) -> None:
        with patch.dict(os.environ, _env("forwarded", f"{PROXY}, 10.0.0.0/24")):
            request = _request(PROXY, [("X-Forwarded-For", f"1.1.1.1, {OUTSIDE}, 10.0.0.7")])
            self.assertEqual(client_ip(request), OUTSIDE)

    def test_home_visitors_stay_home(self) -> None:
        request = _request(PROXY, [("X-Forwarded-For", HOME)])
        self.assertEqual(client_ip(request), HOME)
        self.assertFalse(request_is_external(request))
        self.assertFalse(proxy_unknown_blocks(request))

    def test_ipv6_and_ports(self) -> None:
        for value, want in (
            ("2606:4700:4700::1111", "2606:4700:4700::1111"),
            ("[2606:4700:4700::1111]:443", "2606:4700:4700::1111"),
            ("8.8.8.8:51000", OUTSIDE),
            ("::ffff:8.8.8.8", OUTSIDE),
        ):
            with self.subTest(value=value):
                request = _request(PROXY, [("X-Forwarded-For", value)])
                self.assertEqual(client_ip(request), want)
                self.assertTrue(request_is_external(request))

    def test_a_header_that_names_nobody_counts_as_outside(self) -> None:
        for value in ("unknown", f"{OUTSIDE}, junk", PROXY):
            with self.subTest(value=value):
                request = _request(PROXY, [("X-Forwarded-For", value)])
                self.assertEqual(client_ip(request), PROXY)
                self.assertTrue(request_is_external(request))

    def test_another_peer_cannot_pick_its_address(self) -> None:
        request = _request("192.168.1.66", [("X-Forwarded-For", OUTSIDE)])
        self.assertEqual(client_ip(request), "192.168.1.66")

    def test_a_direct_visit_without_headers_is_the_peer(self) -> None:
        request = _request(PROXY)
        self.assertEqual(client_ip(request), PROXY)
        self.assertFalse(request_is_external(request))


class CloudflareAndDefaultTests(unittest.TestCase):
    def test_a_trusted_list_without_a_kind_stays_cloudflare(self) -> None:
        with patch.dict(os.environ, _env("", PROXY)):
            self.assertEqual(proxy_kind(), "cloudflare")
            request = _request(
                PROXY, [("CF-Connecting-IP", OUTSIDE), ("X-Forwarded-For", "1.1.1.1")]
            )
            self.assertEqual(client_ip(request), OUTSIDE)
            self.assertTrue(request_is_external(request))

    def test_no_list_means_no_proxy(self) -> None:
        with patch.dict(os.environ, _env()):
            self.assertEqual(proxy_kind(), "none")

    def test_kind_none_ignores_the_list(self) -> None:
        with patch.dict(os.environ, _env("none", PROXY)):
            request = _request(PROXY, [("CF-Connecting-IP", OUTSIDE)])
            self.assertEqual(client_ip(request), PROXY)

    def test_an_unknown_kind_is_not_trusted_as_another(self) -> None:
        with patch.dict(os.environ, _env("nginx", PROXY)):
            self.assertEqual(proxy_kind(), "none")

    def test_an_unrecognised_proxy_naming_an_outside_visitor_is_outside(self) -> None:
        """Naming an outside address only ever takes rights away, so it is believed."""
        with patch.dict(os.environ, _env()):
            for header in ("X-Forwarded-For", "CF-Connecting-IP", "X-Real-IP"):
                with self.subTest(header=header):
                    request = _request(PROXY, [(header, OUTSIDE)])
                    self.assertTrue(request_is_external(request))
                    self.assertEqual(client_ip(request), PROXY)
            self.assertTrue(
                request_is_external(
                    _request(PROXY, [("Forwarded", f'for="{OUTSIDE}";proto=https')])
                )
            )


class LoginOffTests(unittest.TestCase):
    def test_a_stranger_through_any_unknown_proxy_is_refused(self) -> None:
        with patch.dict(os.environ, _env()):
            for headers in (
                [("X-Forwarded-For", OUTSIDE)],
                [("X-Forwarded-For", f"{HOME}, {OUTSIDE}")],
                [("CF-Connecting-IP", OUTSIDE)],
                [("Forwarded", f"for={OUTSIDE}")],
            ):
                with self.subTest(headers=headers):
                    self.assertTrue(
                        wan_interlock_blocks(_request(PROXY, headers), multi_user_enabled=False)
                    )

    def test_an_unknown_proxy_is_refused_even_when_it_claims_home(self) -> None:
        with patch.dict(os.environ, _env()):
            for header in ("X-Forwarded-For", "X-Real-IP", "Forwarded", "CF-Ray"):
                with self.subTest(header=header):
                    self.assertTrue(proxy_unknown_blocks(_request(PROXY, [(header, HOME)])))

    def test_direct_home_visits_still_work(self) -> None:
        with patch.dict(os.environ, _env()):
            for peer in ("172.17.0.1", HOME, "100.64.1.1", "127.0.0.1"):
                with self.subTest(peer=peer):
                    request = _request(peer)
                    self.assertFalse(proxy_unknown_blocks(request))
                    self.assertFalse(wan_interlock_blocks(request, multi_user_enabled=False))


class PeerMiddlewareTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        clear_unrecognised_proxies()
        self.addCleanup(clear_unrecognised_proxies)

    async def _through(self, peer: str, headers: list[tuple[str, str]]) -> Request:
        seen: list[Request] = []

        async def app(scope, receive, send) -> None:
            seen.append(Request(scope))

        await PeerMiddleware(app)(_request(peer, headers).scope, None, None)
        return seen[0]

    async def test_a_proxy_on_this_machine_works_as_before(self) -> None:
        with patch.dict(os.environ, _env()):
            home = await self._through(
                "127.0.0.1", [("X-Forwarded-For", HOME), ("X-Forwarded-Proto", "https")]
            )
            self.assertEqual(client_ip(home), HOME)
            self.assertEqual(home.url.scheme, "https")
            self.assertFalse(proxy_unknown_blocks(home))
            for loopback in ("127.0.0.1", "::1"):
                away = await self._through(loopback, [("X-Forwarded-For", OUTSIDE)])
                self.assertTrue(request_is_external(away))
                near = await self._through(loopback, [("X-Forwarded-For", HOME)])
                self.assertEqual(client_ip(near), HOME)
                self.assertFalse(proxy_unknown_blocks(near))
        self.assertIsNone(unrecognised_proxy())

    async def test_a_trusted_proxy_on_this_machine_uses_its_kind(self) -> None:
        with patch.dict(os.environ, _env("forwarded", "127.0.0.1")):
            request = await self._through(
                "127.0.0.1", [("CF-Connecting-IP", "9.9.9.9"), ("X-Forwarded-For", OUTSIDE)]
            )
            self.assertEqual(client_ip(request), OUTSIDE)
        with patch.dict(os.environ, _env("cloudflare", "127.0.0.1")):
            request = await self._through(
                "127.0.0.1", [("CF-Connecting-IP", "9.9.9.9"), ("X-Forwarded-For", OUTSIDE)]
            )
            self.assertEqual(client_ip(request), "9.9.9.9")

    async def test_an_unrecognised_proxy_is_remembered_for_the_owner(self) -> None:
        with patch.dict(os.environ, _env()):
            await self._through(PROXY, [("X-Forwarded-For", OUTSIDE)])
            self.assertEqual(
                unrecognised_proxy(), {"address": PROXY, "kind": "forwarded", "shared": False}
            )
            clear_unrecognised_proxies()
            await self._through(PROXY, [("CF-Connecting-IP", OUTSIDE), ("CF-Ray", "a")])
            self.assertEqual(
                unrecognised_proxy(), {"address": PROXY, "kind": "cloudflare", "shared": False}
            )
        with patch.dict(os.environ, _env("cloudflare", PROXY)):
            self.assertIsNone(unrecognised_proxy())

    async def test_dockers_gateway_is_pointed_out(self) -> None:
        with patch.dict(os.environ, _env()):
            await self._through("172.17.0.1", [("CF-Ray", "a")])
            self.assertEqual(
                unrecognised_proxy(),
                {"address": "172.17.0.1", "kind": "cloudflare", "shared": True},
            )

    async def test_a_public_peer_is_not_a_proxy_to_suggest(self) -> None:
        with patch.dict(os.environ, _env()):
            await self._through(OUTSIDE, [("X-Forwarded-For", HOME)])
        self.assertIsNone(unrecognised_proxy())


class _LiveAppTests(_AppCase):
    def setUp(self) -> None:
        super().setUp()
        clear_unrecognised_proxies()
        self.addCleanup(clear_unrecognised_proxies)
        self.addCleanup(os.environ.pop, "PROJECTIONIST_SETUP_STATE", None)

    def _client(self, peer: str) -> TestClient:
        return TestClient(self.app_mod.app, client=(peer, 40000))

    def _network(self) -> dict:
        return json.loads((Path(self._tmpdir.name) / "settings.json").read_text())["network"]


class LoginOffInTheAppTests(_LiveAppTests):
    def setUp(self) -> None:
        super().setUp()
        self._write_settings(multi_user=False, public_url="")
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"

    def test_a_forwarded_stranger_gets_no_settings_and_no_owner(self) -> None:
        proxy = self._client(PROXY)
        for path in ("/api/settings", "/api/auth/me", "/api/admin/owner-ops"):
            for header, value in (
                ("X-Forwarded-For", OUTSIDE),
                ("X-Forwarded-For", HOME),
                ("CF-Ray", "a"),
            ):
                with self.subTest(path=path, header=header, value=value):
                    self.assertEqual(proxy.get(path, headers={header: value}).status_code, 403)
        self.assertEqual(
            self._client(PROXY)
            .get("/api/health", headers={"X-Forwarded-For": OUTSIDE})
            .status_code,
            200,
        )

    def test_home_still_works_direct_and_through_a_named_proxy(self) -> None:
        self.assertEqual(self._client(HOME).get("/api/settings").status_code, 200)
        saved = self._client(HOME).put(
            "/api/network/proxy", json={"kind": "forwarded", "addresses": [PROXY]}
        )
        self.assertEqual(saved.status_code, 200, saved.text)
        proxy = self._client(PROXY)
        self.assertEqual(
            proxy.get("/api/settings", headers={"X-Forwarded-For": HOME}).status_code, 200
        )
        self.assertEqual(
            proxy.get("/api/settings", headers={"X-Forwarded-For": OUTSIDE}).status_code, 403
        )
        forged = proxy.get("/api/settings", headers={"X-Forwarded-For": f"{HOME}, {OUTSIDE}"})
        self.assertEqual(forged.status_code, 403)


class ProxySettingTests(_LiveAppTests):
    def setUp(self) -> None:
        super().setUp()
        self._write_settings(multi_user=False, public_url="https://films.example.com")
        os.environ["PROJECTIONIST_SETUP_STATE"] = "active"
        self.home = self._client(HOME)

    def test_the_owner_sees_the_proxy_and_names_it(self) -> None:
        from projectionist.web.owner_ops import build_needs_attention

        self._client(PROXY).get("/api/settings", headers={"X-Forwarded-For": OUTSIDE})
        state = self.home.get("/api/network/proxy").json()
        self.assertEqual(
            state["unrecognised"], {"address": PROXY, "kind": "forwarded", "shared": False}
        )
        rows = build_needs_attention(
            secrets={}, setup={}, monday={"completed_at": 1}, failed=[], proxy=state["unrecognised"]
        )
        self.assertEqual(
            [(row["id"], row["severity"]) for row in rows], [("proxy-unrecognised", "high")]
        )

        saved = self.home.put(
            "/api/network/proxy", json={"kind": "forwarded", "addresses": [PROXY]}
        ).json()
        self.assertEqual(
            (saved["kind"], saved["addresses"], saved["unrecognised"]), ("forwarded", [PROXY], None)
        )
        self.assertEqual(self._network()["public_base_url"], "https://films.example.com")
        cleared = self.home.put(
            "/api/network/proxy", json={"kind": "none", "addresses": [PROXY]}
        ).json()
        self.assertEqual((cleared["kind"], cleared["addresses"]), ("none", []))

    def test_bad_choices_are_refused(self) -> None:
        for body in (
            {"kind": "nginx", "addresses": [PROXY]},
            {"kind": "forwarded", "addresses": []},
            {"kind": "forwarded", "addresses": ["caddy"]},
            {"kind": "forwarded", "addresses": ["0.0.0.0/0"]},
            {"kind": "forwarded", "addresses": ["::/0"]},
        ):
            with self.subTest(body=body):
                self.assertEqual(self.home.put("/api/network/proxy", json=body).status_code, 400)

    def test_the_environment_wins(self) -> None:
        os.environ["PROJECTIONIST_TRUSTED_PROXIES"] = PROXY
        self.assertTrue(self.home.get("/api/network/proxy").json()["from_env"])
        body = {"kind": "none", "addresses": []}
        self.assertEqual(self.home.put("/api/network/proxy", json=body).status_code, 409)

    def test_saving_other_settings_keeps_the_proxy(self) -> None:
        self.home.put("/api/network/proxy", json={"kind": "forwarded", "addresses": [PROXY]})
        self.assertEqual(
            self.home.put("/api/settings", json={"llm_provider": "ollama"}).status_code, 200
        )
        self.assertEqual(
            (self._network()["proxy_kind"], self._network()["trusted_proxies"]),
            ("forwarded", [PROXY]),
        )


class SetupRecordsTheProxyTests(unittest.TestCase):
    def test_the_proxy_a_setup_comes_through(self) -> None:
        from projectionist.web.visitor import proxy_in_front

        self.assertEqual(
            proxy_in_front(_request(PROXY, [("X-Forwarded-For", HOME)])),
            {"address": PROXY, "kind": "forwarded"},
        )
        self.assertEqual(
            proxy_in_front(_request(PROXY, [("CF-Ray", "a")])),
            {"address": PROXY, "kind": "cloudflare"},
        )
        self.assertIsNone(proxy_in_front(_request(HOME)))
        # Docker's gateway stands in for every device that opens the port, so setup doesn't trust it unasked.
        self.assertIsNone(proxy_in_front(_request("172.17.0.1", [("X-Forwarded-For", HOME)])))
        self.assertIsNone(proxy_in_front(_request(OUTSIDE, [("X-Forwarded-For", HOME)])))


if __name__ == "__main__":
    unittest.main()
