"""Panneau de détail : édition d'une fiche, enregistrée automatiquement."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core import credentials, gemini, scene as scenes
from ..core.campaign import Campaign, CampaignError, Entry
from ..core.gemini import GeminiSettings
from .background import BackgroundCall
from .category_tree import choose_category
from .entry_image_dialog import EntryImageDialog
from .link_dialog import LinkDialog
from .pixmaps import thumbnail

ID_ROLE = Qt.ItemDataRole.UserRole
AUTOSAVE_MS = 800


class EntryPanel(QWidget):
    changed = Signal(int)  # titre ou image de référence modifiés
    entryRequested = Signal(int)  # lien suivi vers une autre fiche
    structureChanged = Signal()  # fiche déplacée ou supprimée
    apiRequested = Signal()
    imageGenerated = Signal()

    def __init__(self, campaign: Campaign, settings: Callable[[], GeminiSettings]):
        super().__init__()
        self._campaign = campaign
        self._settings = settings
        self._generating: Entry | None = None  # pas forcément la fiche affichée
        self._call = BackgroundCall(self)
        self._call.succeeded.connect(self._generated)
        self._call.failed.connect(self._generation_failed)
        self._entry: Entry | None = None
        self._dirty = False
        self._timer = QTimer(self, singleShot=True, interval=AUTOSAVE_MS)
        self._timer.timeout.connect(self.flush)

        self.title = QLineEdit()
        self.tags = QLineEdit(placeholderText="Séparés par des virgules")
        self.appearance = QPlainTextEdit(
            placeholderText="Physique, vêtements, ambiance… Seul texte de la fiche envoyé à Gemini.",
            tabChangesFocus=True,
        )
        self.appearance.setFixedHeight(64)
        self.body = QPlainTextEdit(placeholderText="Notes du MJ (jamais envoyées à Gemini sans votre accord)…")
        for signal in (
            self.title.textEdited,
            self.tags.textEdited,
            self.appearance.textChanged,
            self.body.textChanged,
        ):
            signal.connect(self._mark_dirty)

        self.favorite = QCheckBox("Favori (affiché en premier dans Illustrations)")
        self.favorite.clicked.connect(self._set_favorite)

        self._preview = QLabel(alignment=Qt.AlignmentFlag.AlignCenter)
        self.gallery = QListWidget()
        self.gallery.setViewMode(QListWidget.ViewMode.IconMode)
        self.gallery.setMovement(QListWidget.Movement.Static)
        self.gallery.setIconSize(QSize(72, 72))
        self.gallery.setFixedHeight(116)
        self.gallery.currentItemChanged.connect(lambda *_: self._update_image_buttons())
        self._dates = QLabel()

        self.links = QListWidget()
        self.links.setFlow(QListWidget.Flow.LeftToRight)
        self.links.setWrapping(True)
        self.links.setSpacing(2)
        self.links.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.links.setFixedHeight(64)
        self.links.setToolTip("Fiches liées. Double-cliquez pour ouvrir.")
        self.links.itemDoubleClicked.connect(lambda i: self.entryRequested.emit(i.data(ID_ROLE)))
        self.links.currentItemChanged.connect(lambda item, _: self._unlink.setEnabled(bool(item)))
        self.link_button = QPushButton("Lier…")
        self.link_button.clicked.connect(self._add_links)
        self._unlink = QPushButton("Délier", enabled=False)
        self._unlink.clicked.connect(self._remove_link)

        add_image = QPushButton("Importer…")
        add_image.clicked.connect(self._choose_images)
        self.generate_button = QPushButton("Générer…")
        self.generate_button.setToolTip("Créer une image de cette fiche avec Gemini")
        self.generate_button.clicked.connect(self.generate_image)
        self.image_status = QLabel(wordWrap=True)
        self.image_status.hide()
        self._reference = QPushButton("Choisir comme ★")
        self._reference.setToolTip("Définir comme image de référence")
        self._reference.clicked.connect(self._set_reference)
        self._remove = QPushButton("Retirer")
        self._remove.setToolTip("Supprimer l'image sélectionnée")
        self._remove.clicked.connect(self._delete_image)
        move = QPushButton("Déplacer la fiche…")
        move.clicked.connect(self._move_entry)
        delete = QPushButton("Supprimer la fiche")
        delete.clicked.connect(self._delete_entry)

        form = self._form = QFormLayout()
        form.addRow("Titre", self.title)
        form.addRow("Tags", self.tags)
        form.addRow("", self.favorite)
        form.addRow("Apparence", self.appearance)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(form)
        layout.addWidget(self._preview)
        layout.addWidget(self.gallery)
        layout.addLayout(self._row(add_image, self.generate_button, self._reference, self._remove))
        layout.addWidget(self.image_status)
        layout.addWidget(self.body, stretch=1)
        link_buttons = QVBoxLayout()
        link_buttons.addWidget(self.link_button)
        link_buttons.addWidget(self._unlink)
        link_row = QHBoxLayout()
        link_row.addWidget(QLabel("Liens"))
        link_row.addWidget(self.links, stretch=1)
        link_row.addLayout(link_buttons)
        layout.addLayout(link_row)
        layout.addWidget(self._dates)
        layout.addLayout(self._row(move, delete))
        self.show_entry(None)

    @staticmethod
    def _row(*widgets: QWidget) -> QHBoxLayout:
        row = QHBoxLayout()
        for widget in widgets:
            row.addWidget(widget)
        return row

    def show_entry(self, entry_id: int | None) -> None:
        self.flush()
        self._entry = self._campaign.entry(entry_id) if entry_id is not None else None
        self.setEnabled(self._entry is not None)
        self.title.setText(self._entry.title if self._entry else "")
        self.tags.setText(", ".join(self._entry.tags) if self._entry else "")
        self.favorite.setChecked(self._entry is not None and self._entry.favorite)
        for field, text in (
            (self.appearance, self._entry.appearance if self._entry else ""),
            (self.body, self._entry.body if self._entry else ""),
        ):
            field.blockSignals(True)
            field.setPlainText(text)
            field.blockSignals(False)
        # Seuls les personnages et les lieux entrent dans les scènes.
        illustrated = self._entry is not None and self._entry.role is not None
        self._form.setRowVisible(self.favorite, illustrated)
        self._form.setRowVisible(self.appearance, illustrated)
        self._show_images()
        self._show_links()
        self._show_dates()

    def flush(self) -> None:
        """Enregistre immédiatement les modifications en attente."""
        self._timer.stop()
        if not self._dirty or self._entry is None:
            return
        # Un titre momentanément vide ne doit pas faire perdre le reste.
        title = self.title.text().strip() or self._entry.title
        self._campaign.update_entry(
            self._entry.id,
            title,
            self.body.toPlainText(),
            self.tags.text().split(","),
            self.appearance.toPlainText(),
        )
        self._dirty = False
        self._entry = self._campaign.entry(self._entry.id)
        self._show_dates()
        self.changed.emit(self._entry.id)

    def _set_favorite(self, checked: bool) -> None:
        self._campaign.set_favorite(self._entry.id, checked)

    def _mark_dirty(self) -> None:
        self._dirty = True
        self._timer.start()

    def _show_dates(self) -> None:
        if self._entry is None:
            self._dates.clear()
            return
        created, updated = (
            d.strftime("%d/%m/%Y %H:%M") for d in (self._entry.created_at, self._entry.updated_at)
        )
        self._dates.setText(f"Créée le {created} · modifiée le {updated}")

    # --- Images ---

    def _show_images(self) -> None:
        images = self._entry.images if self._entry else []
        self.gallery.clear()
        for image in images:
            item = QListWidgetItem(QIcon(thumbnail(image.path, 72)), "★" if image.is_reference else "")
            item.setData(ID_ROLE, image.id)
            self.gallery.addItem(item)
        reference = next((i.path for i in images if i.is_reference), None)
        self._preview.setPixmap(thumbnail(reference, 160))
        self._update_image_buttons()

    def _images_changed(self) -> None:
        self._entry = self._campaign.entry(self._entry.id)
        self._show_images()
        self._show_dates()
        self.changed.emit(self._entry.id)

    def _update_image_buttons(self) -> None:
        selected = self.gallery.currentItem() is not None
        self._reference.setEnabled(selected)
        self._remove.setEnabled(selected)

    def _choose_images(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self, "Importer des images", "", "Images (*.png *.jpg *.jpeg *.webp)"
        )
        self.import_images([Path(f) for f in files])

    def import_images(self, files: list[Path]) -> None:
        errors = []
        for file in files:
            try:
                self._campaign.import_image(self._entry.id, file)
            except CampaignError as error:
                errors.append(str(error))
        self._images_changed()
        if errors:
            raise CampaignError("\n".join(errors))

    def _set_reference(self) -> None:
        self._campaign.set_reference(self.gallery.currentItem().data(ID_ROLE))
        self._images_changed()

    def _delete_image(self) -> None:
        if self._confirm("Supprimer définitivement cette image de la campagne ?"):
            self._campaign.delete_image(self.gallery.currentItem().data(ID_ROLE))
            self._images_changed()

    # --- Génération ---

    @property
    def busy(self) -> bool:
        return self._generating is not None

    def generate_image(self) -> None:
        self.flush()
        api_key = credentials.read_key()
        if api_key is None:
            self._show_status("Enregistrez d'abord votre clé API Gemini, puis relancez.")
            self.apiRequested.emit()
            return
        entry = self._entry
        dialog = EntryImageDialog(entry, self)
        if self.busy or not dialog.exec():
            return
        category = next(c.name for c in self._campaign.categories() if c.id == entry.category_id)
        parts = scenes.build_entry_input(
            entry.title, category, entry.role, dialog.text.toPlainText()
        )
        # 1K suffit pour une référence, et coûte moins cher.
        settings = replace(
            self._settings(), aspect_ratio=dialog.ratio.currentText(), image_size="1K"
        )
        self._generating = entry
        self.generate_button.setEnabled(False)
        self._show_status(f"Génération de l'image de « {entry.title} »…")
        self._call.start(lambda: gemini.generate(api_key, settings, parts))

    def _generated(self, image: gemini.GeneratedImage) -> None:
        entry = self._finish_generation()
        try:
            self._campaign.add_generated_image(entry.id, image)
        except CampaignError as error:
            self._show_status(str(error))
            return
        self._show_status(f"Image ajoutée à la fiche « {entry.title} ».")
        if self._entry is not None and self._entry.id == entry.id:
            self._images_changed()
        else:
            self.changed.emit(entry.id)
        self.imageGenerated.emit()

    def _generation_failed(self, message: str) -> None:
        entry = self._finish_generation()
        self._show_status(f"« {entry.title} » : {message}")

    def _finish_generation(self) -> Entry:
        entry, self._generating = self._generating, None
        self.generate_button.setEnabled(True)
        return entry

    def _show_status(self, text: str) -> None:
        self.image_status.setText(text)
        self.image_status.show()

    # --- Liens ---

    def _show_links(self) -> None:
        self.links.clear()
        for linked in self._campaign.linked_entries(self._entry.id) if self._entry else []:
            item = QListWidgetItem(f"{linked.title} ({linked.category})")
            item.setData(ID_ROLE, linked.id)
            self.links.addItem(item)
        self._unlink.setEnabled(False)

    def _add_links(self) -> None:
        linked = {e.id for e in self._campaign.linked_entries(self._entry.id)}
        dialog = LinkDialog(self._campaign, {self._entry.id, *linked}, self)
        if dialog.exec():
            for entry_id in dialog.selected_ids():
                self._campaign.link_entries(self._entry.id, entry_id)
            self._show_links()

    def _remove_link(self) -> None:
        self._campaign.unlink_entries(self._entry.id, self.links.currentItem().data(ID_ROLE))
        self._show_links()

    # --- Fiche ---

    def _move_entry(self) -> None:
        confirmed, target = choose_category(
            self, self._campaign, "Déplacer la fiche", {self._entry.category_id}
        )
        if confirmed:
            self.flush()
            self._campaign.move_entry(self._entry.id, target)
            self.structureChanged.emit()

    def _delete_entry(self) -> None:
        if self.busy and self._generating.id == self._entry.id:
            raise CampaignError("Attendez la fin de la génération de l'image de cette fiche.")
        if self._confirm(f"Supprimer définitivement « {self._entry.title} » et ses images ?"):
            self._timer.stop()
            self._dirty = False
            self._campaign.delete_entry(self._entry.id)
            self.structureChanged.emit()

    def _confirm(self, question: str) -> bool:
        answer = QMessageBox.question(self, "Confirmation", question)
        return answer == QMessageBox.StandardButton.Yes
