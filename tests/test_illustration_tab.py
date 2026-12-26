import threading
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from logiciel_mj.core import credentials, gemini, scene as scenes
from logiciel_mj.core.campaign import CampaignError
from logiciel_mj.core.gemini import GeneratedImage, GenerationError
from logiciel_mj.ui.api_dialog import ApiDialog
from logiciel_mj.ui.main_window import MainWindow


@pytest.fixture
def window(library, picture):
    app = QApplication.instance() or QApplication([])
    campaign = library.create_campaign("Eldoria")
    characters, locations = (c.id for c in campaign.categories()[:2])
    for category, title in [(characters, "Aldric"), (locations, "Port"), (locations, "Taverne")]:
        entry = campaign.add_entry(category, title)
        campaign.import_image(entry, picture)
        campaign.import_image(entry, picture)
    campaign.add_entry(characters, "Mirabel")
    campaign.close()
    credentials.save_key("cle")
    window = MainWindow(library)
    window.open_last_campaign()
    window.centralWidget().setCurrentIndex(1)
    yield window
    wait_until(app, lambda: not window._is_generating())
    window.close()


def wait_until(app, condition):
    deadline = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < deadline, "délai dépassé"
        app.processEvents()
        time.sleep(0.005)


def check(picker, title, state=Qt.CheckState.Checked):
    next(i for i in picker._items() if title in i.text()).setCheckState(state)


def saved(tab):
    return list(tab._campaign.illustrations_folder.iterdir())


def test_generation_saves_and_previews(window, picture, monkeypatch):
    tab = window.illustration_tab
    release, calls = threading.Event(), []

    def fake(key, settings, parts):
        calls.append((key, parts))
        release.wait(5)
        return GeneratedImage(picture.read_bytes(), ".png")

    monkeypatch.setattr(gemini, "generate", fake)
    check(tab.characters, "Aldric")
    check(tab.locations, "Taverne")
    for entry_id in tab.characters.checked_ids() + tab.locations.checked_ids():
        title = tab._campaign.entry(entry_id).title
        tab._campaign.update_entry(entry_id, title, "SECRET", ["SECRET"], "Visible")
    tab.description.setPlainText("Ils négocient")
    tab.generate_button.click()
    assert tab.busy and not tab.generate_button.isEnabled()
    with pytest.raises(CampaignError):
        window._ensure_idle()
    release.set()
    wait_until(QApplication.instance(), lambda: not tab.busy)

    key, parts = calls[0]
    assert key == "cle" and sum(p["type"] == "image" for p in parts) == 2
    text = scenes.prompt_text(parts)
    assert text.count("Visible") == 2 and "SECRET" not in text
    assert len(saved(tab)) == 1
    assert tab.preview.pixmap is not None
    assert tab.generate_button.isEnabled()


def test_failure_is_shown_and_can_be_retried(window, monkeypatch):
    def fail(*_):
        raise GenerationError("quota atteint")

    monkeypatch.setattr(gemini, "generate", fail)
    tab = window.illustration_tab
    tab.description.setPlainText("Une plaine")
    tab.generate()
    wait_until(QApplication.instance(), lambda: not tab.busy)
    assert tab.status.text() == "quota atteint"
    assert tab.generate_button.isEnabled() and saved(tab) == []


def test_missing_image_is_never_silent(window, monkeypatch):
    shown = []
    monkeypatch.setattr(QMessageBox, "exec", lambda box: shown.append(box.text()))
    monkeypatch.setattr(gemini, "generate", lambda *_: pytest.fail("ne doit pas générer"))
    tab = window.illustration_tab
    check(tab.characters, "Mirabel")
    tab.description.setPlainText("x")
    tab.generate()
    assert "Mirabel" in shown[0] and not tab.busy


def test_without_key_opens_settings(window, monkeypatch):
    credentials.delete_key()
    opened = []
    monkeypatch.setattr(ApiDialog, "exec", lambda self: opened.append(self) or 0)
    window.illustration_tab.description.setPlainText("x")
    window.illustration_tab.generate()
    assert opened and not window.illustration_tab.busy


def test_only_one_location_and_choice_of_its_image(window):
    tab = window.illustration_tab
    check(tab.locations, "Port")
    check(tab.locations, "Taverne")
    assert len(tab.locations.checked_ids()) == 1
    default = tab.scene().location
    tab.location_images.setCurrentRow(1)
    chosen = tab.scene().location
    assert default.title == chosen.title == "Taverne"
    assert default.image != chosen.image
    check(tab.locations, "Taverne", Qt.CheckState.Unchecked)
    assert tab.scene().location is None


def test_selection_survives_search_and_edits_in_first_tab(window):
    tab = window.illustration_tab
    check(tab.characters, "Aldric")
    entry_id = tab.characters.checked_ids()[0]
    tab.characters.search.setText("mira")
    window._open_entry(entry_id)
    panel = window.campaign_tab.panel
    assert panel.title.text() == "Aldric"
    panel.appearance.setPlainText("Barbe rousse")
    panel.body.setPlainText("Traître")
    window.centralWidget().setCurrentIndex(1)
    assert [c.appearance for c in tab.scene().characters] == ["Barbe rousse"]


def test_api_dialog_saves_key_outside_settings_file(window, library, monkeypatch):
    def fill(dialog):
        dialog.key.setText("nouvelle-cle")
        dialog.size_box.setCurrentText("4K")
        dialog._save()
        return 1

    monkeypatch.setattr(ApiDialog, "exec", fill)
    window.edit_api()
    assert credentials.read_key() == "nouvelle-cle"
    assert window.gemini_settings().image_size == "4K"
    assert "nouvelle-cle" not in (library.root / "Settings" / "settings.json").read_text("utf-8")
