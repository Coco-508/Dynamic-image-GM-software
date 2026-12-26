import shutil

import pytest
from PIL import Image as PilImage
from PySide6.QtWidgets import QApplication, QInputDialog, QMessageBox

from logiciel_mj.core.campaign import CampaignError
from logiciel_mj.ui import main_window
from logiciel_mj.ui.main_window import MainWindow
from logiciel_mj.ui.pixmaps import thumbnail


@pytest.fixture(scope="session")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app, library):
    library.create_campaign("Eldoria").close()
    window = MainWindow(library)
    window.open_last_campaign()
    yield window
    window.close()


def answer(monkeypatch, text):
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (text, True))


def add_entry(window, monkeypatch, title):
    answer(monkeypatch, title)
    window.campaign_tab.add_button.click()


def titles(tab):
    return [tab.entries.item(i).text() for i in range(tab.entries.count())]


def test_starts_without_campaign(app, library):
    window = MainWindow(library)
    window.open_last_campaign()
    assert window.campaign_tab is None
    window.close()


def test_pending_edits_are_saved_when_switching_entry_and_closing(window, library, monkeypatch):
    tab = window.campaign_tab
    add_entry(window, monkeypatch, "Aldric")
    tab.panel.body.setPlainText("Marchand itinérant")
    add_entry(window, monkeypatch, "Mirabel")
    assert tab.panel.body.toPlainText() == ""
    tab.panel.body.setPlainText("Apothicaire")
    window.close()

    campaign = library.open_campaign("Eldoria")
    bodies = {e.title: campaign.entry(e.id).body for e in campaign.entries()}
    campaign.close()
    assert bodies == {"Aldric": "Marchand itinérant", "Mirabel": "Apothicaire"}


def test_empty_title_keeps_previous_one(window, monkeypatch):
    add_entry(window, monkeypatch, "Aldric")
    panel = window.campaign_tab.panel
    panel.title.clear()
    panel.body.setPlainText("Texte")
    panel.flush()
    assert titles(window.campaign_tab) == ["Aldric"]


def test_tree_keeps_folding_when_reloaded(window):
    categories = window.campaign_tab.categories
    parent = categories.current_id()
    window._campaign.add_category("PNJ", parent)
    categories.reload()
    assert categories.tree.topLevelItem(0).isExpanded()
    categories.tree.topLevelItem(0).setExpanded(False)
    categories.reload()
    assert not categories.tree.topLevelItem(0).isExpanded()


def test_search_scope(window, monkeypatch):
    tab = window.campaign_tab
    add_entry(window, monkeypatch, "Aldric")
    tab.categories.tree.setCurrentItem(tab.categories.tree.topLevelItem(1))
    assert titles(tab) == []
    tab.everywhere.setChecked(True)
    tab.search.setText("ALD")
    assert titles(tab) == ["Aldric"]


def test_import_reports_bad_files_but_keeps_good_ones(window, monkeypatch, picture, tmp_path):
    add_entry(window, monkeypatch, "Aldric")
    bad = tmp_path / "bad.png"
    bad.write_text("non")
    with pytest.raises(CampaignError):
        window.campaign_tab.panel.import_images([bad, picture])
    assert window.campaign_tab.panel.gallery.count() == 1


def test_switching_campaign(window, library, monkeypatch):
    add_entry(window, monkeypatch, "Aldric")
    library.create_campaign("Autre").close()
    window.open_campaign("Autre")
    assert titles(window.campaign_tab) == []
    assert window.selector.currentText() == "Autre"
    assert library.load_settings()["last_campaign"] == "Autre"


def test_appearance_only_on_characters_and_locations(window, monkeypatch):
    tab = window.campaign_tab
    for row, expected in enumerate([True, True, False]):
        tab.categories.tree.setCurrentItem(tab.categories.tree.topLevelItem(row))
        add_entry(window, monkeypatch, f"Fiche {row}")
        assert tab.panel.appearance.isVisibleTo(tab.panel) is expected


def confirm(monkeypatch, button):
    monkeypatch.setattr(QMessageBox, "warning", lambda *_: button)


def test_delete_campaign(window, library, monkeypatch):
    # Jamais la vraie Corbeille dans les tests ; rmtree échoue aussi si la base est ouverte.
    monkeypatch.setattr(main_window, "move_to_trash", lambda f: shutil.rmtree(f) or True)
    library.create_campaign("Autre").close()
    confirm(monkeypatch, QMessageBox.StandardButton.No)
    window.delete_campaign()
    assert library.campaign_names() == ["Autre", "Eldoria"]

    confirm(monkeypatch, QMessageBox.StandardButton.Yes)
    window.open_campaign("Eldoria")
    window.delete_campaign()
    assert library.campaign_names() == ["Autre"]
    assert window.selector.currentText() == "Autre"
    window.delete_campaign()
    assert library.campaign_names() == []
    assert window.campaign_tab is None and not window.delete_button.isEnabled()


def test_failed_deletion_reopens_campaign(window, library, monkeypatch):
    monkeypatch.setattr(main_window, "move_to_trash", lambda _: False)
    confirm(monkeypatch, QMessageBox.StandardButton.Yes)
    with pytest.raises(CampaignError):
        window.delete_campaign()
    assert window.selector.currentText() == "Eldoria" and window.campaign_tab is not None


@pytest.mark.parametrize("extension", ["png", "jpg", "webp"])
def test_thumbnail_formats(app, tmp_path, extension):
    path = tmp_path / f"image.{extension}"
    PilImage.new("RGB", (400, 200), "red").save(path)
    pixmap = thumbnail(path, 100)
    assert (pixmap.width(), pixmap.height()) == (100, 50)
    assert pixmap.toImage().pixelColor(50, 25).red() > 240
