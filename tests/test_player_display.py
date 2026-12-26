"""Écran des joueurs, avec les deux écrans simulés de screens.json (« MJ » et « TV »)."""

import pytest
from PIL import Image as PilImage
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from logiciel_mj.core.campaign import CampaignError
from logiciel_mj.ui.main_window import MainWindow


@pytest.fixture
def window(library):
    QApplication.instance() or QApplication([])
    library.create_campaign("Eldoria").close()
    window = MainWindow(library)
    window.show()
    window.open_last_campaign()
    yield window
    window.close()
    assert not window.display.is_open


@pytest.fixture
def display(window):
    return window.display


@pytest.fixture
def images(tmp_path):
    paths = []
    for color in ("red", "blue"):
        paths.append(tmp_path / f"{color}.png")
        PilImage.new("RGB", (400, 400), color).save(paths[-1])
    return paths


def color_at(display, x, y):
    return display.window.grab().toImage().pixelColor(x, y).name()


def screen(name):
    return next(s for s in QGuiApplication.screens() if s.name() == name)


def test_fullscreen_on_second_screen_with_black_borders(display, images):
    display.show(images[0])
    assert display.window.isFullScreen()
    assert display.window.geometry() == screen("TV").geometry()
    assert color_at(display, 640, 360) == "#ff0000"
    assert color_at(display, 10, 360) == "#000000"  # image carrée sur écran 16:9


def test_preview_is_not_shown_until_mj_asks(window, display, images, monkeypatch):
    tab = window.illustration_tab
    assert not tab.controls.show_button.isEnabled()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(images[0]), ""))
    tab.choose_image()
    assert tab.preview.pixmap is not None and not display.is_open
    tab.controls.show_button.click()
    assert display.is_open and "red.png" in tab.controls.status.text()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(images[1]), ""))
    tab.choose_image()
    assert color_at(display, 640, 360) == "#ff0000"


def test_previous_and_black(window, display, images):
    controls = window.illustration_tab.controls
    for image in images:
        display.show(image)
    display.show(images[1])  # réafficher la même image ne compte pas deux fois
    controls.black_button.click()
    assert display.is_open and color_at(display, 640, 360) == "#000000"
    controls.black_button.click()
    assert color_at(display, 640, 360) == "#0000ff"
    controls.previous_button.click()
    assert color_at(display, 640, 360) == "#ff0000"
    assert not controls.previous_button.isEnabled()


def test_unreadable_image_leaves_display_unchanged(display, images, tmp_path):
    display.show(images[0])
    with pytest.raises(CampaignError):
        display.show(tmp_path / "absent.png")
    assert color_at(display, 640, 360) == "#ff0000" and not display.can_go_back


def test_unplugged_screen_stops_display(window, display, images):
    display.show(images[0])
    display._screen_removed(screen("TV"))
    assert not display.is_open
    assert "débranché" in window.illustration_tab.controls.status.text()
    display.show(images[0])
    assert display.is_open and "débranché" not in display.status()


def test_screen_choice_is_remembered_and_moves_window(window, display, images, library):
    display.show(images[0])
    display.select(next(c.key for c in display.screens() if c.screen is screen("MJ")))
    assert display.window.geometry() == screen("MJ").geometry()
    assert MainWindow(library).display.selected().screen is screen("MJ")


def test_same_screen_needs_confirmation(window, display, images, monkeypatch):
    display.select(next(c.key for c in display.screens() if c.screen is screen("MJ")))
    controls = window.illustration_tab.controls
    controls.set_image(images[0])
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.StandardButton.No)
    controls.show_button.click()
    assert not display.is_open


def test_escape_closes(window, display, images):
    display.show(images[0])
    event = QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(display.window, event)
    assert not display.is_open
    assert not window.illustration_tab.controls.stop_button.isEnabled()


def test_switching_campaign_blanks_players_screen(window, display, images, library):
    display.show(images[0])
    library.create_campaign("Autre").close()
    window.open_campaign("Autre")
    assert display.is_open and color_at(display, 640, 360) == "#000000"
    assert not display.can_go_back
    display.set_black(False)  # plus rien à montrer
    assert display.is_black
