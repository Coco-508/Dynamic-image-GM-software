"""Dictée, liens entre fiches et variantes d'illustrations. Aucun test n'ouvre le micro."""

import base64
import time
import wave

import pytest
from PySide6.QtWidgets import QApplication, QInputDialog

from logiciel_mj.core import credentials, gemini, recorder, scene as scenes
from logiciel_mj.core.campaign import CampaignError
from logiciel_mj.core.gemini import GeminiSettings, GeneratedImage, GenerationError
from logiciel_mj.core.scene import Scene, Subject, Variant
from logiciel_mj.ui.link_dialog import LinkDialog
from logiciel_mj.ui.main_window import MainWindow


@pytest.fixture(autouse=True)
def no_microphone(monkeypatch):
    monkeypatch.setattr(recorder, "_mci", lambda command: pytest.fail(f"micro : {command}"))


def wait_until(condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "délai dépassé"
        QApplication.processEvents()
        time.sleep(0.005)


@pytest.fixture
def window(library, picture):
    QApplication.instance() or QApplication([])
    campaign = library.create_campaign("Eldoria")
    aldric = campaign.add_entry(1, "Aldric")
    campaign.add_entry(2, "Taverne")
    campaign.add_entry(3, "Quête")
    campaign.import_image(aldric, picture)
    scene = Scene("Duel", (Subject(aldric, "Aldric", "", picture),))
    settings = GeminiSettings(aspect_ratio="1:1", image_size="1K")
    campaign.save_illustration(GeneratedImage(picture.read_bytes(), ".png"), scene, "", settings)
    campaign.close()
    credentials.save_key("cle")
    window = MainWindow(library)
    window.open_last_campaign()
    yield window
    wait_until(lambda: not window._is_generating())
    window.close()


# --- Liens ---


def test_links_are_mutual_and_unique(campaign):
    a, b = campaign.add_entry(1, "Aldric"), campaign.add_entry(2, "Taverne")
    campaign.link_entries(a, b)
    campaign.link_entries(b, a)
    campaign.link_entries(a, a)
    assert [(e.id, e.category) for e in campaign.linked_entries(a)] == [(b, "Lieux")]
    assert [e.title for e in campaign.linked_entries(b)] == ["Aldric"]
    campaign.unlink_entries(b, a)
    assert campaign.linked_entries(a) == []
    campaign.link_entries(a, b)
    campaign.delete_entry(b)
    assert campaign.linked_entries(a) == []


def test_follow_link_and_go_back(window, monkeypatch):
    tab, campaign = window.campaign_tab, window._campaign
    ids = {e.title: e.id for e in campaign.entries()}

    def choose(dialog):
        dialog.search.setText("taverne")
        assert dialog.list.count() == 1
        dialog.list.selectAll()
        return 1

    monkeypatch.setattr(LinkDialog, "exec", choose)
    tab.open_entry(ids["Aldric"])
    tab.panel.link_button.click()
    assert tab.panel.links.item(0).text() == "Taverne (Lieux)"
    tab.panel.links.itemDoubleClicked.emit(tab.panel.links.item(0))
    assert tab.panel.title.text() == "Taverne"
    assert tab.panel.links.item(0).text() == "Aldric (Personnages)"
    tab.back_button.click()
    assert tab.panel.title.text() == "Aldric"
    assert not tab.back_button.isEnabled()


def test_back_skips_deleted_entries(window):
    tab, campaign = window.campaign_tab, window._campaign
    ids = {e.title: e.id for e in campaign.entries()}
    for title in ("Aldric", "Taverne", "Quête"):
        tab.open_entry(ids[title])
    campaign.delete_entry(ids["Taverne"])
    tab.back_button.click()
    assert tab.panel.title.text() == "Aldric"


# --- Variantes ---


def test_variant_request_only_contains_source_and_instruction(picture):
    scene = Scene("SECRET", (Subject(1, "Aldric", "SECRET", None),), None, Variant(1, picture, "De nuit"))
    parts = scenes.build_input(scene)
    assert [p["type"] for p in parts] == ["text", "image", "text"]
    assert base64.b64decode(parts[1]["data"]) == picture.read_bytes()
    text = scenes.prompt_text(parts)
    assert "De nuit" in text and "SECRET" not in text
    with pytest.raises(CampaignError):
        scenes.build_input(Scene("x", variant=Variant(1, picture, " ")))


def test_variant_from_history(window, picture, monkeypatch):
    calls = []

    def fake(_key, settings, parts):
        calls.append(settings)
        return GeneratedImage(picture.read_bytes(), ".png")

    monkeypatch.setattr(gemini, "generate", fake)
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *_: ("De nuit", True))
    window.centralWidget().setCurrentWidget(window.history_tab)
    window.history_tab.variant_button.click()
    assert window.centralWidget().currentWidget() is window.illustration_tab
    wait_until(lambda: not window._is_generating())

    assert (calls[0].aspect_ratio, calls[0].image_size) == ("1:1", "1K")  # comme l'original
    variant, original = window._campaign.illustrations()
    assert variant.parent_id == original.id
    assert variant.description == "Duel\n\nVariante : De nuit"
    assert [c.title for c in variant.characters] == ["Aldric"]
    window.centralWidget().setCurrentWidget(window.history_tab)
    window.history_tab.gallery.setCurrentRow(0)
    assert "Variante de l'illustration du" in window.history_tab.details.toPlainText()
    window._campaign.delete_illustration(original.id)
    assert window._campaign.illustrations()[0].parent_id is None


