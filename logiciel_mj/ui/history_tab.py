"""Onglet 3 : toutes les illustrations générées pour la campagne."""

import shutil
from pathlib import Path

from PySide6.QtCore import QSize, QStandardPaths, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core.campaign import Campaign, CampaignError, Illustration
from ..core.history import by_day, by_session
from .image_view import ImageView
from .pixmaps import read_pixmap, thumbnail
from .player_display import DisplayControls, PlayerDisplay
from .trash import move_to_trash

DATA_ROLE = Qt.ItemDataRole.UserRole
THUMBNAIL = 160
ALL, FAVORITES = "Toutes", "★ Favoris"


class HistoryTab(QWidget):
    regenerateRequested = Signal(object)  # Illustration
    variantRequested = Signal(object)  # Illustration

    def __init__(self, campaign: Campaign, display: PlayerDisplay):
        super().__init__()
        self._campaign = campaign
        self._illustrations: list[Illustration] = []

        self.sorting = QComboBox()
        self.sorting.addItems(["Par session de jeu", "Par date"])
        self.sorting.currentIndexChanged.connect(self._show_groups)
        self.groups = QListWidget()
        self.groups.currentItemChanged.connect(lambda *_: self._show_gallery())

        self.gallery = QListWidget()
        self.gallery.setViewMode(QListWidget.ViewMode.IconMode)
        self.gallery.setMovement(QListWidget.Movement.Static)
        self.gallery.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.gallery.setIconSize(QSize(THUMBNAIL, THUMBNAIL))
        # Grille fixe : sinon les rangées se décalent au chargement des vignettes.
        self.gallery.setGridSize(QSize(THUMBNAIL + 16, THUMBNAIL + 32))
        self.gallery.currentItemChanged.connect(lambda *_: self._show_details())
        self._empty = QLabel("Aucune illustration ici pour le moment.")
        # Les vignettes se chargent une à une pour ne pas figer l'interface.
        self._loader = QTimer(self, interval=0)
        self._loader.timeout.connect(self._load_next_thumbnail)
        self._next_row = 0

        self.preview = ImageView()
        self.preview.setMinimumSize(320, 160)
        self.details = QPlainTextEdit(readOnly=True)
        self.details.setMaximumHeight(150)
        self.favorite_button = QPushButton("★ Favori", checkable=True)
        self.favorite_button.clicked.connect(self._set_favorite)
        self.save_button = QPushButton("Télécharger…")
        self.save_button.setToolTip("Enregistrer une copie où vous voulez")
        self.save_button.clicked.connect(self.save_copy)
        self.regenerate_button = QPushButton("Régénérer…")
        self.regenerate_button.setToolTip("Reprendre cette scène dans l'onglet Illustrations")
        self.regenerate_button.clicked.connect(self._regenerate)
        self.variant_button = QPushButton("Variante…")
        self.variant_button.setToolTip("Créer une version modifiée de cette image")
        self.variant_button.clicked.connect(self._variant)
        self.delete_button = QPushButton("Supprimer")
        self.delete_button.clicked.connect(self.delete)
        self._actions = [
            self.favorite_button, self.save_button, self.regenerate_button, self.variant_button,
            self.delete_button,
        ]  # fmt: skip
        self.controls = DisplayControls(display)

        left, middle, right = QWidget(), QWidget(), QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(self.sorting)
        left_layout.addWidget(self.groups)
        middle_layout = QVBoxLayout(middle)
        middle_layout.addWidget(self._empty)
        middle_layout.addWidget(self.gallery)
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(self.preview, stretch=1)
        buttons = QHBoxLayout()
        for button in self._actions:
            buttons.addWidget(button)
        right_layout.addLayout(buttons)
        right_layout.addWidget(self.details)
        right_layout.addWidget(self.controls)
        splitter = QSplitter()
        for widget in (left, middle, right):
            splitter.addWidget(widget)
        splitter.setSizes([250, 410, 520])
        QVBoxLayout(self).addWidget(splitter)
        self.refresh()

    def current(self) -> Illustration | None:
        item = self.gallery.currentItem()
        return item.data(DATA_ROLE) if item else None

    def refresh(self) -> None:
        self._illustrations = self._campaign.illustrations()
        self._show_groups()

    # --- Affichage ---

    def _show_groups(self) -> None:
        selected = self.groups.currentItem()
        selected_name = selected.data(DATA_ROLE)[0] if selected else ALL
        classify = by_session if self.sorting.currentIndex() == 0 else by_day
        groups = {
            ALL: self._illustrations,
            FAVORITES: [i for i in self._illustrations if i.favorite],
            **classify(self._illustrations),
        }
        self.groups.blockSignals(True)
        self.groups.clear()
        for name, content in groups.items():
            item = QListWidgetItem(f"{name} ({len(content)})")
            item.setData(DATA_ROLE, (name, content))
            self.groups.addItem(item)
            if name == selected_name:
                self.groups.setCurrentItem(item)
        if self.groups.currentItem() is None:
            self.groups.setCurrentRow(0)
        self.groups.blockSignals(False)
        self._show_gallery()

    def _show_gallery(self) -> None:
        selected = self.current()
        content = self.groups.currentItem().data(DATA_ROLE)[1]
        neutral = QIcon(thumbnail(None, THUMBNAIL))
        self.gallery.blockSignals(True)
        self.gallery.clear()
        for illustration in content:
            star = "★ " if illustration.favorite else ""
            label = f"{star}{illustration.created_at:%d/%m/%Y %H:%M}"
            item = QListWidgetItem(neutral, label)
            item.setData(DATA_ROLE, illustration)
            self.gallery.addItem(item)
            if selected and illustration.id == selected.id:
                self.gallery.setCurrentItem(item)
        if content and self.gallery.currentItem() is None:
            self.gallery.setCurrentRow(0)
        self.gallery.blockSignals(False)
        self._empty.setVisible(not content)
        self._next_row = 0
        self._loader.start()
        self._show_details()

    def _load_next_thumbnail(self) -> None:
        item = self.gallery.item(self._next_row)
        if item is None:
            self._loader.stop()
            return
        item.setIcon(QIcon(thumbnail(item.data(DATA_ROLE).path, THUMBNAIL)))
        self._next_row += 1

    def _show_details(self) -> None:
        illustration = self.current()
        for button in self._actions:
            button.setEnabled(illustration is not None)
        self.favorite_button.setChecked(illustration is not None and illustration.favorite)
        pixmap = read_pixmap(illustration.path, 2048) if illustration else None
        self.preview.show_pixmap(pixmap)
        self.save_button.setEnabled(pixmap is not None)
        self.variant_button.setEnabled(pixmap is not None)
        self.controls.set_image(illustration.path if pixmap else None)
        self.details.setPlainText(self._describe(illustration, pixmap is None) if illustration else "")

    def _describe(self, illustration: Illustration, missing: bool) -> str:
        characters = ", ".join(s.title for s in illustration.characters) or "aucun"
        location = illustration.location.title if illustration.location else "aucun"
        others = ", ".join(dict.fromkeys(s.title for s in illustration.others))
        lines = [
            illustration.description,
            "",
            f"Personnages : {characters}",
            f"Lieu : {location}",
            *([f"Autres : {others}"] if others else []),
            f"Générée le {illustration.created_at:%d/%m/%Y à %H:%M}",
            f"{illustration.model} · {illustration.aspect_ratio} · {illustration.image_size}",
        ]
        parent = next((i for i in self._illustrations if i.id == illustration.parent_id), None)
        if parent:
            lines.append(f"Variante de l'illustration du {parent.created_at:%d/%m/%Y à %H:%M}")
        if missing:
            lines.insert(0, "⚠ Le fichier de cette image est introuvable ou illisible.\n")
        return "\n".join(lines)

    # --- Actions ---

    def _set_favorite(self, favorite: bool) -> None:
        self._campaign.set_illustration_favorite(self.current().id, favorite)
        self.refresh()

    def save_copy(self) -> None:
        source = self.current().path
        pictures = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
        file, _ = QFileDialog.getSaveFileName(
            self, "Télécharger l'illustration", str(Path(pictures) / source.name),
            f"Image (*{source.suffix})",
        )  # fmt: skip
        if not file:
            return
        target = Path(file)
        if target.suffix.lower() != source.suffix:
            target = target.with_name(target.name + source.suffix)
            if target.exists():  # nom complété après la question de Windows
                raise CampaignError(f"« {target.name} » existe déjà. Choisissez un autre nom.")
        try:
            shutil.copyfile(source, target)
        except OSError as error:
            raise CampaignError(f"La copie a échoué : {error}") from error

    def _regenerate(self) -> None:
        self.regenerateRequested.emit(self.current())

    def _variant(self) -> None:
        self.variantRequested.emit(self.current())

    def delete(self) -> None:
        illustration = self.current()
        question = "Supprimer cette illustration ? Son fichier ira dans la Corbeille de Windows."
        answer = QMessageBox.question(self, "Supprimer l'illustration", question)
        if answer != QMessageBox.StandardButton.Yes:
            return
        if illustration.path.exists() and not move_to_trash(illustration.path):
            raise CampaignError("Le fichier n'a pas pu être supprimé. Il est peut-être ouvert ailleurs.")
        self._campaign.delete_illustration(illustration.id)
        self.refresh()
