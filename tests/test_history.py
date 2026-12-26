import sqlite3
from datetime import datetime

import pytest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from logiciel_mj.core.campaign import CampaignError, Illustration
from logiciel_mj.core.database import MIGRATIONS, connect
from logiciel_mj.core.gemini import GeminiSettings, GeneratedImage
from logiciel_mj.core.history import by_day, by_session
from logiciel_mj.core.scene import Scene, Subject
from logiciel_mj.ui import history_tab
from logiciel_mj.ui.main_window import MainWindow


def illustration(moment):
    created = datetime.fromisoformat(moment)
    return Illustration(0, None, created, "", "", "", "", False, [], None)


def test_session_can_cross_midnight():
    moments = ["2026-12-27 15:00", "2026-12-27 00:30", "2026-12-26 21:00", "2026-12-26 20:15"]
    items = [illustration(m) for m in moments]
    sessions = by_session(items)
    assert [len(s) for s in sessions.values()] == [1, 3]
    assert list(sessions)[1] == "Session du 26/12/2026 à 20:15"
    assert [len(d) for d in by_day(items).values()] == [2, 2]
    assert by_session([]) == by_day([]) == {}


def test_v3_history_is_migrated(tmp_path):
    path = tmp_path / "campaign.db"
    db = sqlite3.connect(path)
    db.executescript("".join(MIGRATIONS[:3]) + "PRAGMA user_version = 3;")
    db.execute("INSERT INTO illustration VALUES (1,'a.jpg','2026-01-01','Duel','p','m','16:9','2K')")
    db.execute("INSERT INTO illustration_entry VALUES (1, NULL, 'character', 'Aldric')")
    db.commit()
    db.close()
    db = connect(path)
    row = db.execute("SELECT description, favorite FROM illustration").fetchone()
    assert tuple(row) == ("Duel", 0)
    assert db.execute("SELECT title, image FROM illustration_entry").fetchone()["image"] is None
    db.close()


@pytest.fixture
def window(library, picture):
    QApplication.instance() or QApplication([])
    campaign = library.create_campaign("Eldoria")
    characters, locations = (c.id for c in campaign.categories()[:2])
    aldric = campaign.add_entry(characters, "Aldric")
    mirabel = campaign.add_entry(characters, "Mirabel")
    tavern = campaign.add_entry(locations, "Taverne")
    for entry in (aldric, tavern, tavern):
        campaign.import_image(entry, picture)
    alternative = campaign.entry(tavern).images[1].path
    image = GeneratedImage(picture.read_bytes(), ".png")
    campaign.save_illustration(image, Scene("Ancienne"), "", GeminiSettings())
    scene = Scene(
        "Duel",
        (Subject(aldric, "Aldric", "", None), Subject(mirabel, "Mirabel", "", None)),
        Subject(tavern, "Taverne", "", alternative),
    )
    campaign.save_illustration(image, scene, "", GeminiSettings())
    campaign.delete_entry(mirabel)
    campaign.close()
    window = MainWindow(library)
    window.open_last_campaign()
    window.centralWidget().setCurrentWidget(window.history_tab)
    yield window
    window.close()


@pytest.fixture
def tab(window):
    return window.history_tab


def group_names(tab):
    return [tab.groups.item(i).text() for i in range(tab.groups.count())]


def test_gallery_details_and_thumbnails(tab):
    assert group_names(tab)[:2] == ["Toutes (2)", "★ Favoris (0)"]
    assert tab.gallery.count() == 2
    details = tab.details.toPlainText()
    assert "Duel" in details and "Aldric, Mirabel" in details and "Taverne" in details
    while tab._loader.isActive():
        QApplication.processEvents()
    icon = tab.gallery.item(1).icon().pixmap(160, 160).toImage()
    assert icon.pixelColor(icon.width() // 2, icon.height() // 2).name() == "#8b0000"


def test_favorites(tab):
    tab.favorite_button.click()
    assert "★ Favoris (1)" in group_names(tab)
    tab.groups.setCurrentRow(1)
    assert [tab.gallery.count(), tab.current().description] == [1, "Duel"]
    tab.favorite_button.click()
    assert tab.gallery.count() == 0
    assert not any(b.isEnabled() for b in tab._actions)


def test_download(tab, tmp_path, monkeypatch):
    chosen = tmp_path / "copie"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(chosen), ""))
    tab.save_copy()
    assert (tmp_path / "copie.png").read_bytes() == tab.current().path.read_bytes()
    with pytest.raises(CampaignError):  # ne jamais écraser sans que Windows l'ait demandé
        tab.save_copy()


def test_regenerate_restores_scene_without_generating(window, tab, monkeypatch):
    composer = window.illustration_tab
    monkeypatch.setattr(composer, "generate", lambda: pytest.fail("génération facturée"))
    tab.regenerate_button.click()
    assert window.centralWidget().currentWidget() is composer
    scene = composer.scene()
    assert scene.description == "Duel"
    assert [c.title for c in scene.characters] == ["Aldric"]
    images = window._campaign.entry(scene.location.entry_id).images
    assert scene.location.image == images[1].path != images[0].path
    assert "Mirabel" in composer.status.text()


def test_regenerate_asks_before_replacing_a_draft(window, tab, monkeypatch):
    composer = window.illustration_tab
    composer.description.setPlainText("Brouillon")
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    tab.regenerate_button.click()
    assert composer.description.toPlainText() == "Brouillon"


def test_delete(window, tab, monkeypatch):
    def fake_trash(path):  # jamais la vraie Corbeille dans les tests
        path.unlink()
        return True

    path = tab.current().path
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    monkeypatch.setattr(history_tab, "move_to_trash", lambda _: False)
    with pytest.raises(CampaignError):
        tab.delete()
    assert tab.gallery.count() == 2
    monkeypatch.setattr(history_tab, "move_to_trash", fake_trash)
    tab.delete()
    assert not path.exists() and tab.gallery.count() == 1


def test_missing_file_is_reported_and_can_be_removed(tab, monkeypatch):
    tab.current().path.unlink()
    tab.refresh()
    assert "introuvable" in tab.details.toPlainText()
    assert not tab.save_button.isEnabled() and not tab.controls.show_button.isEnabled()
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.Yes)
    tab.delete()
    assert tab.gallery.count() == 1


def test_show_to_players_from_history(window, tab):
    tab.controls.show_button.click()
    assert window.display.is_open and tab.current().path.name in window.display.status()


def test_new_illustration_appears_while_history_is_open(window, tab, picture):
    composer = window.illustration_tab
    composer._pending = (Scene("Nouvelle"), GeminiSettings())
    composer._succeeded((GeneratedImage(picture.read_bytes(), ".png"), ""))
    assert tab.gallery.count() == 3
    assert tab.current().description == "Duel"  # la sélection du MJ ne bouge pas