def test_cancelled_variant_costs_nothing(window, monkeypatch):
    monkeypatch.setattr(gemini, "generate", lambda *_: pytest.fail("génération facturée"))
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *_: ("De nuit", False))
    window.centralWidget().setCurrentWidget(window.history_tab)
    window.history_tab.variant_button.click()
    assert not window._is_generating()


# --- Dictée ---


class FakeRecorder:
    def __init__(self, sound=b"WAV"):
        self.sound, self.log = sound, []

    def start(self):
        self.log.append("start")

    def stop(self):
        self.log.append("stop")
        if isinstance(self.sound, Exception):
            raise self.sound
        return self.sound

    def cancel(self):
        self.log.append("cancel")


def test_dictation_inserts_editable_text(window, monkeypatch):
    calls = []
    monkeypatch.setattr(gemini, "transcribe", lambda *a: calls.append(a) or "Aldric entre.")
    tab = window.illustration_tab
    tab.dictation.recorder = FakeRecorder()
    tab.set_description("Il pleut.")
    tab.characters.set_checked({1})
    tab.dictation.click()
    assert "Terminer" in tab.dictation.text()
    tab.dictation.click()
    wait_until(tab.dictation.isEnabled)
    assert tab.description.toPlainText() == "Il pleut. Aldric entre."
    assert calls == [("cle", "gemini-3.5-flash-lite", b"WAV", ["Aldric"])]


def test_dictation_error_is_shown(window, monkeypatch):
    monkeypatch.setattr(gemini, "transcribe", lambda *_: pytest.fail("rien à envoyer"))
    tab = window.illustration_tab
    tab.dictation.recorder = FakeRecorder(CampaignError("Aucun son"))
    tab.dictation.click()
    tab.dictation.click()
    assert tab.status.text() == "Aucun son" and "Dicter" in tab.dictation.text()


def test_closing_campaign_cuts_microphone(window):
    fake = window.illustration_tab.dictation.recorder = FakeRecorder()
    window.illustration_tab.dictation.click()
    window.close()
    assert fake.log == ["start", "cancel"]


def test_transcribe_reads_text(monkeypatch):
    sent = []

    def reply(content):
        def call(path, key, timeout, body):
            sent.append(body)
            return {"steps": [
                {"type": "thought", "content": [{"type": "text", "text": "hum"}]},
                {"type": "model_output", "content": [{"type": "text", "text": content}]},
            ]}  # fmt: skip
        return call

    monkeypatch.setattr(gemini, "_call", reply(" Bonjour. "))
    assert gemini.transcribe("cle", "modele", b"son", ["Aldric"]) == "Bonjour."
    text, audio = sent[0]["input"]
    assert "Aldric" in text["text"] and sent[0]["store"] is False
    assert audio == {"type": "audio", "mime_type": "audio/wav", "data": base64.b64encode(b"son").decode()}
    for empty in ("", gemini.NO_SPEECH):
        monkeypatch.setattr(gemini, "_call", reply(empty))
        with pytest.raises(GenerationError, match="Aucune parole"):
            gemini.transcribe("cle", "modele", b"son", [])


@pytest.mark.parametrize("level, seconds, error", [(5000, 1, None), (0, 1, "Aucun son"), (5000, 0.1, "court")])
def test_silence_is_not_sent(tmp_path, monkeypatch, level, seconds, error):
    def fake_mci(command):
        if command.startswith("save"):
            with wave.open(command.split('"')[1], "wb") as sound:
                sound.setnchannels(1)
                sound.setsampwidth(2)
                sound.setframerate(16000)
                sound.writeframes(level.to_bytes(2, "little") * int(16000 * seconds))

    monkeypatch.setattr(recorder, "_mci", fake_mci)
    device = recorder.Recorder()
    device.start()
    if error:
        with pytest.raises(CampaignError, match=error):
            device.stop()
    else:
        assert device.stop().startswith(b"RIFF")
    assert not device._open
