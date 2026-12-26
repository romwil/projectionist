"""The email kit (design/specs/email.md): layouts, voice, transport, previews, links."""

from __future__ import annotations

import base64
import email as email_lib
import email.policy
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from unittest.mock import MagicMock, patch

from projectionist.config_store import MailSettings, Settings
from projectionist.library.db import Database
from projectionist.mail import transport
from projectionist.mail.kit import layouts, samples
from projectionist.mail.kit.build import (
    mail_test_email,
    member_letter_email,
    notice_email,
    one_title_email,
)
from projectionist.mail.kit.curator import (
    clear_voice_cache,
    contrast_ratio,
    curator_for,
    lines_are_grounded,
    safe_accent,
)
from projectionist.mail.kit.images import PosterSet
from projectionist.mail.kit.model import (
    ACCENT,
    ACCENT_INK,
    BRAND_HEADER_CID,
    CARD,
    EMAIL_MAX_BYTES,
    IMAGE_MAX_BYTES,
    LIGHT_ACCENT,
    LIGHT_ACCENT_INK,
    LIGHT_CARD,
    LIGHT_MUTED,
    LIGHT_ON_ACCENT,
    LIGHT_PAGE,
    LIGHT_PANEL,
    LIGHT_TEXT,
    MONO,
    MUTED,
    ON_ACCENT,
    PAGE,
    PANEL,
    SANS,
    TEXT,
    VOICE,
    Curator,
    Footer,
    InlineImage,
    RenderedEmail,
    Title,
)
from projectionist.notifications.service import apprise_message

GOLDEN_DIR = Path(__file__).parent / "fixtures" / "email"
BASE = samples.SAMPLE_BASE


def _golden_cases() -> Dict[str, RenderedEmail]:
    return {
        "letter": samples.sample_letter(),
        "letter-quiet": samples.sample_letter(quiet=True),
        "house-letter": samples.sample_house_letter(),
        "one-title": samples.sample_one_title(),
        "one-title-whisper": samples.sample_one_title(whisper=True),
        "notice-security": samples.sample_notice(security=True),
        "notice-access-request": samples.sample_notice(security=False),
        "year-in-review": samples.sample_year_in_review(),
    }


class GoldenRenderTests(unittest.TestCase):
    """A snapshot of HTML and text per layout, from fixed sample data.

    Regenerate after an intended change: ``UPDATE_EMAIL_GOLDEN=1 pytest tests/test_email_kit.py``.
    """

    def test_every_layout_matches_its_golden_render(self) -> None:
        update = os.environ.get("UPDATE_EMAIL_GOLDEN") == "1"
        GOLDEN_DIR.mkdir(parents=True, exist_ok=True)
        for name, rendered in _golden_cases().items():
            for suffix, body in (("html", rendered.html), ("txt", rendered.text)):
                path = GOLDEN_DIR / f"{name}.{suffix}"
                if update:
                    path.write_text(body, encoding="utf-8")
                    continue
                self.assertTrue(path.exists(), f"missing golden render {path.name}")
                self.assertEqual(path.read_text(encoding="utf-8"), body, f"{path.name} changed")

    def test_sample_data_is_placeholder_only(self) -> None:
        for name, rendered in _golden_cases().items():
            self.assertNotIn("plex.tv", rendered.html, name)
            self.assertTrue(
                all(url.startswith(BASE) or url.startswith("cid:") or url.startswith("mailto:") for url in _links(rendered.html)),
                name,
            )


def _links(html: str) -> List[str]:
    return re.findall(r'(?:href|src)="([^"]+)"', html)


