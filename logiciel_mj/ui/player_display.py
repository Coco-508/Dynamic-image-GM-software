"""Écran des joueurs : fenêtre plein écran, pilotée depuis l'onglet Illustrations."""

import ctypes
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QGuiApplication, QKeyEvent, QPalette, QScreen
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from ..core.campaign import CampaignError
from ..core.library import Library
from .image_view import ImageView
from .pixmaps import read_pixmap

PLAYER_SCREEN = "player_screen"
MAX_PIXELS = 4096  # côté le plus long ; suffisant pour un écran 4K
_ES_CONTINUOUS, _ES_DISPLAY_REQUIRED = 0x80000000, 0x00000002


def _keep_screens_awake(awake: bool) -> None:
    state = _ES_CONTINUOUS | (_ES_DISPLAY_REQUIRED if awake else 0)
    ctypes.windll.kernel32.SetThreadExecutionState(ctypes.c_uint(state))


class PlayerWindow(ImageView):
    """Ne montre jamais que l'image, sur fond noir : ni texte, ni bouton, ni curseur."""

    visibilityChanged = Signal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Écran des joueurs")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        # Ne pas voler le clavier au MJ quand la fenêtre s'ouvre.
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.BlankCursor)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, Qt.GlobalColor.black)
        self.setPalette(palette)
        self.setAutoFillBackground(True)

    def open_on(self, screen: QScreen) -> None:
        if self.isVisible():
            if self.screen() is screen:
                return
            self.hide()
        self.setWindowState(Qt.WindowState.WindowNoState)
        self.setScreen(screen)
        self.setGeometry(screen.geometry())
        self.showFullScreen()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.close()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        _keep_screens_awake(True)
        self.visibilityChanged.emit()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        _keep_screens_awake(False)
        self.visibilityChanged.emit()


@dataclass(frozen=True)
class ScreenChoice:
    key: str  # stable d'une session à l'autre, contrairement à l'objet QScreen
    label: str
    screen: QScreen


class PlayerDisplay(QObject):
    """État de l'affichage ; survit au changement de campagne."""

    changed = Signal()

    def __init__(self, library: Library, parent: QObject | None = None):
        super().__init__(parent)
        self._library = library
        self.window = PlayerWindow()
        self.window.visibilityChanged.connect(self.changed)
        self._history: list[Path] = []
        self._labels: dict[Path, str] = {}  # noms montrés au MJ
        self._black = False
        self._lost_screen = False
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._screen_added)
        app.screenRemoved.connect(self._screen_removed)
        app.primaryScreenChanged.connect(self._screen_added)

    # --- Écrans ---

    def screens(self) -> list[ScreenChoice]:
        choices, seen = [], {}
        for number, screen in enumerate(QGuiApplication.screens(), 1):
            identity = f"{screen.name()}|{screen.serialNumber()}"
            seen[identity] = seen.get(identity, 0) + 1  # deux écrans identiques
            size = screen.size() * screen.devicePixelRatio()
            label = f"{number}. {screen.name()} ({size.width()} × {size.height()})"
            if screen is QGuiApplication.primaryScreen():
                label += " – principal"
            choices.append(ScreenChoice(f"{identity}|{seen[identity]}", label, screen))
        return choices

    def selected(self) -> ScreenChoice | None:
        """Écran mémorisé s'il est branché, sinon le premier écran non principal."""
        choices = self.screens()
        saved = self._library.load_settings().get(PLAYER_SCREEN)
        for choice in choices:
            if choice.key == saved:
                return choice
        primary = QGuiApplication.primaryScreen()
        secondary = [c for c in choices if c.screen is not primary]
        return next(iter(secondary or choices), None)

    def select(self, key: str) -> None:
        self._library.save_settings({**self._library.load_settings(), PLAYER_SCREEN: key})
        choice = self.selected()
        if self.is_open and choice:
            self.window.open_on(choice.screen)
        self.changed.emit()

    def _screen_added(self, _screen: QScreen | None = None) -> None:
        self.changed.emit()

    def _screen_removed(self, screen: QScreen) -> None:
        # Sinon Windows ramènerait l'image des joueurs par-dessus l'écran du MJ.
        if self.is_open and self.window.screen() is screen:
            self._lost_screen = True
            self.window.close()
        self.changed.emit()

    # --- Affichage ---

    @property
    def is_open(self) -> bool:
        return self.window.isVisible()

    @property
    def is_black(self) -> bool:
        return self._black

    @property
    def can_go_back(self) -> bool:
        return self.is_open and len(self._history) > 1

    def show(self, path: Path, label: str = "") -> None:
        self._labels[path] = label or path.name
        repeated = self._history[-1:] == [path]
        self._display(self._history if repeated else [*self._history, path])

    def previous(self) -> None:
        if self.can_go_back:
            self._display(self._history[:-1])

    def set_black(self, black: bool) -> None:
        """Masque l'image sans fermer la fenêtre, qui découvrirait le bureau Windows."""
        if black:
            self._black = True
            self.window.show_pixmap(None)
            self.changed.emit()
        elif self._history:
            self._display(self._history)
        else:
            self.changed.emit()  # rien à montrer : le bouton doit rester enfoncé

    def stop(self) -> None:
        self.window.close()

    def clear(self) -> None:
        """Oublie les images de la campagne ; l'écran resté ouvert devient noir."""
        self._history = []
        self.set_black(True)

    def _display(self, history: list[Path]) -> None:
        """Montre la dernière image de `history`, qui devient l'historique."""
        path = history[-1]
        pixmap = read_pixmap(path, MAX_PIXELS)  # avant tout changement d'état
        if pixmap is None:
            raise CampaignError(f"« {path.name} » est introuvable ou illisible.")
        choice = self.selected()
        if choice is None:
            raise CampaignError("Aucun écran n'est disponible.")
        # L'état d'abord : ouvrir la fenêtre émet déjà `changed`.
        self._history = history
        self._black = self._lost_screen = False
        self.window.show_pixmap(pixmap)
        self.window.open_on(choice.screen)
        self.changed.emit()

    def status(self) -> str:
        if self._lost_screen:
            return "L'écran des joueurs a été débranché : l'affichage est arrêté."
        if not self.is_open:
            if len(QGuiApplication.screens()) == 1:
                return "Un seul écran détecté. Branchez le second, puis Windows + P > Étendre."
            return "Rien n'est affiché aux joueurs."
        if self._black:
            return "Les joueurs voient un écran noir."
        return f"Les joueurs voient : {self._labels[self._history[-1]]}"


