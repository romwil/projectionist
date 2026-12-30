"""Engine plays tell Plex where they are, so Plex keeps resume and marks watched."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from projectionist.engine.plex_report import report_engine_progress_to_plex
from projectionist.library.playback import PlaybackError

SETTINGS = SimpleNamespace(plex_url="http://192.0.2.10:32400", plex_token="server-token")


def _session(**kw):
    base = dict(rating_key="1001", user_id="member-1", duration_ms=0, library_fallback=False, plex_reported_at=0.0)
    base.update(kw)
    return SimpleNamespace(**base)


class EnginePlexReportTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        patcher = patch(
            "projectionist.library.watch_state.resolve_plex_watch_token",
            return_value={"token": "member-token", "source": "plex_token_enc"},
        )
        self.resolve = patcher.start()
        self.addCleanup(patcher.stop)

    def fetch(self, url, headers=None, timeout=None):
        self.calls.append((url, headers))
        return b"", "text/xml", 200, url

    def _params(self, i=-1):
        return {k: v[0] for k, v in parse_qs(urlparse(self.calls[i][0]).query).items()}

    def test_stop_near_the_end_sends_member_timeline(self):
        sent = report_engine_progress_to_plex(
            _session(), db=None, settings=SETTINGS, state="stopped", time_ms=5_700_000, duration_ms=6_000_000, fetch=self.fetch
        )
        self.assertTrue(sent)
        self.assertEqual(urlparse(self.calls[0][0]).path, "/:/timeline")
        p = self._params()
        self.assertEqual((p["ratingKey"], p["state"], p["time"], p["duration"]), ("1001", "stopped", "5700000", "6000000"))
        self.assertEqual(self.calls[0][1].get("X-Plex-Token"), "member-token")
        self.resolve.assert_called_once()
        self.assertEqual(self.resolve.call_args.kwargs["user_id"], "member-1")

    def test_an_end_past_the_listed_length_is_sent_as_the_end(self):
        """Plex refuses a position beyond the duration, so the title never counted as finished."""
        report_engine_progress_to_plex(
            _session(), db=None, settings=SETTINGS, state="stopped", time_ms=6_000_082, duration_ms=6_000_000, fetch=self.fetch
        )
        self.assertEqual(self._params()["time"], "6000000")

    def test_an_unknown_length_leaves_the_position_alone(self):
        report_engine_progress_to_plex(
            _session(), db=None, settings=SETTINGS, state="paused", time_ms=5000, duration_ms=0, fetch=self.fetch
        )
        self.assertEqual(self._params()["time"], "5000")

    def test_playing_reports_are_throttled_pause_is_not(self):
        s = _session()
        self.assertTrue(report_engine_progress_to_plex(s, db=None, settings=SETTINGS, state="playing", time_ms=1000, duration_ms=9000, now=100.0, fetch=self.fetch))
        self.assertFalse(report_engine_progress_to_plex(s, db=None, settings=SETTINGS, state="playing", time_ms=2000, duration_ms=9000, now=101.0, fetch=self.fetch))
        self.assertTrue(report_engine_progress_to_plex(s, db=None, settings=SETTINGS, state="paused", time_ms=2500, duration_ms=9000, now=102.0, fetch=self.fetch))
        self.assertEqual(len(self.calls), 2)

    def test_library_fallback_and_missing_plex_send_nothing(self):
        self.assertFalse(report_engine_progress_to_plex(_session(library_fallback=True), db=None, settings=SETTINGS, state="stopped", time_ms=1, duration_ms=2, fetch=self.fetch))
        self.assertFalse(report_engine_progress_to_plex(_session(), db=None, settings=SimpleNamespace(plex_url=""), state="stopped", time_ms=1, duration_ms=2, fetch=self.fetch))
        self.assertEqual(self.calls, [])

    def test_plex_error_does_not_raise(self):
        def boom(url, headers=None, timeout=None):
            raise PlaybackError("down", status_code=502)

        self.assertFalse(report_engine_progress_to_plex(_session(), db=None, settings=SETTINGS, state="stopped", time_ms=1, duration_ms=2, fetch=boom))


if __name__ == "__main__":
    unittest.main()