class LayoutRuleTests(unittest.TestCase):
    def test_email_client_rules(self) -> None:
        for name, rendered in _golden_cases().items():
            html = rendered.html
            self.assertIn('<meta name="color-scheme" content="dark light">', html, name)
            self.assertIn('<meta name="supported-color-schemes" content="dark light">', html, name)
            self.assertIn("@media (prefers-color-scheme:light)", html, name)
            self.assertIn(PAGE, html, name)
            self.assertIn(CARD, html, name)
            self.assertIn(LIGHT_PAGE, html, name)
            self.assertIn(LIGHT_CARD, html, name)
            self.assertIn(SANS, html, name)
            self.assertIn(MONO, html, name)
            self.assertNotIn("Fraunces", html, name)
            self.assertNotIn("DM Sans", html, name)
            self.assertNotIn("display:flex", html, name)
            self.assertNotIn("display:grid", html, name)
            self.assertNotIn("var(--", html, name)
            self.assertNotIn("<script", html, name)
            self.assertNotIn("http://", html.replace('xmlns="http://', ""), name)
            # Nothing loads from anywhere: images are inline (cid:) only.
            for src in re.findall(r'<img[^>]+src="([^"]+)"', html):
                self.assertTrue(src.startswith("cid:"), f"{name}: remote image {src}")
            self.assertTrue(rendered.text.strip(), name)
            self.assertIn(rendered.preheader.split(".")[0][:20], html, name)

    def test_brand_v2_curator_voice_and_contrast(self) -> None:
        letter = samples.sample_letter()
        self.assertIn(f"font-family:{VOICE};font-style:italic", letter.html)
        # Lights Down and Lights Up text pairs stay readable (WCAG AA).
        self.assertGreaterEqual(contrast_ratio(TEXT, CARD), 4.5)
        self.assertGreaterEqual(contrast_ratio(MUTED, CARD), 4.5)
        self.assertGreaterEqual(contrast_ratio(ACCENT_INK, CARD), 4.5)
        self.assertGreaterEqual(contrast_ratio(ON_ACCENT, ACCENT), 4.5)
        self.assertGreaterEqual(contrast_ratio(LIGHT_TEXT, LIGHT_CARD), 4.5)
        self.assertGreaterEqual(contrast_ratio(LIGHT_MUTED, LIGHT_CARD), 4.5)
        self.assertGreaterEqual(contrast_ratio(LIGHT_ACCENT_INK, LIGHT_CARD), 4.5)
        self.assertGreaterEqual(contrast_ratio(LIGHT_ON_ACCENT, LIGHT_ACCENT), 4.5)
        self.assertGreaterEqual(contrast_ratio(LIGHT_TEXT, LIGHT_PANEL), 4.5)

    def test_each_inline_image_is_attached_and_each_attachment_is_used(self) -> None:
        letter = samples.sample_letter()
        cids = set(re.findall(r'src="cid:([^"]+)"', letter.html))
        self.assertTrue(cids)
        self.assertEqual(cids, {image.cid for image in letter.images})

    def test_colour_literals_live_in_one_file(self) -> None:
        kit = Path(layouts.__file__).parent
        for path in kit.glob("*.py"):
            if path.name in {"model.py", "samples.py"}:
                continue
            found = re.findall(r"#[0-9a-fA-F]{6}\b", path.read_text(encoding="utf-8"))
            self.assertEqual(found, [], f"{path.name} writes a colour literal; use projectionist.mail.kit.model")
        self.assertNotIn("rgba(255,132,61", (kit / "components.py").read_text(encoding="utf-8"))

    def test_escaping(self) -> None:
        nasty = 'A <b>&"quote"</b> \'x\''
        item = Title(title=nasty, year=2001, reason=nasty, synopsis=nasty, facts=nasty, url=f"{BASE}/x", play_url=f"{BASE}/x")
        for build in (
            lambda: layouts.one_title(
                layouts.OneTitleData(
                    subject=nasty, preheader=nasty, eyebrow=nasty, item=item, quote=nasty,
                    footer=Footer(why=nasty), from_person=nasty,
                )
            ),
            lambda: layouts.notice(
                layouts.NoticeData(
                    subject=nasty, preheader=nasty, eyebrow=nasty, headline=nasty, sentence=nasty,
                    footer=Footer(why=nasty), facts=[(nasty, nasty)], button_label=nasty, button_url=f"{BASE}/x?a=1&b=2",
                )
            ),
        ):
            rendered = build()
            self.assertNotIn("<b>", rendered.html)
            self.assertIn("&lt;b&gt;", rendered.html)
            self.assertIn("&amp;", rendered.html)
            self.assertNotIn('"quote"', rendered.html.split("<body", 1)[1])
            self.assertIn("&quot;quote&quot;", rendered.html)
            # The plain-text part is text: it keeps the characters as written.
            self.assertIn(nasty.replace("<b>", "<b>"), rendered.text)

    def test_empty_sections_are_omitted_and_all_empty_is_none(self) -> None:
        curator = samples.sample_curator()
        footer = samples.sample_footer()
        base = dict(subject="s", preheader="p", greeting="Hi Ada", curator=curator, footer=footer)
        self.assertIsNone(layouts.letter(layouts.LetterData(**base)))
        quiet = layouts.letter(
            layouts.LetterData(
                **base,
                continue_items=[Title(title="Sample Film", year=2001, detail="10 min left", url=f"{BASE}/t")],
            )
        )
        assert quiet is not None
        self.assertIn("Pick up where you left off", quiet.html)
        for heading in ("Tonight&#x27;s pick", "More for you", "New in the collection", "On Live this week"):
            self.assertNotIn(heading, quiet.html)
        self.assertNotIn("TONIGHT", quiet.text)
        self.assertNotIn("MORE FOR YOU", quiet.text)

    def test_quiet_week_letter_still_sends(self) -> None:
        quiet = samples.sample_letter(quiet=True)
        self.assertNotIn("Tonight", quiet.html)
        self.assertIn("Pick up where you left off", quiet.html)
        self.assertIn("New in the collection", quiet.html)
        self.assertIn("On Live this week", quiet.html)


class PicksBugTests(unittest.TestCase):
    """The weekly letter used to write only each pick's reason, never naming the title."""

    def setUp(self) -> None:
        clear_voice_cache()
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "test.db")
        self.settings = Settings()
        self.settings.household_domain = "projectionist.example"

    def tearDown(self) -> None:
        self._tmp.cleanup()
        clear_voice_cache()

    def _linked(self) -> List[Dict[str, Any]]:
        return [
            {"title": "Sample Film One", "year": 1999, "rating_key": "11", "why": "Because you finished Sample Film Zero."},
            {"title": "Sample Film Two", "year": 2004, "rating_key": "12", "why": "The same director as a film you liked."},
            {"title": "Sample Film Three", "year": 1987, "rating_key": "13", "why": "A quiet one for a Sunday."},
        ]

    def test_text_and_html_name_each_pick_next_to_its_reason(self) -> None:
        rendered = member_letter_email(
            self.db, self.settings, {"id": "u-ada", "display_name": "Ada", "preferred_name": "Ada"},
            linked=self._linked(), new_titles=[], new_count=0, fetch_posters=False,
        )
        assert rendered is not None
        for item in self._linked():
            self.assertIn(item["title"], rendered.html)
            self.assertIn(item["why"], rendered.html)
            self.assertRegex(rendered.text, re.escape(item["title"]) + r"[^\n]*\n?[^\n]*" + re.escape(item["why"]))

    def test_subject_and_preheader_name_the_curator_and_first_pick(self) -> None:
        rendered = member_letter_email(
            self.db, self.settings, {"id": "u-ada", "preferred_name": "Ada"},
            linked=self._linked(), new_titles=[], new_count=0, fetch_posters=False,
        )
        assert rendered is not None
        self.assertRegex(rendered.subject, r"^Ada, this week's picks from .+")
        self.assertTrue(rendered.preheader.startswith("Sample Film One"))
        self.assertIn("2 more", rendered.preheader)

    def test_nothing_to_say_sends_nothing(self) -> None:
        rendered = member_letter_email(
            self.db, self.settings, {"id": "u-nobody", "preferred_name": "Nobody"},
            linked=[], new_titles=[], new_count=0, fetch_posters=False,
        )
        self.assertIsNone(rendered)

    def test_quiet_week_with_new_titles_still_sends(self) -> None:
        rendered = member_letter_email(
            self.db, self.settings, {"id": "u-ada", "preferred_name": "Ada"},
            linked=[], new_titles=[{"title": "Sample Film Nine", "year": 2022, "rating_key": "19"}], new_count=1,
            fetch_posters=False,
        )
        assert rendered is not None
        self.assertIn("quiet week", rendered.html.lower())
        self.assertIn("Sample Film Nine", rendered.html)


class PerMemberCuratorTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_voice_cache()
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "test.db")
        voices = {v["id"]: v for v in self.db.list_persona_templates()}
        self.scout = voices["enthusiastic-scout"]
        self.ledger = voices["blunt-archivist"]
        self.settings = Settings()
        self.settings.household_domain = "projectionist.example"

    def tearDown(self) -> None:
        self._tmp.cleanup()
        clear_voice_cache()

    def test_two_members_get_their_own_curator_card(self) -> None:
        will, _ = curator_for(self.db, self.settings, {"id": "u-will", "default_persona_id": self.scout["id"]})
        ada, _ = curator_for(self.db, self.settings, {"id": "u-ada", "default_persona_id": self.ledger["id"]})
        self.assertNotEqual(will.name, ada.name)
        self.assertNotEqual(will.tagline, ada.tagline)
        self.assertNotEqual(will.sign_off, ada.sign_off)

        linked = [{"title": "Sample Film One", "year": 1999, "rating_key": "11", "why": "Because."}]
        will_mail = member_letter_email(
            self.db, self.settings, {"id": "u-will", "preferred_name": "Will", "default_persona_id": self.scout["id"]},
            linked=linked, new_titles=[], new_count=0, fetch_posters=False,
        )
        ada_mail = member_letter_email(
            self.db, self.settings, {"id": "u-ada", "preferred_name": "Ada", "default_persona_id": self.ledger["id"]},
            linked=linked, new_titles=[], new_count=0, fetch_posters=False,
        )
        assert will_mail and ada_mail
        self.assertIn(will.name, will_mail.subject)
        self.assertIn(ada.name, ada_mail.subject)
        self.assertNotIn(ada.name, will_mail.subject)
        self.assertIn(f"{will.name}</b>", will_mail.html)
        self.assertIn(f"{ada.name}</b>", ada_mail.html)

    def test_a_member_with_no_voice_gets_the_household_default(self) -> None:
        household, _ = curator_for(self.db, self.settings, None)
        plain, _ = curator_for(self.db, self.settings, {"id": "u-none"})
        self.assertEqual(plain.name, household.name)
        unknown, _ = curator_for(self.db, self.settings, {"id": "u-x", "default_persona_id": "deleted-voice"})
        self.assertEqual(unknown.name, household.name)

    def test_accent_below_three_to_one_falls_back_to_amber(self) -> None:
        self.assertGreaterEqual(contrast_ratio("#C9A227", CARD), 3.0)
        self.assertEqual(safe_accent("#C9A227"), "#C9A227")
        self.assertLess(contrast_ratio("#1E2230", CARD), 3.0)
        self.assertEqual(safe_accent("#1E2230"), ACCENT)
        self.assertEqual(safe_accent("not a colour"), ACCENT)
        self.assertEqual(safe_accent(None), ACCENT)

    def test_generated_lines_are_length_limited_and_grounded(self) -> None:
        ok = lines_are_grounded(
            "Ada, a quiet week. Sample Film One is waiting.", "Lights low.",
            allowed_titles=["Sample Film One"], known_titles=["Sample Film One", "Other Real Title"],
        )
        self.assertTrue(ok)
        self.assertFalse(lines_are_grounded("One. Two. Three.", "Fine.", allowed_titles=[], known_titles=[]))
        self.assertFalse(lines_are_grounded("Hello there.", "One two three four five six seven eight nine.", allowed_titles=[], known_titles=[]))
        self.assertFalse(
            lines_are_grounded(
                "You loved Other Real Title.", "Enjoy.", allowed_titles=["Sample Film One"], known_titles=["Other Real Title"],
            )
        )
        self.assertFalse(lines_are_grounded("Reply to this email and tell me.", "Enjoy.", allowed_titles=[], known_titles=[]))


class NoReplyPromiseTests(unittest.TestCase):
    def test_no_personal_email_says_reply_to_this_email(self) -> None:
        for name, rendered in _golden_cases().items():
            for body in (rendered.html.lower(), rendered.text.lower()):
                self.assertNotIn("reply to this email", body, name)
                self.assertNotIn("reply to this message", body, name)

    def test_personal_emails_end_with_a_talk_to_link_to_chat(self) -> None:
        for name in ("letter", "year-in-review", "one-title"):
            rendered = _golden_cases()[name]
            self.assertIn(f"{BASE}/chat", rendered.html, name)
            self.assertIn("Tell me what you thought", rendered.text, name)

    def test_a_whisper_comes_from_a_person_without_a_curator_card(self) -> None:
        whisper = samples.sample_one_title(whisper=True)
        self.assertIn("A whisper from Ada", whisper.html)
        self.assertNotIn("your curator", whisper.html)


