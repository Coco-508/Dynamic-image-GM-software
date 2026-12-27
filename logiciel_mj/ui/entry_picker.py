"""Galeries à cocher, avec recherche : fiches (personnages, lieu) ou images (autres)."""

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QGroupBox, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout

from ..core.campaign import EntrySummary, OtherImage
from ..core.database import normalize
from .pixmaps import thumbnail

ID_ROLE = Qt.ItemDataRole.UserRole
SEARCH_ROLE = ID_ROLE + 1
PATH_ROLE = ID_ROLE + 2


class EntryPicker(QGroupBox):
    changed = Signal()
    entryRequested = Signal(int)  # double-clic : ouvrir la fiche

    def __init__(self, title: str, empty_text: str, exclusive: bool = False):
        super().__init__(title)
        self._exclusive = exclusive
        self.search = QLineEdit(placeholderText="Rechercher…", clearButtonEnabled=True)
        self.search.textChanged.connect(self._filter)
        self.list = QListWidget()
        self.list.setViewMode(QListWidget.ViewMode.IconMode)
        self.list.setMovement(QListWidget.Movement.Static)
        self.list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.list.setIconSize(QSize(80, 80))
        self.list.setGridSize(QSize(124, 146))
        self.list.setWordWrap(True)
        self.list.setToolTip("Double-cliquez pour ouvrir la fiche.")
        self.list.itemChanged.connect(self._item_changed)
        self.list.itemDoubleClicked.connect(lambda i: self.entryRequested.emit(i.data(ID_ROLE)))
        self._empty = QLabel(empty_text, wordWrap=True)
        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self._empty)
        layout.addWidget(self.list)

    def checked_ids(self) -> list[int]:
        """Fiches cochées, y compris celles que la recherche masque."""
        return [i.data(ID_ROLE) for i in self._items() if i.checkState() == Qt.CheckState.Checked]

    def set_checked(self, ids: set[int]) -> None:
        """Coche exactement ces fiches ; celles qui n'existent plus sont ignorées."""
        self.list.blockSignals(True)
        for item in self._items():
            checked = item.data(ID_ROLE) in ids
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self.changed.emit()

    def set_entries(self, entries: list[EntrySummary]) -> None:
        """Remplace la galerie en conservant les fiches cochées."""
        checked = set(self.checked_ids())
        self.list.blockSignals(True)
        self.list.clear()
        for entry in entries:
            label = f"★ {entry.title}" if entry.favorite else entry.title
            if entry.reference is None:
                label = f"(sans image)\n{label}"  # en tête : un nom long est tronqué à la fin
            item = QListWidgetItem(QIcon(thumbnail(entry.reference, 80)), label)
            item.setData(ID_ROLE, entry.id)
            item.setData(SEARCH_ROLE, entry.title)
            state = Qt.CheckState.Checked if entry.id in checked else Qt.CheckState.Unchecked
            item.setCheckState(state)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._empty.setVisible(not entries)
        self._filter()
        self.changed.emit()

    def _items(self) -> list[QListWidgetItem]:
        return [self.list.item(i) for i in range(self.list.count())]

    def _filter(self) -> None:
        words = normalize(self.search.text()).split()
        for item in self._items():
            title = normalize(item.data(SEARCH_ROLE))
            item.setHidden(not all(word in title for word in words))

    def _item_changed(self, changed: QListWidgetItem) -> None:
        if self._exclusive and changed.checkState() == Qt.CheckState.Checked:
            self.list.blockSignals(True)
            for item in self._items():
                if item is not changed:
                    item.setCheckState(Qt.CheckState.Unchecked)
            self.list.blockSignals(False)
            self.list.viewport().update()
        self.changed.emit()


class ImagePicker(EntryPicker):
    """Même galerie, mais chaque image se coche séparément : une fiche peut en avoir plusieurs."""

    def checked_images(self) -> list[tuple[int, Path]]:
        """Fiche et fichier de chaque image cochée, y compris celles que la recherche masque."""
        return [
            (i.data(ID_ROLE), i.data(PATH_ROLE))
            for i in self._items()
            if i.checkState() == Qt.CheckState.Checked
        ]

    def set_checked_files(self, names: set[str]) -> None:
        self.list.blockSignals(True)
        for item in self._items():
            checked = item.data(PATH_ROLE).name in names
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self.changed.emit()

    def set_images(self, images: list[OtherImage]) -> None:
        """Remplace la galerie en conservant les images cochées."""
        checked = {path.name for _, path in self.checked_images()}
        self.list.blockSignals(True)
        self.list.clear()
        for image in images:
            item = QListWidgetItem(QIcon(thumbnail(image.path, 80)), image.title)
            item.setData(ID_ROLE, image.entry_id)
            item.setData(SEARCH_ROLE, f"{image.title} {image.category}")
            item.setData(PATH_ROLE, image.path)
            item.setToolTip(f"{image.title} ({image.category})\nDouble-cliquez pour ouvrir la fiche.")
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self._empty.setVisible(not images)
        self._filter()
        self.set_checked_files(checked)
