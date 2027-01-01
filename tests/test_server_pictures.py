"""A picture kept on the media server leaves as our own picture route, everywhere."""

from __future__ import annotations

import json
import unittest

from fastapi import FastAPI
from fastapi.responses import JSONResponse, Response
from fastapi.testclient import TestClient
from sse_starlette.sse import EventSourceResponse

from projectionist.web.server_pictures import ServerPictures

POSTER = "plex:/library/metadata/11/thumb/5"
ROUTE = "/api/library/art/title/11?id_type=rating_key&kind=poster&v=5"


def client() -> TestClient:
    app = FastAPI()
    app.add_middleware(ServerPictures)

    @app.get("/annotated")
    def annotated() -> dict:
        return {"items": [{"poster_url": POSTER, "backdrop_url": "plex:/library/metadata/11/art/6"}]}

    @app.get("/explicit")
    def explicit():
        return JSONResponse({"poster_url": POSTER}, status_code=201)

    @app.get("/events")
    def events():
        async def rows():
            for _ in range(2):
                yield {"event": "card", "data": json.dumps({"poster_url": POSTER})}

        return EventSourceResponse(rows())

    @app.get("/odd")
    def odd() -> dict:
        return {"poster_url": "plex:/library/sections/1/composite/9", "note": "plex: a server"}

    @app.get("/file")
    def file():
        return Response(POSTER.encode(), media_type="application/octet-stream")

    return TestClient(app)


class ServerPicturesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = client()

    def test_a_json_answer(self) -> None:
        response = self.client.get("/annotated")
        item = response.json()["items"][0]
        self.assertEqual(item["poster_url"], ROUTE)
        self.assertEqual(item["backdrop_url"], "/api/library/art/title/11?id_type=rating_key&kind=backdrop&v=6")
        self.assertEqual(int(response.headers["content-length"]), len(response.content))

    def test_an_answer_built_by_hand_keeps_its_status(self) -> None:
        response = self.client.get("/explicit")
        self.assertEqual((response.status_code, response.json()["poster_url"]), (201, ROUTE))

    def test_a_chat_stream(self) -> None:
        text = self.client.get("/events").text
        self.assertEqual(text.count(ROUTE), 2)
        self.assertNotIn("plex:/", text)

    def test_a_picture_we_cannot_name_is_left_out(self) -> None:
        self.assertEqual(self.client.get("/odd").json(), {"poster_url": "", "note": "plex: a server"})

    def test_other_files_are_not_touched(self) -> None:
        self.assertEqual(self.client.get("/file").content, POSTER.encode())


class TitleArtTests(unittest.TestCase):
    def test_the_route_finds_a_title_by_its_server_id_alone(self) -> None:
        import tempfile
        from pathlib import Path

        from projectionist.library.cached_art import resolve_art_row
        from projectionist.library.db import Database

        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "library.db")
            db.upsert_library_item(
                {"rating_key": "11", "media_type": "show", "title": "Example", "poster_url": POSTER}
            )
            self.assertEqual(resolve_art_row(db, "title", "11", "rating_key")["poster_url"], POSTER)
            self.assertIsNone(resolve_art_row(db, "title", "11", "tmdb"))

    def test_the_web_app_uses_it(self) -> None:
        from projectionist.web import app as app_mod

        self.assertIn(ServerPictures, [m.cls for m in app_mod.app.user_middleware])


if __name__ == "__main__":
    unittest.main()