class DisplayControls(QGroupBox):
    """Commandes du MJ. Rien n'est montré aux joueurs sans un clic ici."""

    def __init__(self, display: PlayerDisplay):
        super().__init__("Écran des joueurs")
        self._display = display
        self._image: Path | None = None
        self._label = ""
        self.screen_box = QComboBox()
        self.screen_box.activated.connect(self._select_screen)
        self.show_button = QPushButton("Afficher aux joueurs")
        self.show_button.clicked.connect(self._show_image)
        self.previous_button = QPushButton("Image précédente")
        self.previous_button.clicked.connect(self._previous)
        self.black_button = QPushButton("Écran noir", checkable=True)
        self.black_button.clicked.connect(self._set_black)
        self.stop_button = QPushButton("Arrêter")
        self.stop_button.clicked.connect(self._stop)
        self.status = QLabel(wordWrap=True)

        top, bottom = QHBoxLayout(), QHBoxLayout()
        top.addWidget(self.show_button, stretch=1)
        top.addWidget(self.screen_box, stretch=1)
        for button in (self.previous_button, self.black_button, self.stop_button):
            bottom.addWidget(button)
        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addLayout(bottom)
        layout.addWidget(self.status)
        display.changed.connect(self.refresh)
        self.refresh()

    def set_image(self, path: Path | None, label: str = "") -> None:
        """Image de l'aperçu, celle que « Afficher aux joueurs » enverra."""
        self._image, self._label = path, label
        self.refresh()

    def refresh(self) -> None:
        selected = self._display.selected()
        self.screen_box.clear()
        for choice in self._display.screens():
            self.screen_box.addItem(choice.label, choice.key)
        if selected:
            self.screen_box.setCurrentIndex(self.screen_box.findData(selected.key))
        self.show_button.setEnabled(self._image is not None)
        self.previous_button.setEnabled(self._display.can_go_back)
        self.black_button.setEnabled(self._display.is_open)
        self.black_button.setChecked(self._display.is_open and self._display.is_black)
        self.stop_button.setEnabled(self._display.is_open)
        self.status.setText(self._display.status())

    def _select_screen(self) -> None:
        self._display.select(self.screen_box.currentData())

    def _show_image(self) -> None:
        selected = self._display.selected()
        same_screen = selected is not None and selected.screen is self.window().screen()
        if same_screen and not self._display.is_open:
            question = (
                "L'écran choisi est celui de ce logiciel : l'image va le recouvrir.\n"
                "Pour la fermer, cliquez dessus puis appuyez sur Échap. Continuer ?"
            )
            answer = QMessageBox.question(self, "Même écran", question)
            if answer != QMessageBox.StandardButton.Yes:
                return
        self._display.show(self._image, self._label)

    def _previous(self) -> None:
        self._display.previous()

    def _set_black(self, black: bool) -> None:
        self._display.set_black(black)

    def _stop(self) -> None:
        self._display.stop()
