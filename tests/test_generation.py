"""Requête, client Gemini (face à un faux serveur local), clé et enregistrement."""

import base64
import json
import sqlite3
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from PIL import Image as PilImage

from logiciel_mj.core import credentials, gemini, scene as scenes
from logiciel_mj.core.campaign import CampaignError
from logiciel_mj.core.database import MIGRATIONS, connect
from logiciel_mj.core.gemini import GeminiSettings, GeneratedImage, GenerationError
from logiciel_mj.core.scene import Scene, Subject


@pytest.fixture
def server(monkeypatch):
    """Faux Gemini : répond `server.reply` et retient la dernière requête."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            self.server.request = (self.path, dict(self.headers), self.rfile.read(length))
            status, body = self.server.reply
            content = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        do_GET = do_POST

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    monkeypatch.setattr(gemini, "BASE_URL", f"http://127.0.0.1:{server.server_port}")
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    yield server
    server.shutdown()
    thread.join()
    server.server_close()


def image_block(data):
    return {"type": "image", "mime_type": "image/png", "data": base64.b64encode(data).decode()}


def generate():
    return gemini.generate("cle", GeminiSettings(), [{"type": "text", "text": "x"}])


def test_generate_sends_documented_request_and_skips_drafts(server, picture):
    final = picture.read_bytes()
    server.reply = 200, {
        "steps": [
            {"type": "thought", "summary": [image_block(b"ebauche")]},
            {"type": "model_output", "content": [{"type": "text", "text": "ok"}, image_block(final)]},
        ]
    }
    assert generate() == GeneratedImage(final, ".png")
    path, headers, body = server.request
    body = json.loads(body)
    assert path == "/interactions"
    assert {k.lower(): v for k, v in headers.items()}["x-goog-api-key"] == "cle"
    assert body["store"] is False
    assert body["response_format"]["aspect_ratio"] == "16:9"


@pytest.mark.parametrize(
    "status, body, expected",
    [
        (401, {"error": {"code": "authentication", "message": "bad"}}, "Clé API refusée"),
        (400, {"error": {"code": "x", "message": "API key not valid"}}, "Clé API refusée"),
        (400, [{"error": {"code": 400, "message": "API key not valid"}}], "Clé API refusée"),
        (400, [], "erreur 400"),
        (404, {"error": {"code": "model_not_found", "message": ""}}, "Modèle introuvable"),
        (429, {"error": {"code": "quota_exceeded", "message": ""}}, "quota"),
        (400, {"error": {"code": "image_safety", "message": ""}}, "bloqué"),
        (503, b"<html>", "indisponible"),
        (200, b"pas du json", "Réponse invalide"),
        (200, [], "Réponse invalide"),
        (200, {"steps": [{"type": "model_output", "error": {"code": "image_safety"}}]}, "bloqué"),
        (200, {"steps": [{"type": "model_output", "content": None}]}, "aucune image"),
        (200, {"steps": [{"type": "model_output", "content": [image_block(b"zz")]}]}, "illisible"),
    ],
)
def test_errors_are_explained(server, status, body, expected):
    server.reply = status, body
    with pytest.raises(GenerationError, match=expected):
        generate()


def test_no_connection():
    with pytest.raises(GenerationError, match="Internet"):
        gemini.check_key("cle")


def test_timeout(monkeypatch):
    def slow(*_args, **_kwargs):
        raise TimeoutError

    monkeypatch.setattr("urllib.request.urlopen", slow)
    with pytest.raises(GenerationError, match="Délai"):
        generate()


def test_settings_ignore_invalid_values():
    assert GeminiSettings.from_dict(None) == GeminiSettings()
    loaded = GeminiSettings.from_dict({"model": "autre", "image_size": "9K", "inconnu": 1})
    assert loaded == GeminiSettings(model="autre")


def test_key_round_trip():
    assert credentials.read_key() is None
    credentials.save_key("clé-de-test")
    assert credentials.read_key() == "clé-de-test"
    credentials.delete_key()
    assert credentials.read_key() is None
    credentials.delete_key()  # sans effet


def test_each_image_follows_its_name(picture):
    parts = scenes.build_input(
        Scene(
            "Ils négocient.",
            (Subject(1, "Aldric", "Barbe rousse", picture), Subject(2, "Mirabel", "", None)),
            Subject(3, "Taverne", "", picture),
        )
    )
    assert [p["type"] for p in parts] == ["text", "text", "image", "text", "text", "image", "text"]
    assert "Aldric" in parts[1]["text"] and "Barbe rousse" in parts[1]["text"]
    assert base64.b64decode(parts[2]["data"]) == picture.read_bytes()
    assert "aucune image" in parts[3]["text"]
    assert "Taverne" in parts[4]["text"]
    assert "Aldric, Mirabel" in parts[6]["text"] and "Ils négocient." in parts[6]["text"]


def test_oversized_references_are_shrunk(picture, monkeypatch):
    monkeypatch.setattr(scenes, "MAX_RAW_BYTES", 10)
    parts = scenes.build_input(Scene("x", (Subject(1, "A", "", picture),)))
    assert parts[2]["mime_type"] == "image/jpeg"


def test_unusable_scenes(picture, tmp_path):
    many = tuple(Subject(i, "A", "", picture) for i in range(15))
    missing = (Subject(1, "A", "", tmp_path / "absent.png"),)
    for scene in (Scene("  "), Scene("x", many), Scene("x", missing)):
        with pytest.raises(CampaignError):
            scenes.build_input(scene)


def test_v1_campaign_is_migrated(tmp_path):
    path = tmp_path / "campaign.db"
    db = sqlite3.connect(path)
    db.executescript(MIGRATIONS[0] + "PRAGMA user_version = 1;")
    db.execute("INSERT INTO category (id, name, position) VALUES (1, 'Lieux', 0)")
    db.execute("INSERT INTO entry VALUES (1, 1, 'Tour', 'texte', '2026-01-01', '2026-01-01')")
    db.commit()
    db.close()
    db = connect(path)
    row = db.execute("SELECT title, body, favorite FROM entry").fetchone()
    db.close()
    assert tuple(row) == ("Tour", "texte", 0)


def test_v2_campaign_is_migrated(tmp_path):
    path = tmp_path / "campaign.db"
    db = sqlite3.connect(path)
    db.executescript(MIGRATIONS[0] + MIGRATIONS[1] + "PRAGMA user_version = 2;")
    db.execute("INSERT INTO category (id, name, position) VALUES (1, 'Lieux', 0)")
    db.execute("INSERT INTO entry VALUES (1, 1, 'Tour', 'texte', '2026-01-01', '2026-01-01', 1)")
    db.commit()
    db.close()
    db = connect(path)
    row = db.execute("SELECT body, favorite, appearance FROM entry").fetchone()
    db.close()
    assert tuple(row) == ("texte", 1, "")


def test_role_is_inherited_and_appearance_kept(campaign):
    characters, _, quests = (c.id for c in campaign.categories()[:3])
    entry_id = campaign.add_entry(campaign.add_category("PNJ", characters), "Aldric")
    campaign.update_entry(entry_id, "Aldric", "", [], "Barbe rousse")
    assert campaign.entry(entry_id).role == "character"
    campaign.move_entry(entry_id, quests)
    campaign.update_entry(entry_id, "Aldric", "notes", [])
    entry = campaign.entry(entry_id)
    assert (entry.role, entry.appearance) == (None, "Barbe rousse")


def test_entries_with_role_survive_renaming_and_put_favorites_first(campaign):
    root, locations = (c.id for c in campaign.categories()[:2])
    child = campaign.add_category("PNJ", root)
    campaign.rename_category(root, "Héros")
    campaign.add_entry(root, "Aldric")
    favorite = campaign.add_entry(child, "Zoé")
    campaign.add_entry(locations, "Ailleurs")
    campaign.set_favorite(favorite, True)
    assert [e.title for e in campaign.entries_with_role("character")] == ["Zoé", "Aldric"]


def test_illustration_keeps_its_history_after_entry_deletion(campaign, picture):
    kept = campaign.add_entry(1, "Aldric")
    gone = campaign.add_entry(1, "Mirabel")
    scene = Scene("Duel", (Subject(kept, "Aldric", "", None), Subject(gone, "Mirabel", "", None)))
    campaign.delete_entry(gone)  # supprimée pendant la génération
    image = GeneratedImage(picture.read_bytes(), ".png")
    path = campaign.save_illustration(image, scene, "requête", GeminiSettings())
    campaign.delete_entry(kept)
    assert path.read_bytes() == image.data
    PilImage.open(path).close()
    rows = campaign._db.execute("SELECT entry_id, title FROM illustration_entry").fetchall()
    assert [tuple(r) for r in rows] == [(None, "Aldric"), (None, "Mirabel")]
