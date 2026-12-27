"""Choix d'une image parmi toutes celles des fiches de la campagne."""

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core.campaign import Campaign
from .pixmaps import thumbnail

DATA_ROLE = Qt.ItemDataRole.UserRole


class EntryImagePicker(QDialog):
    def __init__(self, campaign: Campaign, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Image d'une fiche")
        self.resize(760, 520)
        self._campaign = campaign
        self.search = QLineEdit(placeholderText="Rechercher une fiche…", clearButtonEnabled=True)
        self.search.textChanged.connect(self._fill)
        self.entries = QListWidget()
        self.entries.setIconSize(QSize(40, 40))
        self.entries.currentItemChanged.connect(lambda *_: self._show_images())
        self.images = QListWidget()
        self.images.setViewMode(QListWidget.ViewMode.IconMode)
        self.images.setMovement(QListWidget.Movement.Static)
        self.images.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.images.setIconSize(QSize(160, 160))
        self.images.setGridSize(QSize(176, 190))
        self.images.itemDoubleClicked.connect(self.accept)
        self._empty = QLabel("Aucune fiche avec image ne correspond.")
        splitter = QSplitter()
        splitter.addWidget(self.entries)
        splitter.addWidget(self.images)
        splitter.setSizes([260, 500])
        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        layout.addWidget(self.search)
        layout.addWidget(self._empty)
        layout.addWidget(splitter, stretch=1)
        layout.addWidget(self._buttons)
        self._fill()

    def selected(self) -> tuple[Path, str] | None:
        """Chemin de l'image choisie et titre de sa fiche."""
        entry, image = self.entries.currentItem(), self.images.currentItem()
        return (image.data(DATA_ROLE), entry.text()) if entry and image else None

    def _fill(self) -> None:
        self.entries.blockSignals(True)
        self.entries.clear()
        for entry in self._campaign.entries(search=self.search.text()):
            # Une fiche qui a des images a toujours une image de référence.
            if entry.reference is not None:
                item = QListWidgetItem(QIcon(thumbnail(entry.reference, 40)), entry.title)
                item.setData(DATA_ROLE, entry.id)
                self.entries.addItem(item)
        self.entries.setCurrentRow(0)
        self.entries.blockSignals(False)
        self._empty.setVisible(self.entries.count() == 0)
        self._show_images()

    def _show_images(self) -> None:
        self.images.clear()
        current = self.entries.currentItem()
        for image in self._campaign.entry(current.data(DATA_ROLE)).images if current else []:
            label = "★ Référence" if image.is_reference else ""
            item = QListWidgetItem(QIcon(thumbnail(image.path, 160)), label)
            item.setData(DATA_ROLE, image.path)
            self.images.addItem(item)
            if image.is_reference:
                self.images.setCurrentItem(item)
        ok = self._buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setEnabled(self.images.count() > 0)
