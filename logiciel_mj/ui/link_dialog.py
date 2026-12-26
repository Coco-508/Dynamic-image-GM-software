"""Choix des fiches à relier à la fiche ouverte."""

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.campaign import Campaign
from .pixmaps import thumbnail

ID_ROLE = Qt.ItemDataRole.UserRole


class LinkDialog(QDialog):
    def __init__(self, campaign: Campaign, excluded: set[int], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Relier à d'autres fiches")
        self.resize(380, 460)
        self._campaign = campaign
        self._excluded = excluded
        self.search = QLineEdit(placeholderText="Rechercher…", clearButtonEnabled=True)
        self.search.textChanged.connect(self._fill)
        self.list = QListWidget()
        self.list.setIconSize(QSize(32, 32))
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.itemDoubleClicked.connect(self.accept)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout = QVBoxLayout(self)
        for widget in (self.search, self.list, buttons):
            layout.addWidget(widget)
        self._fill()

    def selected_ids(self) -> list[int]:
        return [item.data(ID_ROLE) for item in self.list.selectedItems()]

    def _fill(self) -> None:
        self.list.clear()
        for entry in self._campaign.entries(search=self.search.text()):
            if entry.id not in self._excluded:
                item = QListWidgetItem(QIcon(thumbnail(entry.reference, 32)), entry.title)
                item.setData(ID_ROLE, entry.id)
                self.list.addItem(item)