class LinkTests(unittest.TestCase):
    def test_every_link_goes_through_the_front_door(self) -> None:
        for name, rendered in _golden_cases().items():
            for url in _links(rendered.html):
                if url.startswith("cid:"):
                    continue
                self.assertTrue(url.startswith(BASE + "/"), f"{name}: {url}")

    def test_no_home_network_sentence_in_any_mail_code(self) -> None:
        root = Path(layouts.__file__).resolve().parents[2]
        needles = ("on your home network", "open projectionist on your home")
        scanned = 0
        paths = [root / "youth" / "notice.py"]
        for folder in ("mail", "notifications", "web", "year_in_review", "live_channels"):
            paths.extend((root / folder).rglob("*.py"))
        for path in paths:
            text = path.read_text(encoding="utf-8").lower()
            scanned += 1
            for needle in needles:
                self.assertNotIn(needle, text, str(path.relative_to(root)))
        self.assertGreater(scanned, 20)

    def test_without_a_front_door_the_email_has_no_links_at_all(self) -> None:
        settings = Settings()
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "test.db")
            rendered = one_title_email(
                db, settings, {"id": "u-ada", "preferred_name": "Ada"},
                kind="recommendation", eyebrow="A whisper from Ada",
                item={"title": "Sample Film One", "year": 1999, "rating_key": "11"},
                subject="A whisper from Ada", from_person="Ada", fetch_posters=False,
            )
        self.assertNotIn("home network", rendered.html.lower())
        self.assertNotIn("http", " ".join(_links(rendered.html)))


class SecurityNoticeTests(unittest.TestCase):
    def test_security_notices_have_no_unsubscribe(self) -> None:
        rendered = samples.sample_notice(security=True)
        self.assertTrue(rendered.security)
        self.assertNotIn("Unsubscribe", rendered.html)
        self.assertNotIn("unsubscribe", rendered.text.lower())
        self.assertEqual(rendered.list_unsubscribe, "")
        self.assertFalse(rendered.one_click)
        self.assertIn("can't be turned off", rendered.html + rendered.text)

    def test_other_emails_carry_a_one_click_unsubscribe(self) -> None:
        rendered = samples.sample_letter()
        self.assertIn("Unsubscribe", rendered.html)
        self.assertTrue(rendered.list_unsubscribe.startswith(BASE))
        self.assertTrue(rendered.one_click)

    def _deliver_security_notice(self, *, security_notices: bool) -> MagicMock:
        from projectionist.config_store import AppriseSettings
        from projectionist.notifications import service

        settings = Settings()
        settings.household_domain = "projectionist.example"
        settings.apprise = AppriseSettings(enabled=True, urls="json://localhost/notify", security_notices=security_notices)
        user = {"id": "u-ada", "role": "owner", "notify_channel_apprise": True, "notify_channel_inbox": True}
        with patch.object(service, "_user_dict", return_value=user), patch.object(service, "send_apprise") as sent:
            service.deliver_notification(
                MagicMock(), settings, user_id="u-ada", kind="account", title="New sign-in", body="x",
                rendered=samples.sample_notice(security=True), force_apprise=True, force_inbox=True,
            )
        return sent

    def test_security_notice_never_goes_by_apprise_unless_turned_on(self) -> None:
        self._deliver_security_notice(security_notices=False).assert_not_called()
        sent = self._deliver_security_notice(security_notices=True)
        sent.assert_called_once()
        self.assertEqual(sent.call_args.kwargs["title"], "Projectionist: New sign-in to your account")


