"""The import exclusion must reach Radarr and Sonarr under the names they read.

Both apps ignore query parameters they don't know, so a wrong name deletes the
title without excluding it, and an import list can bring it back.
"""

from __future__ import annotations

import unittest
from typing import Callable
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from projectionist.connectors.radarr import RadarrClient
from projectionist.connectors.sonarr import SonarrClient


def _sent_request(module: str, delete: Callable[[], None]) -> tuple[str, str, dict[str, list[str]]]:
    with patch(f"projectionist.connectors.{module}.request_json", return_value={}) as request:
        delete()
    request.assert_called_once()
    url = urlsplit(request.call_args.args[0])
    return request.call_args.kwargs["method"], url.path, parse_qs(url.query)


class ArrDeleteExclusionTests(unittest.TestCase):
    def test_radarr_delete_sends_add_import_exclusion(self) -> None:
        client = RadarrClient("http://radarr.test", "key")
        for wanted, sent in ((True, "true"), (False, "false")):
            with self.subTest(add_exclusion=wanted):
                method, path, query = _sent_request(
                    "radarr",
                    lambda: client.delete_movie(7, delete_files=True, add_exclusion=wanted),
                )
                self.assertEqual((method, path), ("DELETE", "/api/v3/movie/7"))
                self.assertEqual(query, {"deleteFiles": ["true"], "addImportExclusion": [sent]})

    def test_sonarr_delete_sends_add_import_list_exclusion(self) -> None:
        client = SonarrClient("http://sonarr.test", "key")
        for wanted, sent in ((True, "true"), (False, "false")):
            with self.subTest(add_exclusion=wanted):
                method, path, query = _sent_request(
                    "sonarr",
                    lambda: client.delete_series(7, delete_files=True, add_exclusion=wanted),
                )
                self.assertEqual((method, path), ("DELETE", "/api/v3/series/7"))
                self.assertEqual(
                    query, {"deleteFiles": ["true"], "addImportListExclusion": [sent]}
                )


if __name__ == "__main__":
    unittest.main()
