"""Onglet 1 : catégories, liste des fiches et panneau de détail."""

from collections.abc import Callable

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core.campaign import Campaign, CampaignError
from ..core.gemini import GeminiSettings
from .category_tree import CategoryTree
from .entry_panel import EntryPanel
from .pixmaps import thumbnail

ID_ROLE = Qt.ItemDataRole.UserRole


class CampaignTab(QWidget):
    def __init__(self, campaign: Campaign, settings: Callable[[], GeminiSettings]):
        super().__init__()
        self._campaign = campaign
        self.categories = CategoryTree(campaign)
        self.panel = EntryPanel(campaign, settings)

        toggle = QPushButton("☰", checkable=True, checked=True, toolTip="Afficher les catégories")
        toggle.setFixedWidth(32)
        toggle.toggled.connect(self.categories.setVisible)
        self._visited: list[int] = []  # la dernière est la fiche ouverte
        self.back_button = QPushButton("←", toolTip="Fiche précédente", enabled=False)
        self.back_button.setFixedWidth(32)
        self.back_button.clicked.connect(self.go_back)
        self.search = QLineEdit(placeholderText="Rechercher…", clearButtonEnabled=True)
        self.everywhere = QCheckBox("Toute la campagne")
        self.sort = QComboBox()
        self.sort.addItems(["A → Z", "Plus récentes"])
        self.add_button = QPushButton("+ Fiche")
        self.add_button.clicked.connect(self._add_entry)

        self.entries = QListWidget()
        self.entries.setIconSize(QSize(48, 48))

        bar, search_bar = QHBoxLayout(), QHBoxLayout()
        for widget in (toggle, self.back_button, self.sort, self.add_button):
            bar.addWidget(widget)
        search_bar.addWidget(self.search, stretch=1)
        search_bar.addWidget(self.everywhere)
        center = QWidget()
        center_layout = QVBoxLayout(center)
        center_layout.setContentsMargins(0, 0, 0, 0)
        center_layout.addLayout(bar)
        center_layout.addLayout(search_bar)
        center_layout.addWidget(self.entries)

        splitter = QSplitter()
        for widget in (self.categories, center, self.panel):
            splitter.addWidget(widget)
        splitter.setSizes([220, 480, 480])
        layout = QVBoxLayout(self)
        layout.addWidget(splitter)

        self.categories.selected.connect(self.refresh)
        self.categories.contentChanged.connect(self.refresh)
        self.search.textChanged.connect(self.refresh)
        self.everywhere.toggled.connect(self.refresh)
        self.sort.currentIndexChanged.connect(self.refresh)
        self.entries.currentItemChanged.connect(lambda *_: self._show_current())
        self.panel.changed.connect(self._update_item)
        self.panel.structureChanged.connect(self.refresh)
        self.panel.entryRequested.connect(self.open_entry)
        self.refresh()

    def current_entry_id(self) -> int | None:
        item = self.entries.currentItem()
        return item.data(ID_ROLE) if item else None

    def refresh(self, *_, select: int | None = None) -> None:
        select = select or self.current_entry_id()
        category_id = self.categories.current_id()
        self.add_button.setEnabled(category_id is not None)
        if self.everywhere.isChecked():
            found = self._campaign.entries(None, self.search.text(), self._newest_first())
        elif category_id is None:
            found = []
        else:
            found = self._campaign.entries(category_id, self.search.text(), self._newest_first())
        self.entries.blockSignals(True)
        self.entries.clear()
        for entry in found:
            item = QListWidgetItem(QIcon(thumbnail(entry.reference, 48)), entry.title)
            item.setData(ID_ROLE, entry.id)
            self.entries.addItem(item)
            if entry.id == select:
                self.entries.setCurrentItem(item)
        self.entries.blockSignals(False)
        self._show_current()

    def open_entry(self, entry_id: int) -> None:
        """Affiche une fiche, quels que soient la catégorie et la recherche en cours."""
        self.search.clear()
        self.everywhere.setChecked(True)
        self.refresh(select=entry_id)

    def _newest_first(self) -> bool:
        return self.sort.currentIndex() == 1

    def _show_current(self) -> None:
        entry_id = self.current_entry_id()
        self.panel.show_entry(entry_id)
        if entry_id is not None and self._visited[-1:] != [entry_id]:
            self._visited.append(entry_id)
        self.back_button.setEnabled(len(self._visited) > (entry_id is not None))

    def go_back(self) -> None:
        """Rouvre la fiche consultée juste avant, en ignorant celles qui ont été supprimées."""
        if self.current_entry_id() is not None:
            self._visited.pop()
        while self._visited:
            try:
                self._campaign.entry(self._visited[-1])
            except CampaignError:
                self._visited.pop()
            else:
                self.open_entry(self._visited[-1])
                return
        self.back_button.setEnabled(False)

    def _update_item(self, entry_id: int) -> None:
        entry = self._campaign.entry(entry_id)
        reference = next((i.path for i in entry.images if i.is_reference), None)
        for row in range(self.entries.count()):
            item = self.entries.item(row)
            if item.data(ID_ROLE) == entry_id:
                item.setText(entry.title)
                item.setIcon(QIcon(thumbnail(reference, 48)))

    def _add_entry(self) -> None:
        title, confirmed = QInputDialog.getText(self, "Nouvelle fiche", "Titre :")
        if confirmed:
            entry_id = self._campaign.add_entry(self.categories.current_id(), title)
            self.search.clear()
            self.refresh(select=entry_id)
