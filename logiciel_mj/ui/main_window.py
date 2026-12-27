"""Fenêtre principale : choix de la campagne et onglets."""

from dataclasses import asdict

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QComboBox,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QToolBar,
)

from ..core.campaign import Campaign, CampaignError, Illustration
from ..core.gemini import GeminiSettings
from ..core.library import Library
from .api_dialog import ApiDialog
from .campaign_tab import CampaignTab
from .history_tab import HistoryTab
from .illustration_tab import IllustrationTab
from .player_display import PlayerDisplay
from .trash import move_to_trash

LAST_CAMPAIGN = "last_campaign"
GEMINI = "gemini"


class MainWindow(QMainWindow):
    def __init__(self, library: Library):
        super().__init__()
        self._library = library
        self.display = PlayerDisplay(library, self)
        self._campaign: Campaign | None = None
        self.campaign_tab: CampaignTab | None = None
        self.illustration_tab: IllustrationTab | None = None
        self.history_tab: HistoryTab | None = None
        self.resize(1200, 760)

        self.selector = QComboBox(minimumWidth=240, placeholderText="Aucune campagne")
        self.selector.activated.connect(lambda: self.open_campaign(self.selector.currentText()))
        create = QPushButton("Nouvelle campagne…")
        create.clicked.connect(self._create_campaign)
        self.delete_button = QPushButton("Supprimer la campagne…")
        self.delete_button.clicked.connect(self.delete_campaign)
        api = QPushButton("Gestion des API…")
        api.clicked.connect(self.edit_api)
        bar = QToolBar(movable=False)
        bar.addWidget(QLabel("Campagne : "))
        bar.addWidget(self.selector)
        bar.addWidget(create)
        bar.addWidget(self.delete_button)
        bar.addWidget(api)
        self.addToolBar(bar)
        self._show(None)

    def open_last_campaign(self) -> None:
        names = self._library.campaign_names()
        last = self._library.load_settings().get(LAST_CAMPAIGN)
        if names:
            self.open_campaign(last if last in names else names[0])

    def open_campaign(self, name: str) -> None:
        if self._campaign is not None and self._campaign.name == name:
            return
        try:
            self._ensure_idle()
            self._show(self._library.open_campaign(name))
        except Exception:
            self._refresh_selector()  # revenir à la campagne restée ouverte
            raise

    def gemini_settings(self) -> GeminiSettings:
        return GeminiSettings.from_dict(self._library.load_settings().get(GEMINI))

    def edit_api(self) -> None:
        dialog = ApiDialog(self.gemini_settings(), self)
        if dialog.exec():
            settings = self._library.load_settings()
            self._library.save_settings({**settings, GEMINI: asdict(dialog.settings())})

    def _is_generating(self) -> bool:
        return self._campaign is not None and (
            self.illustration_tab.busy or self.campaign_tab.panel.busy
        )

    def _ensure_idle(self) -> None:
        if self._is_generating():
            raise CampaignError("Attendez la fin de la génération avant de changer de campagne.")

    def _create_campaign(self) -> None:
        self._ensure_idle()
        name, confirmed = QInputDialog.getText(self, "Nouvelle campagne", "Nom :")
        if confirmed:
            self._show(self._library.create_campaign(name))

    def delete_campaign(self) -> None:
        """Met la campagne ouverte à la Corbeille, après confirmation."""
        self._ensure_idle()
        name = self._campaign.name
        question = (
            f"Supprimer la campagne « {name} » avec ses fiches, ses images et ses illustrations ?\n\n"
            "Son dossier ira dans la Corbeille de Windows, d'où vous pourrez le restaurer."
        )
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        if QMessageBox.warning(self, "Supprimer la campagne", question, yes | no, no) != yes:
            return
        self._show(None)  # Windows refuse de déplacer une base encore ouverte
        if not move_to_trash(self._library.campaign_folder(name)):
            self.open_campaign(name)
            raise CampaignError(
                f"« {name} » n'a pas pu être supprimée. Un de ses fichiers est peut-être ouvert "
                "dans un autre logiciel."
            )
        self.open_last_campaign()

    def _show(self, campaign: Campaign | None) -> None:
        self._close_campaign()
        self._campaign = campaign
        self._refresh_selector()
        self.delete_button.setEnabled(campaign is not None)
        if campaign is None:
            self.setWindowTitle("Logiciel MJ")
            welcome = QLabel("Créez une campagne pour commencer.")
            welcome.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.setCentralWidget(welcome)
            return
        self.setWindowTitle(f"{campaign.name} – Logiciel MJ")
        self.campaign_tab = CampaignTab(campaign, self.gemini_settings)
        self.campaign_tab.panel.apiRequested.connect(self.edit_api)
        self.illustration_tab = IllustrationTab(campaign, self.gemini_settings, self.display)
        self.illustration_tab.apiRequested.connect(self.edit_api)
        self.campaign_tab.panel.imageGenerated.connect(self.illustration_tab.refresh)
        self.illustration_tab.entryRequested.connect(self._open_entry)
        self.illustration_tab.saved.connect(self._illustration_saved)
        self.history_tab = HistoryTab(campaign, self.display)
        self.history_tab.regenerateRequested.connect(self._regenerate)
        self.history_tab.variantRequested.connect(self._create_variant)
        tabs = QTabWidget()
        tabs.addTab(self.campaign_tab, "Gestion de campagne")
        tabs.addTab(self.illustration_tab, "Illustrations")
        tabs.addTab(self.history_tab, "Historique")
        tabs.currentChanged.connect(self._tab_changed)
        self.setCentralWidget(tabs)
        settings = self._library.load_settings()
        self._library.save_settings({**settings, LAST_CAMPAIGN: campaign.name})

    def _tab_changed(self) -> None:
        # Les deux onglets lisent la même base : enregistrer, puis relire.
        self.campaign_tab.panel.flush()
        self.illustration_tab.refresh()
        self._illustration_saved()

    def _illustration_saved(self) -> None:
        if self.centralWidget().currentWidget() is self.history_tab:
            self.history_tab.refresh()

    def _regenerate(self, illustration: Illustration) -> None:
        if self.illustration_tab.load_scene(illustration):
            self.centralWidget().setCurrentWidget(self.illustration_tab)

    def _create_variant(self, illustration: Illustration) -> None:
        self.illustration_tab.request_variant(illustration)
        if self.illustration_tab.busy:
            self.centralWidget().setCurrentWidget(self.illustration_tab)

    def _open_entry(self, entry_id: int) -> None:
        self.centralWidget().setCurrentWidget(self.campaign_tab)
        self.campaign_tab.open_entry(entry_id)

    def _refresh_selector(self) -> None:
        self.selector.clear()
        self.selector.addItems(self._library.campaign_names())
        name = self._campaign.name if self._campaign else ""
        self.selector.setCurrentIndex(self.selector.findText(name) if name else -1)

    def _close_campaign(self) -> None:
        if self._campaign is not None:
            self.illustration_tab.dictation.cancel()
            self.campaign_tab.panel.flush()
            self._campaign.close()
            self.display.clear()
            self._campaign = None
            self.campaign_tab = self.illustration_tab = self.history_tab = None

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._is_generating():
            question = "Une génération est en cours. Quitter fera perdre l'image. Quitter ?"
            if QMessageBox.question(self, "Quitter", question) != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self.display.stop()
        self._close_campaign()
        super().closeEvent(event)
