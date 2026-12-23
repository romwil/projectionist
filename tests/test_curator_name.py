"""One curator name in member-facing copy (GRO-014)."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from projectionist.library.db import Database
from projectionist.notifications.good_news import format_good_news
from projectionist.notifications.newsletters import _persona_voice_line, member_curator
from projectionist.persona.display import GENERIC_CURATOR_NAME, curator_display_name

PROFESSOR = {"id": "academic-critic", "name": "Academic Critic", "nickname": "The Professor", "is_default": True}


class CuratorDisplayNameTests(unittest.TestCase):
    def test_rule(self) -> None:
        self.assertEqual(curator_display_name("Roger", PROFESSOR), "Roger")
        self.assertEqual(curator_display_name("Curator", PROFESSOR), "The Professor")
        self.assertEqual(curator_display_name("Curator", {"name": "Custom"}), "Custom")
        self.assertEqual(curator_display_name("Curator"), GENERIC_CURATOR_NAME)
        self.assertEqual(curator_display_name(None), GENERIC_CURATOR_NAME)

    def test_good_news_never_says_bare_curator(self) -> None:
        for preset in (None, "classic-curator", "academic-critic", "hype-scout", "steward"):
            for source in ("gap", "watchlist"):
                headline, _ = format_good_news(title="Heat", year=1995, source=source, preset_id=preset)
                self.assertNotIn("Curator", headline, (preset, source, headline))
                self.assertIn("curator", headline.lower())
                self.assertNotIn(" Your curator", headline)

    def test_good_news_keeps_owner_name(self) -> None:
        headline, _ = format_good_news(title="Heat", source="watchlist", curator_name="Ada")
        self.assertIn("Ada", headline)


class NewsletterVoiceTests(unittest.TestCase):
    def test_voice_line_uses_picker_label_not_template_name(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            voices = db.list_persona_templates()
            default = next((v for v in voices if v.get("is_default")), voices[0])
            line = _persona_voice_line(db)
        expected = default.get("nickname") or default["name"]
        self.assertTrue(line.startswith(expected), line)


class MemberCuratorTests(unittest.TestCase):
    """Each member hears their own curator, not always the household default."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "test.db")
        voices = {v["id"]: v for v in self.db.list_persona_templates()}
        self.scout = voices["enthusiastic-scout"]
        self.ledger = voices["blunt-archivist"]

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_two_members_with_different_voices_hear_different_curators(self) -> None:
        will = {"id": "u-will", "default_persona_id": self.scout["id"]}
        ada = {"id": "u-ada", "default_persona_id": self.ledger["id"]}
        will_line = _persona_voice_line(self.db, user=will)
        ada_line = _persona_voice_line(self.db, user=ada)
        self.assertTrue(will_line.startswith(self.scout["nickname"]), will_line)
        self.assertTrue(ada_line.startswith(self.ledger["nickname"]), ada_line)
        self.assertNotEqual(member_curator(self.db, will)["name"], member_curator(self.db, ada)["name"])

    def test_member_without_a_voice_gets_the_household_curator(self) -> None:
        household = _persona_voice_line(self.db)
        self.assertEqual(_persona_voice_line(self.db, user={"id": "u-none"}), household)

    def test_unknown_voice_falls_back_to_the_household_curator(self) -> None:
        household = _persona_voice_line(self.db)
        self.assertEqual(
            _persona_voice_line(self.db, user={"id": "u-x", "default_persona_id": "deleted-voice"}),
            household,
        )


if __name__ == "__main__":
    unittest.main()
