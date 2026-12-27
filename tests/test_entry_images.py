"""Images des fiches : génération depuis une fiche et affichage dans l'onglet Illustrations."""

import threading
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from logiciel_mj.core import credentials, gemini, scene as scenes
from logiciel_mj.core.campaign import CampaignError
from logiciel_mj.core.gemini import GeneratedImage, GenerationError
from logiciel_mj.core.scene import Scene, Subject
from logiciel_mj.ui.entry_image_dialog import EntryImageDialog
from logiciel_mj.ui.entry_image_picker import EntryImagePicker
from logiciel_mj.ui.entry_picker import PATH_ROLE
from logiciel_mj.ui.main_window import MainWindow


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
    campaign.update_entry(aldric, "Aldric", "SECRET", ["SECRET"], "Barbe rousse")
    sword = campaign.add_entry(4, "Épée")
    campaign.update_entry(sword, "Épée", "Lame runique", [])
    campaign.import_image(sword, picture)
    campaign.import_image(sword, picture)
    campaign.close()
    credentials.save_key("cle")
    window = MainWindow(library)
    window.open_last_campaign()
    yield window
    wait_until(lambda: not window._is_generating())
    window.close()


@pytest.fixture
def panel(window):
    window.campaign_tab.open_entry(1)
    return window.campaign_tab.panel


def accept(monkeypatch, action=lambda dialog: None):
    monkeypatch.setattr(EntryImageDialog, "exec", lambda self: action(self) or 1)


def test_generated_image_joins_entry_without_leaking_notes(window, panel, picture, monkeypatch):
    calls = []

    def fake(_key, settings, parts):
        calls.append((settings, scenes.prompt_text(parts)))
        return GeneratedImage(picture.read_bytes(), ".png")

    monkeypatch.setattr(gemini, "generate", fake)
    accept(monkeypatch)
    panel.generate_button.click()
    wait_until(lambda: not panel.busy)
    settings, text = calls[0]
    assert (settings.aspect_ratio, settings.image_size) == ("3:4", "1K")
    assert "Aldric" in text and "Barbe rousse" in text and "SECRET" not in text
    images = window._campaign.entry(1).images
    assert len(images) == 1 and images[0].is_reference
    assert panel.gallery.count() == 1 and panel.generate_button.isEnabled()
    assert "sans image" not in window.illustration_tab.characters.list.item(0).text()


def test_dialog_only_adds_notes_on_click(window):
    dialog = EntryImageDialog(window._campaign.entry(2))
    assert dialog.text.toPlainText() == "" and not dialog.generate_button.isEnabled()
    dialog.notes_button.click()
    assert dialog.text.toPlainText() == "Lame runique" and dialog.generate_button.isEnabled()
    with pytest.raises(CampaignError):
        scenes.build_entry_input("Épée", "Objets", None, " ")


def test_mj_can_move_on_while_generating(window, panel, picture, monkeypatch):
    release = threading.Event()

    def slow(*_):
        release.wait(5)
        return GeneratedImage(picture.read_bytes(), ".png")

    monkeypatch.setattr(gemini, "generate", slow)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: pytest.fail("aucune question"))
    accept(monkeypatch)
    panel.generate_button.click()
    try:
        with pytest.raises(CampaignError):
            window._ensure_idle()
        with pytest.raises(CampaignError):
            panel._delete_entry()
        window.campaign_tab.open_entry(2)
    finally:
        release.set()
    wait_until(lambda: not panel.busy)
    assert panel.title.text() == "Épée" and panel.gallery.count() == 2
    assert len(window._campaign.entry(1).images) == 1


def test_failure_and_deleted_entry_are_explained(window, panel, picture, monkeypatch):
    def fail(*_):
        raise GenerationError("quota atteint")

    monkeypatch.setattr(gemini, "generate", fail)
    accept(monkeypatch)
    panel.generate_button.click()
    wait_until(lambda: not panel.busy)
    assert "quota atteint" in panel.image_status.text()
    panel._generating = window._campaign.entry(1)
    window._campaign.delete_entry(1)
    panel._generated(GeneratedImage(picture.read_bytes(), ".png"))
    assert "n'existe plus" in panel.image_status.text()