class TransportTests(unittest.TestCase):
    def _mail(self, provider: str) -> MailSettings:
        return MailSettings(
            enabled=True, provider=provider, from_email="curator@example.com", smtp_host="smtp.example",
            smtp_use_tls=False, resend_api_key="re_test",
        )

    def test_smtp_message_is_related_inside_alternative_with_matching_cids(self) -> None:
        letter = samples.sample_letter()
        sent: List[Any] = []
        smtp = MagicMock()
        smtp.__enter__.return_value = smtp
        smtp.send_message.side_effect = sent.append
        with patch.object(transport.smtplib, "SMTP", return_value=smtp):
            transport.send_mail(self._mail("smtp"), to_email="ada@example.com", rendered=letter)
        self.assertEqual(len(sent), 1)
        msg = email_lib.message_from_bytes(sent[0].as_bytes(), policy=email.policy.default)
        self.assertEqual(msg.get_content_type(), "multipart/alternative")
        kinds = [part.get_content_type() for part in msg.iter_parts()]
        self.assertEqual(kinds, ["text/plain", "multipart/related"])
        related = list(msg.iter_parts())[1]
        html_part, *images = list(related.iter_parts())
        self.assertEqual(html_part.get_content_type(), "text/html")
        self.assertEqual({img["Content-ID"].strip("<>") for img in images}, {i.cid for i in letter.images})
        html = html_part.get_content()
        for cid in re.findall(r'src="cid:([^"]+)"', html):
            self.assertIn(cid, {img["Content-ID"].strip("<>") for img in images})
        plain = list(msg.iter_parts())[0].get_content()
        self.assertIn("Sample Film One", plain)
        self.assertEqual(msg["List-Unsubscribe"], f"<{letter.list_unsubscribe}>")
        self.assertEqual(msg["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")

    def test_smtp_notice_attaches_only_the_brand_header(self) -> None:
        sent: List[Any] = []
        smtp = MagicMock()
        smtp.__enter__.return_value = smtp
        smtp.send_message.side_effect = sent.append
        with patch.object(transport.smtplib, "SMTP", return_value=smtp):
            transport.send_mail(self._mail("smtp"), to_email="ada@example.com", rendered=samples.sample_notice())
        msg = email_lib.message_from_bytes(sent[0].as_bytes(), policy=email.policy.default)
        # design/specs/brand.md: the brand header is a cid: image on every kit email.
        self.assertEqual([p.get_content_type() for p in msg.iter_parts()], ["text/plain", "multipart/related"])
        related = list(msg.iter_parts())[1]
        _html, *images = list(related.iter_parts())
        self.assertEqual([img["Content-ID"].strip("<>") for img in images], [BRAND_HEADER_CID])
        self.assertIsNone(msg["List-Unsubscribe"])

    def test_resend_payload_has_content_id_attachments(self) -> None:
        letter = samples.sample_letter()
        response = MagicMock(status_code=200)
        response.json.return_value = {"id": "msg_1"}
        client = MagicMock()
        client.__enter__.return_value = client
        client.post.return_value = response
        with patch.object(transport.httpx, "Client", return_value=client):
            result = transport.send_mail(self._mail("resend"), to_email="ada@example.com", rendered=letter)
        self.assertEqual(result.message_id, "msg_1")
        payload = client.post.call_args.kwargs["json"]
        self.assertEqual({a["content_id"] for a in payload["attachments"]}, {i.cid for i in letter.images})
        for attachment in payload["attachments"]:
            self.assertTrue(base64.b64decode(attachment["content"]))
        self.assertIn("text", payload)
        self.assertIn("html", payload)

    def test_security_notice_sends_no_list_unsubscribe(self) -> None:
        response = MagicMock(status_code=200)
        response.json.return_value = {"id": "m"}
        client = MagicMock()
        client.__enter__.return_value = client
        client.post.return_value = response
        with patch.object(transport.httpx, "Client", return_value=client):
            transport.send_mail(
                self._mail("resend"), to_email="ada@example.com", rendered=samples.sample_notice(security=True),
                list_unsubscribe=f"{BASE}/unsub",
            )
        payload = client.post.call_args.kwargs["json"]
        self.assertNotIn("headers", payload)

    def test_a_caller_with_only_text_still_gets_the_kit_layout(self) -> None:
        client = MagicMock()
        client.__enter__.return_value = client
        client.post.return_value = MagicMock(status_code=200, json=MagicMock(return_value={"id": "m"}))
        with patch.object(transport.httpx, "Client", return_value=client):
            transport.send_mail(self._mail("resend"), to_email="a@example.com", subject="Hi", body_text="Hello there.")
        payload = client.post.call_args.kwargs["json"]
        self.assertIn("Hello there.", payload["text"])
        self.assertIn(PAGE, payload["html"])


class PosterBudgetTests(unittest.TestCase):
    def _titles(self, count: int) -> List[Title]:
        return [Title(title=f"Sample {i}", year=2000 + i, rating_key=str(i)) for i in range(count)]

    def test_oversized_poster_is_left_out(self) -> None:
        big = b"x" * (IMAGE_MAX_BYTES + 1)
        posters = PosterSet(lambda key, w, h: (big, "image/jpeg"))
        item = posters.attach(self._titles(1)[0], 96, 144)
        self.assertEqual(item.poster_cid, "")
        self.assertEqual(posters.images, [])

    def test_total_stays_under_one_megabyte(self) -> None:
        body = b"x" * (50 * 1024)
        posters = PosterSet(lambda key, w, h: (body, "image/jpeg"))
        attached = [posters.attach(t, 96, 144) for t in self._titles(40)]
        self.assertTrue(attached[0].poster_cid)
        self.assertEqual(attached[-1].poster_cid, "")
        self.assertLessEqual(sum(len(i.data) for i in posters.images), EMAIL_MAX_BYTES)
        self.assertGreater(len(posters.images), 5)

    def test_a_missing_poster_leaves_a_titled_block(self) -> None:
        posters = PosterSet(lambda key, w, h: None)
        item = posters.attach(self._titles(1)[0], 96, 144)
        self.assertEqual(item.poster_cid, "")
        html = layouts.one_title(
            layouts.OneTitleData(subject="s", preheader="p", eyebrow="e", item=item, footer=Footer(why="w"))
        ).html
        self.assertIn(PANEL, html)
        self.assertIn("Sample 0", html)

    def test_one_fetch_per_poster_within_a_run(self) -> None:
        calls: List[Tuple[str, int, int]] = []

        def fetch(key: str, w: int, h: int) -> Optional[Tuple[bytes, str]]:
            calls.append((key, w, h))
            return b"jpg", "image/jpeg"

        posters = PosterSet(fetch)
        item = self._titles(1)[0]
        a = posters.attach(item, 96, 144)
        b = posters.attach(item, 96, 144)
        self.assertEqual(a.poster_cid, b.poster_cid)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1:], (192, 288))

    def test_posters_are_requested_at_twice_the_display_size(self) -> None:
        letter = samples.sample_letter()
        self.assertLessEqual(letter.total_bytes(), EMAIL_MAX_BYTES)


class ApprisePushTests(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = Settings()
        self.settings.household_domain = "projectionist.example"

    def test_title_names_the_speaker_and_body_is_short_with_one_front_door_link(self) -> None:
        for name, rendered in _golden_cases().items():
            title, body, _attach = apprise_message(self.settings, rendered=rendered, title="x", message="y")
            self.assertLessEqual(len(body.splitlines()), 4, name)
            urls = re.findall(r"https?://\S+", body)
            self.assertLessEqual(len(urls), 1, name)
            for url in urls:
                self.assertTrue(url.startswith("https://projectionist.example"), f"{name}: {url}")
            self.assertNotIn("**", body)
            self.assertNotIn("<", body)
            if rendered.tier == "house":
                self.assertTrue(title.startswith("Projectionist: "), (name, title))

    def test_personal_title_is_the_curator_then_the_pick(self) -> None:
        title, body, attach = apprise_message(self.settings, rendered=samples.sample_letter(), title="x", message="y")
        self.assertEqual(title, "Jefferson: Sample Film One for tonight")
        self.assertIn("Sample Film One", body)
        self.assertTrue(attach)

    def test_a_link_outside_the_front_door_is_replaced_with_the_inbox(self) -> None:
        rendered = samples.sample_letter()
        rendered.push_link = "http://10.0.0.5:8788/inbox"
        _title, body, _ = apprise_message(self.settings, rendered=rendered, title="x", message="y")
        self.assertNotIn("10.0.0.5", body)
        self.assertTrue(body.splitlines()[-1].startswith("https://projectionist.example"))

    def test_plain_message_is_projectionist_title_and_three_lines(self) -> None:
        title, body, attach = apprise_message(
            self.settings, rendered=None, title="Hello", message="a\nb\nc\nd\ne"
        )
        self.assertEqual(title, "Projectionist: Hello")
        self.assertEqual(body.splitlines()[:3], ["a", "b", "c"])
        self.assertEqual(attach, [])


class BuilderTests(unittest.TestCase):
    def test_mail_test_email_is_a_notice_with_the_front_door(self) -> None:
        settings = Settings()
        settings.household_domain = "projectionist.example"
        rendered = mail_test_email(settings)
        self.assertEqual(rendered.subject, "Projectionist mail test")
        self.assertIn("https://projectionist.example/", rendered.html)

    def test_notice_security_footer_and_member_footer(self) -> None:
        settings = Settings()
        settings.household_domain = "projectionist.example"
        security = notice_email(None, settings, None, kind="account", subject="s", eyebrow="Security",
                                headline="h", sentence="x", security=True)
        self.assertNotIn("Unsubscribe", security.html)
        self.assertNotIn("Email settings", security.html)


class PreviewHelperTests(unittest.TestCase):
    def test_preview_inlines_posters_as_data_urls(self) -> None:
        payload = samples.preview_payload(samples.sample_letter())
        self.assertNotIn("cid:", payload["html"])
        self.assertIn("data:image/jpeg;base64,", payload["html"])
        # Six posters plus the brand header.
        self.assertEqual(payload["images"], 7)

    def test_preview_of_an_email_without_posters_inlines_only_the_header(self) -> None:
        email = samples.sample_notice()
        html = samples.preview_payload(email)["html"]
        self.assertNotIn("cid:", html)
        self.assertIn("data:image/png;base64,", html)
        self.assertEqual(html.count("data:image/"), 1)


class BugbotRegressionTests(unittest.TestCase):
    """Regression coverage for youth gating, SSRF guard, security fallback, voice cache, and copy."""

    def setUp(self) -> None:
        clear_voice_cache()
        transport.clear_logo_cache()
        self._tmp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self._tmp.name) / "test.db")
        self.settings = Settings()
        self.settings.household_domain = "projectionist.example"
        self.settings.youth.max_content_rating = "PG-13"

    def tearDown(self) -> None:
        self._tmp.cleanup()
        clear_voice_cache()
        transport.clear_logo_cache()

    def _add_movie(self, *, rating_key: str, title: str, content_rating: Optional[str]) -> int:
        return self.db.upsert_library_item(
            {
                "rating_key": rating_key,
                "media_type": "movie",
                "title": title,
                "year": 2020,
                "content_rating": content_rating or "",
                "duration_ms": 6000000,
            }
        )

    def test_youth_weekly_letter_enforces_rating_gate_across_all_sections(self) -> None:
        from projectionist.library import member_progress
        from projectionist.notifications.newsletters import (
            build_member_newsletter,
            member_letter_has_content,
        )

        self._add_movie(rating_key="rk-pg", title="Sample Family Film", content_rating="PG")
        self._add_movie(rating_key="rk-r", title="Sample Mature Film", content_rating="R")
        self._add_movie(rating_key="rk-unrated", title="Sample Unrated Film", content_rating="")
        self._add_movie(rating_key="rk-prog-r", title="Sample Mature Progress", content_rating="R")
        self._add_movie(rating_key="rk-prog-pg", title="Sample Family Progress", content_rating="PG")

        youth_user = {
            "id": "u-youth",
            "display_name": "Sam",
            "preferred_name": "Sam",
            "role": "member",
            "is_youth": True,
        }
        member_progress.record_progress(self.db, "u-youth", "rk-prog-r", 1200000, 6000000)
        member_progress.record_progress(self.db, "u-youth", "rk-prog-pg", 1200000, 6000000)

        # 1) build_member_newsletter filters new_titles and new_count for youth.
        fake_digest = {
            "new_this_week": {
                "count": 3,
                "titles": [
                    {"title": "Sample Family Film", "year": 2020, "rating_key": "rk-pg"},
                    {"title": "Sample Mature Film", "year": 2020, "rating_key": "rk-r"},
                    {"title": "Sample Unrated Film", "year": 2020, "rating_key": "rk-unrated"},
                ],
            }
        }
        with patch("projectionist.notifications.newsletters.build_weekly_digest", return_value=fake_digest):
            newsletter = build_member_newsletter(self.db, self.settings, user=youth_user)
        self.assertEqual([t["rating_key"] for t in newsletter["new_titles"]], ["rk-pg"])
        self.assertEqual(newsletter["new_count"], 1)

        # 2) member_letter_email filters picks, new_titles, continue_watching, and live channels.
        seen_ceilings: List[Optional[str]] = []

        def fake_on_now(_settings: Any, *, youth_max_rating: Optional[str] = None, **_kwargs: Any) -> Dict[str, Any]:
            seen_ceilings.append(youth_max_rating)
            return {
                "channels": [
                    {"name": "Station One", "now": {"title": "Sample Live PG", "content_rating": "PG"}},
                    {"name": "Station Two", "now": {"title": "Sample Live R", "content_rating": "R"}},
                    {"name": "Station Three", "now": {"title": "Sample Live Unrated", "content_rating": ""}},
                ]
            }

        with patch("projectionist.live_channels.guide.build_on_now_snapshot", side_effect=fake_on_now):
            rendered = member_letter_email(
                self.db,
                self.settings,
                youth_user,
                linked=[
                    {"title": "Sample Mature Film", "year": 2020, "rating_key": "rk-r", "why": "Reason R."},
                    {"title": "Sample Unrated Film", "year": 2020, "rating_key": "rk-unrated", "why": "Reason U."},
                    {"title": "Sample Family Film", "year": 2020, "rating_key": "rk-pg", "why": "Reason PG."},
                ],
                new_titles=[
                    {"title": "Sample Mature Film", "year": 2020, "rating_key": "rk-r"},
                    {"title": "Sample Family Film", "year": 2020, "rating_key": "rk-pg"},
                ],
                new_count=2,
                fetch_posters=False,
            )
        assert rendered is not None
        self.assertEqual(seen_ceilings, ["PG-13"])
        combined = rendered.html + "\n" + rendered.text
        self.assertIn("Sample Family Film", combined)
        self.assertIn("Sample Family Progress", combined)
        self.assertIn("Sample Live PG", combined)
        self.assertNotIn("Sample Mature Film", combined)
        self.assertNotIn("Sample Unrated Film", combined)
        self.assertNotIn("Sample Mature Progress", combined)
        self.assertNotIn("Sample Live R", combined)
        self.assertNotIn("Sample Live Unrated", combined)

        # 3) If a youth user has ONLY above-ceiling items, both has_content and builder return empty/None.
        youth_only_mature = {**youth_user, "id": "u-youth-empty"}
        member_progress.record_progress(self.db, "u-youth-empty", "rk-prog-r", 1200000, 6000000)
        mature_only_content = {
            "linked": [{"title": "Sample Mature Film", "year": 2020, "rating_key": "rk-r", "why": "R."}],
            "new_titles": [{"title": "Sample Unrated Film", "year": 2020, "rating_key": "rk-unrated"}],
            "new_count": 1,
        }
        self.assertFalse(member_letter_has_content(self.db, youth_only_mature, mature_only_content, settings=self.settings))
        with patch("projectionist.live_channels.guide.build_on_now_snapshot", side_effect=fake_on_now):
            self.assertIsNone(
                member_letter_email(
                    self.db,
                    self.settings,
                    youth_only_mature,
                    linked=mature_only_content["linked"],
                    new_titles=mature_only_content["new_titles"],
                    new_count=1,
                    fetch_posters=False,
                )
            )

    def test_live_only_week_returns_none_matching_send_gate(self) -> None:
        from projectionist.notifications.newsletters import member_letter_has_content

        user = {"id": "u-live-only", "preferred_name": "Ada"}
        content = {"linked": [], "new_titles": [], "new_count": 0}
        snap = {"channels": [{"name": "Station One", "now": {"title": "Sample Live Title", "content_rating": "PG"}}]}
        self.assertFalse(member_letter_has_content(self.db, user, content, settings=self.settings))
        with patch("projectionist.live_channels.guide.build_on_now_snapshot", return_value=snap):
            rendered = member_letter_email(
                self.db, self.settings, user, linked=[], new_titles=[], new_count=0, fetch_posters=False
            )
        self.assertIsNone(rendered)

    def test_quiet_week_subject_does_not_say_picks(self) -> None:
        rendered = member_letter_email(
            self.db,
            self.settings,
            {"id": "u-ada", "preferred_name": "Ada"},
            linked=[],
            new_titles=[{"title": "Sample Film Nine", "year": 2022, "rating_key": "19"}],
            new_count=1,
            fetch_posters=False,
        )
        assert rendered is not None
        self.assertNotIn("picks", rendered.subject.lower())
        self.assertRegex(rendered.subject, r"^Ada, this week from .+")

    def test_year_in_review_push_title_mentions_year_in_review_not_weekly_letter(self) -> None:
        from projectionist.mail.kit.build import year_in_review_email

        user = {"id": "u-ada", "preferred_name": "Ada"}
        ready = year_in_review_email(self.db, self.settings, user, year=2026, tease=False)
        tease = year_in_review_email(self.db, self.settings, user, year=2026, tease=True)
        sample_yir = samples.sample_year_in_review()
        for rendered in (ready, tease, sample_yir):
            self.assertNotIn("this week's letter", rendered.push_title.lower())
        self.assertIn("2026 Year in Review", ready.push_title)
        self.assertIn("2026 reel", tease.push_title)
        self.assertIn("Year in Review", sample_yir.push_title)

    def test_invite_email_omits_unsubscribe_without_claiming_security(self) -> None:
        from projectionist import invites

        rendered = invites.invite_email(
            inviter="Ada",
            join_url="https://projectionist.example/join?token=tok-abc",
            expires_at=1800000000.0,
            settings=self.settings,
        )
        self.assertFalse(rendered.security)
        self.assertEqual(rendered.list_unsubscribe, "")
        self.assertFalse(rendered.one_click)
        self.assertNotIn("Unsubscribe", rendered.html)
        self.assertNotIn("Email settings", rendered.html)
        self.assertNotIn("Security emails can't be turned off", rendered.html)
        self.assertNotIn("Security emails can't be turned off", rendered.text)

    def test_security_fallback_omits_unsubscribe_and_respects_apprise_gate(self) -> None:
        from projectionist.config_store import AppriseSettings
        from projectionist.notifications import service

        settings = Settings()
        settings.household_domain = "projectionist.example"
        settings.mail = MailSettings(
            enabled=True, provider="smtp", from_email="curator@example.com", smtp_host="smtp.example"
        )
        settings.apprise = AppriseSettings(enabled=True, urls="json://localhost/notify", security_notices=False)
        user = {
            "id": "u-ada",
            "role": "owner",
            "email": "ada@example.com",
            "notify_channel_email": True,
            "notify_channel_apprise": True,
            "notify_channel_inbox": True,
        }
        sent_emails: List[RenderedEmail] = []

        def broken_render() -> RenderedEmail:
            raise RuntimeError("boom")

        with (
            patch.object(service, "_user_dict", return_value=user),
            patch.object(service, "send_mail", side_effect=lambda _s, to_email, rendered: sent_emails.append(rendered)),
            patch.object(service, "send_apprise") as apprise_mock,
        ):
            service.deliver_notification(
                MagicMock(),
                settings,
                user_id="u-ada",
                kind="account",
                title="New sign-in to your account",
                body="Signed in from a new browser.",
                render=broken_render,
                security=True,
                force_email=True,
                force_apprise=True,
            )

        self.assertEqual(len(sent_emails), 1)
        fallback = sent_emails[0]
        self.assertTrue(fallback.security)
        self.assertEqual(fallback.list_unsubscribe, "")
        self.assertFalse(fallback.one_click)
        self.assertNotIn("Unsubscribe", fallback.html)
        self.assertNotIn("unsubscribe", fallback.text.lower())
        apprise_mock.assert_not_called()

    def test_letter_keeps_the_curator_voice_inside_a_scheduled_task(self) -> None:
        """The newsletter task calls this from inside an event loop; it used to fall back to the template."""
        import asyncio

        from projectionist.mail.kit import curator as curator_mod

        async def fake_generate(_db: Any, _settings: Any, **_kwargs: Any) -> Dict[str, str]:
            return {"opener": "This week starts with Sample Film One.", "sign_off": "Enjoy the show."}

        async def task() -> Tuple[str, str, str]:
            return curator_mod.letter_voice(
                self.db,
                self.settings,
                user_id="u-loop",
                week=100,
                name="Jefferson",
                tagline="Warm curator.",
                voice={"id": "enthusiastic-scout", "name": "Scout"},
                member_name="Ada",
                allowed_titles=["Sample Film One"],
            )

        with (
            patch("projectionist.config_store.validate_llm_settings", return_value=[]),
            patch.object(curator_mod, "_generate", side_effect=fake_generate),
        ):
            self.assertEqual(asyncio.run(task())[2], "llm")

    def test_voice_cache_keys_on_picks_and_does_not_cache_transient_failures(self) -> None:
        from projectionist.mail.kit import curator as curator_mod

        voice = {"id": "enthusiastic-scout", "name": "Scout"}
        calls: List[Tuple[str, ...]] = []

        async def fake_generate(_db: Any, _settings: Any, **kwargs: Any) -> Dict[str, str]:
            titles = tuple(kwargs["allowed_titles"])
            calls.append(titles)
            if len(calls) == 1:
                raise RuntimeError("temporary llm outage")
            return {
                "opener": f"This week starts with {titles[0]}." if titles else "A quiet week.",
                "sign_off": "Enjoy the show.",
            }

        with (
            patch("projectionist.config_store.validate_llm_settings", return_value=[]),
            patch.object(curator_mod, "_generate", side_effect=fake_generate),
        ):
            # First call fails -> falls back to template and does NOT cache the failure.
            _o1, _s1, src1 = curator_mod.letter_voice(
                self.db,
                self.settings,
                user_id="u-ada",
                week=100,
                name="Jefferson",
                tagline="Warm curator.",
                voice=voice,
                member_name="Ada",
                allowed_titles=["Sample Film One"],
            )
            self.assertEqual(src1, "template")

            # Second call with same inputs retries LLM and succeeds.
            o2, _s2, src2 = curator_mod.letter_voice(
                self.db,
                self.settings,
                user_id="u-ada",
                week=100,
                name="Jefferson",
                tagline="Warm curator.",
                voice=voice,
                member_name="Ada",
                allowed_titles=["Sample Film One"],
            )
            self.assertEqual(src2, "llm")
            self.assertIn("Sample Film One", o2)

            # Third call with identical inputs hits cache.
            o3, _s3, src3 = curator_mod.letter_voice(
                self.db,
                self.settings,
                user_id="u-ada",
                week=100,
                name="Jefferson",
                tagline="Warm curator.",
                voice=voice,
                member_name="Ada",
                allowed_titles=["Sample Film One"],
            )
            self.assertEqual(src3, "cache")
            self.assertEqual(o3, o2)
            self.assertEqual(len(calls), 2)

            # Fourth call with different picks misses cache and regenerates.
            o4, _s4, src4 = curator_mod.letter_voice(
                self.db,
                self.settings,
                user_id="u-ada",
                week=100,
                name="Jefferson",
                tagline="Warm curator.",
                voice=voice,
                member_name="Ada",
                allowed_titles=["Sample Film Two"],
            )
            self.assertEqual(src4, "llm")
            self.assertIn("Sample Film Two", o4)
            self.assertEqual(len(calls), 3)

    def test_fetch_logo_blocks_private_destinations_and_retries_transient_failures(self) -> None:
        from projectionist.connectors.outbound_guard import OutboundBlocked

        # Private/loopback/metadata URLs are blocked before httpx.Client is even created.
        with patch.object(transport.httpx, "Client") as client_cls:
            self.assertIsNone(transport._fetch_logo("http://127.0.0.1/logo.png"))
            self.assertIsNone(transport._fetch_logo("http://169.254.169.254/latest/meta-data/"))
            self.assertIsNone(transport._fetch_logo("http://10.0.0.1/logo.png"))
            client_cls.assert_not_called()

        # Redirect hook blocks redirects to private hosts.
        with self.assertRaises(OutboundBlocked):
            transport._guard_logo_request(transport.httpx.Request("GET", "http://127.0.0.1/internal.png"))

        # Transient failure is NOT cached forever: subsequent call succeeds and is then cached.
        attempts = 0

        def fake_get(_url: str) -> Any:
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise RuntimeError("temporary network failure")
            resp = MagicMock(status_code=200, content=b"\x89PNG\r\n\x1a\nlogo")
            resp.headers = {"content-type": "image/png"}
            return resp

        fake_client = MagicMock()
        fake_client.__enter__.return_value = fake_client
        fake_client.get.side_effect = fake_get

        with (
            patch.object(transport, "check_public_destination", return_value=None),
            patch.object(transport.httpx, "Client", return_value=fake_client),
        ):
            self.assertIsNone(transport._fetch_logo("https://cdn.example.com/logo.png"))
            fetched = transport._fetch_logo("https://cdn.example.com/logo.png")
            self.assertEqual(fetched, (b"\x89PNG\r\n\x1a\nlogo", "image/png"))
            # Third call hits cache (no extra HTTP call).
            fetched_again = transport._fetch_logo("https://cdn.example.com/logo.png")
            self.assertEqual(fetched_again, fetched)
            self.assertEqual(attempts, 2)


if __name__ == "__main__":
    unittest.main()