def test_cancel_or_missing_key_generates_nothing(window, panel, monkeypatch):
    monkeypatch.setattr(gemini, "generate", lambda *_: pytest.fail("génération facturée"))
    monkeypatch.setattr(EntryImageDialog, "exec", lambda _: 0)
    panel.generate_button.click()
    assert not panel.busy
    credentials.delete_key()
    opened = []
    monkeypatch.setattr("logiciel_mj.ui.main_window.ApiDialog.exec", lambda _: opened.append(1) or 0)
    panel.generate_button.click()
    assert opened and not panel.busy


def test_any_entry_image_can_be_shown_to_players(window, monkeypatch):
    def choose(dialog):
        assert [dialog.entries.item(i).text() for i in range(dialog.entries.count())] == ["Épée"]
        dialog.images.setCurrentRow(1)
        return 1

    monkeypatch.setattr(EntryImagePicker, "exec", choose)
    tab = window.illustration_tab
    tab.entry_image_button.click()
    assert tab.preview.pixmap is not None and not window.display.is_open
    tab.controls.show_button.click()
    assert window.display.is_open
    assert window.display._history == [window._campaign.entry(2).images[1].path]
    assert window.display.status() == "Les joueurs voient : Épée"


def test_picker_without_match(window):
    dialog = EntryImagePicker(window._campaign)
    dialog.search.setText("introuvable")
    assert dialog.selected() is None and dialog.images.count() == 0


# --- Galerie « Autres » de l'onglet Illustrations ---


def check_others(tab, *rows):
    for row in rows:
        tab.others.list.item(row).setCheckState(Qt.CheckState.Checked)


def test_others_gallery_lists_every_image_outside_characters_and_locations(window, picture):
    campaign, tab = window._campaign, window.illustration_tab
    campaign.import_image(1, picture)
    nested = campaign.add_entry(campaign.add_category("Alliés", 1), "Mirabel")
    campaign.import_image(nested, picture)
    tab.refresh()
    items = tab.others._items()
    assert [i.text() for i in items] == ["Épée", "Épée"]
    assert [i.data(PATH_ROLE) for i in items] == [i.path for i in campaign.entry(2).images]
    check_others(tab, 1)
    tab.refresh()
    assert tab.others.checked_images() == [(2, campaign.entry(2).images[1].path)]
    # Une image supprimée ne doit pas laisser une autre cochée à sa place.
    campaign.delete_image(campaign.entry(2).images[1].id)
    campaign.import_image(2, picture)
    tab.refresh()
    assert tab.others.checked_images() == []


def test_other_images_are_sent_saved_and_reloaded(window, picture, monkeypatch):
    campaign, tab = window._campaign, window.illustration_tab
    campaign.update_entry(2, "Épée", "SECRET", ["SECRET"], "SECRET")
    calls = []

    def fake(_key, _settings, parts):
        calls.append(parts)
        return GeneratedImage(picture.read_bytes(), ".png")

    monkeypatch.setattr(gemini, "generate", fake)
    check_others(tab, 0, 1)
    assert tab._names() == ["Épée"]
    tab.set_description("L'épée brille sur l'autel")
    tab.generate_button.click()
    wait_until(lambda: not tab.busy)
    parts = calls[0]
    text = scenes.prompt_text(parts)
    # Une seule mention pour les deux images : un seul objet à dessiner.
    assert text.count("Autre élément « Épée » (2 images") == 1 and "SECRET" not in text
    assert [p["type"] for p in parts] == ["text", "text", "image", "image", "text"]

    illustration = campaign.illustrations()[0]
    assert illustration.characters == [] and illustration.location is None
    assert [s.title for s in illustration.others] == ["Épée", "Épée"]
    assert "Autres : Épée\n" in window.history_tab._describe(illustration, False)

    tab.others.set_checked_files(set())
    assert tab.load_scene(illustration) and len(tab.others.checked_images()) == 2
    campaign.delete_image(campaign.entry(2).images[1].id)
    assert tab.load_scene(illustration) and len(tab.others.checked_images()) == 1
    assert "introuvables : Épée." in tab.status.text()
    assert len(calls) == 1


def test_other_images_count_towards_the_limit(picture):
    others = tuple(Subject(1, "Épée", "", picture) for _ in range(15))
    with pytest.raises(CampaignError):
        scenes.build_input(Scene("x", others=others))
