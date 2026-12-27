"""Onglet 2 : composer une scène et générer son illustration."""

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSize, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QTextCursor
from PySide6.QtWidgets import (
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ..core import credentials, gemini, scene as scenes
from ..core.campaign import Campaign, CampaignError, Illustration, IllustrationSubject
from ..core.gemini import GeminiSettings
from ..core.scene import Scene, Subject, Variant
from .background import BackgroundCall
from .dictation import DictationButton
from .entry_image_picker import EntryImagePicker
from .entry_picker import EntryPicker, ImagePicker
from .image_view import ImageView
from .pixmaps import read_pixmap, thumbnail
from .player_display import DisplayControls, PlayerDisplay

PATH_ROLE = Qt.ItemDataRole.UserRole


class IllustrationTab(QWidget):
    apiRequested = Signal()
    entryRequested = Signal(int)
    saved = Signal()  # une illustration vient d'être enregistrée

    def __init__(
        self, campaign: Campaign, settings: Callable[[], GeminiSettings], display: PlayerDisplay
    ):
        super().__init__()
        self._campaign = campaign
        self._settings = settings
        self._pending: tuple[Scene, GeminiSettings] | None = None
        self._job = BackgroundCall(self)
        self._job.succeeded.connect(self._succeeded)
        self._job.failed.connect(self._failed)

        empty = "Aucune fiche. Ajoutez-en dans la catégorie « {} » de l'onglet Gestion de campagne."
        self.characters = EntryPicker("Personnages", empty.format("Personnages"))
        self.locations = EntryPicker("Lieu (facultatif)", empty.format("Lieux"), exclusive=True)
        self.others = ImagePicker("Autres (facultatif)", "Aucune image dans les autres catégories.")
        for picker in (self.characters, self.locations, self.others):
            picker.entryRequested.connect(self.entryRequested)
        self.locations.changed.connect(self._show_location_images)
        self.location_images = QListWidget()
        self.location_images.setViewMode(QListWidget.ViewMode.IconMode)
        self.location_images.setMovement(QListWidget.Movement.Static)
        self.location_images.setWrapping(False)
        self.location_images.setIconSize(QSize(72, 72))
        self.location_images.setFixedHeight(100)
        self.location_images.setToolTip("Image du lieu à utiliser")
        self.locations.layout().addWidget(self.location_images)
        self._shown_location: int | None = None

        self.description = QPlainTextEdit(placeholderText="Décrivez la scène à illustrer…")
        self.description.setMaximumHeight(110)
        self.generate_button = QPushButton("Générer")
        self.generate_button.clicked.connect(self.generate)
        self.dictation = DictationButton(lambda: settings().transcription_model, self._names)
        self.dictation.transcribed.connect(self._insert_dictation)
        self.dictation.message.connect(self.status_message)
        self.dictation.apiRequested.connect(self.apiRequested)
        self.entry_image_button = QPushButton("Image d'une fiche…")
        self.entry_image_button.clicked.connect(self.choose_entry_image)
        choose = QPushButton("Choisir un fichier…")
        choose.clicked.connect(self.choose_image)
        folder = QPushButton("Ouvrir le dossier")
        folder.clicked.connect(self._open_folder)
        self.progress = QProgressBar(minimum=0, maximum=0, textVisible=False)
        self.progress.hide()
        self.status = QLabel(wordWrap=True)
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.preview = ImageView()
        self.preview.setMinimumSize(320, 160)
        self.controls = DisplayControls(display)

        choices = QSplitter(Qt.Orientation.Vertical)
        choices.addWidget(self.characters)
        extras = QSplitter()
        extras.addWidget(self.locations)
        extras.addWidget(self.others)
        extras.setSizes([300, 300])
        choices.addWidget(extras)
        right = QGroupBox("Scène")
        right_layout = QVBoxLayout(right)
        right_layout.addWidget(self.description)
        buttons = QHBoxLayout()
        buttons.addWidget(self.dictation)
        buttons.addWidget(self.generate_button, stretch=1)
        right_layout.addLayout(buttons)
        sources = QHBoxLayout()
        for button in (self.entry_image_button, choose, folder):
            sources.addWidget(button)
        right_layout.addLayout(sources)
        right_layout.addWidget(self.progress)
        right_layout.addWidget(self.status)
        right_layout.addWidget(self.preview, stretch=1)
        right_layout.addWidget(self.controls)
        splitter = QSplitter()
        splitter.addWidget(choices)
        splitter.addWidget(right)
        splitter.setSizes([600, 580])
        QVBoxLayout(self).addWidget(splitter)
        self.refresh()

    @property
    def busy(self) -> bool:
        return self._pending is not None

    def refresh(self) -> None:
        self._shown_location = None  # ses images ont pu changer
        self.characters.set_entries(self._campaign.entries_with_role("character"))
        self.locations.set_entries(self._campaign.entries_with_role("location"))
        self.others.set_images(self._campaign.other_images())

    def scene(self) -> Scene:
        characters = tuple(self._subject(i) for i in self.characters.checked_ids())
        location = next((self._subject(i) for i in self.locations.checked_ids()), None)
        chosen = self.location_images.currentItem()
        if location and chosen:
            path = chosen.data(PATH_ROLE)
            location = Subject(location.entry_id, location.title, location.appearance, path)
        # Titre et image seulement : la zone « Apparence » de ces fiches n'est pas visible du MJ.
        others = tuple(
            Subject(entry_id, self._campaign.entry(entry_id).title, "", path)
            for entry_id, path in self.others.checked_images()
        )
        return Scene(self.description.toPlainText().strip(), characters, location, others=others)

    def _subject(self, entry_id: int) -> Subject:
        entry = self._campaign.entry(entry_id)
        reference = next((i.path for i in entry.images if i.is_reference), None)
        return Subject(entry.id, entry.title, entry.appearance, reference)

    def _show_location_images(self) -> None:
        location_id = next(iter(self.locations.checked_ids()), None)
        if location_id is not None and location_id == self._shown_location:
            return
        self._shown_location = location_id
        chosen = self.location_images.currentItem()
        chosen_path = chosen.data(PATH_ROLE) if chosen else None
        self.location_images.clear()
        images = self._campaign.entry(location_id).images if location_id is not None else []
        kept = any(image.path == chosen_path for image in images)
        for image in images:
            item = QListWidgetItem(QIcon(thumbnail(image.path, 72)), "")
            item.setData(PATH_ROLE, image.path)
            self.location_images.addItem(item)
            # Le choix du MJ survit à un changement d'onglet ; sinon, la référence.
            if image.path == chosen_path or (image.is_reference and not kept):
                self.location_images.setCurrentItem(item)
        self.location_images.setVisible(len(images) > 1)

    def generate(self) -> None:
        if self.busy:
            return
        scene = self.scene()
        scenes.check_scene(scene)
        if self._has_key() and self._confirm_missing_images(scene):
            self._start(scene, self._settings())

    def _has_key(self) -> bool:
        if credentials.read_key() is not None:
            return True
        self.status.setText("Enregistrez d'abord votre clé API Gemini, puis relancez.")
        self.apiRequested.emit()
        return False

    def request_variant(self, illustration: Illustration) -> None:
        """Demande la modification voulue, puis génère une variante de l'illustration."""
        if self.busy:
            raise CampaignError("Attendez la fin de la génération en cours.")
        if not self._has_key():
            return
        instruction, confirmed = QInputDialog.getMultiLineText(
            self,
            "Créer une variante",
            "Que faut-il changer ? (par exemple : la même scène de nuit, sous la pluie)\n"
            "Le reste de l'image est conservé. « OK » lance une génération facturée.",
        )
        if not confirmed:
            return

        def subject(saved: IllustrationSubject) -> Subject:
            return Subject(saved.entry_id, saved.title, "", Path(saved.image) if saved.image else None)

        scene = Scene(
            f"{illustration.description}\n\nVariante : {instruction.strip()}",
            tuple(subject(s) for s in illustration.characters),
            subject(illustration.location) if illustration.location else None,
            Variant(illustration.id, illustration.path, instruction),
            tuple(subject(s) for s in illustration.others),
        )
        same_format = {"aspect_ratio": illustration.aspect_ratio, "image_size": illustration.image_size}
        self._start(scene, replace(self._settings(), **same_format))

    def _start(self, scene: Scene, settings: GeminiSettings) -> None:
        api_key = credentials.read_key()
        self._pending = (scene, settings)
        self._show_busy(True)
        message = f"Génération en cours avec {settings.model}…"
        if not scene.variant and len(scene.characters) > scenes.RELIABLE_CHARACTERS:
            message += (
                f"\nAu-delà de {scenes.RELIABLE_CHARACTERS} personnages, "
                "la ressemblance est moins fiable."
            )
        self.status.setText(message)

        def call() -> tuple[gemini.GeneratedImage, str]:
            parts = scenes.build_input(scene)
            return gemini.generate(api_key, settings, parts), scenes.prompt_text(parts)

        self._job.start(call)

    def _names(self) -> list[str]:
        pickers = (self.characters, self.locations, self.others)
        ids = dict.fromkeys(i for picker in pickers for i in picker.checked_ids())
        return [self._campaign.entry(i).title for i in ids]

    def set_description(self, text: str) -> None:
        self.description.setPlainText(text)
        self.description.moveCursor(QTextCursor.MoveOperation.End)  # une dictée s'ajoutera à la suite

    def _insert_dictation(self, text: str) -> None:
        cursor = self.description.textCursor()
        before = self.description.toPlainText()[: cursor.selectionStart()]
        cursor.insertText(text if not before or before[-1].isspace() else f" {text}")
        self.description.setFocus()

    def status_message(self, text: str) -> None:
        self.status.setText(text)

    def _confirm_missing_images(self, scene: Scene) -> bool:
        missing = scene.without_image()
        if not missing:
            return True
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Images de référence manquantes")
        box.setText("Sans image de référence : " + ", ".join(s.title for s in missing) + ".")
        box.setInformativeText(
            "Gemini les inventera d'après leur nom et la zone « Apparence » de leur fiche."
        )
        add = box.addButton("Ajouter une image…", QMessageBox.ButtonRole.ActionRole)
        proceed = box.addButton("Générer quand même", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(box.addButton("Annuler", QMessageBox.ButtonRole.RejectRole))
        box.exec()
        if box.clickedButton() is add:
            self.entryRequested.emit(missing[0].entry_id)
        return box.clickedButton() is proceed

    def _finish(self) -> tuple[Scene, GeminiSettings]:
        pending, self._pending = self._pending, None
        self._show_busy(False)
        return pending

    def _show_busy(self, busy: bool) -> None:
        self.progress.setVisible(busy)
        self.generate_button.setEnabled(not busy)

    def _succeeded(self, result: tuple[gemini.GeneratedImage, str]) -> None:
        image, prompt = result
        scene, settings = self._finish()
        self.status.clear()
        path = self._campaign.save_illustration(image, scene, prompt, settings)
        self._show_preview(path)
        self.status.setText("Illustration enregistrée, visible aussi dans l'Historique.")
        self.saved.emit()

    def _failed(self, message: str) -> None:
        self._finish()
        self.status.setText(message)

    def load_scene(self, illustration: Illustration) -> bool:
        """Reprend une scène de l'historique, sans lancer la génération (facturée)."""
        draft = self.description.toPlainText().strip()
        if draft and draft != illustration.description:
            question = "Remplacer la scène en cours de préparation ?"
            answer = QMessageBox.question(self, "Reprendre une scène", question)
            if answer != QMessageBox.StandardButton.Yes:
                return False
        self.refresh()
        location = illustration.location
        self.set_description(illustration.description)
        self.characters.set_checked({s.entry_id for s in illustration.characters})
        self.locations.set_checked({location.entry_id} if location else set())
        self.others.set_checked_files({s.image for s in illustration.others if s.image})
        if location and location.image:
            for row in range(self.location_images.count()):
                item = self.location_images.item(row)
                if item.data(PATH_ROLE).name == location.image:
                    self.location_images.setCurrentItem(item)
        checked = {*self.characters.checked_ids(), *self.locations.checked_ids()}
        subjects = [*illustration.characters, *([location] if location else [])]
        missing = [s.title for s in subjects if s.entry_id not in checked]
        found = {path.name for _, path in self.others.checked_images()}
        missing += dict.fromkeys(s.title for s in illustration.others if s.image not in found)
        message = "Scène reprise. Modifiez-la si besoin, puis cliquez sur « Générer »."
        if missing:
            message += "\nFiches ou images introuvables : " + ", ".join(missing) + "."
        if not self.busy:
            self.status.setText(message)
        return True

    def choose_image(self) -> None:
        """Met en aperçu une image du disque, par exemple une illustration déjà générée."""
        file, _ = QFileDialog.getOpenFileName(
            self,
            "Choisir une image",
            str(self._campaign.illustrations_folder),
            "Images (*.png *.jpg *.jpeg *.webp *.bmp *.gif)",
        )
        if file:
            self._show_preview(Path(file))
            self.status.setText(f"Aperçu : {Path(file).name}")

    def choose_entry_image(self) -> None:
        """Met en aperçu n'importe quelle image d'une fiche, quelle que soit sa catégorie."""
        dialog = EntryImagePicker(self._campaign, self)
        if dialog.exec() and (selected := dialog.selected()):
            path, title = selected
            self._show_preview(path, title)
            self.status.setText(f"Aperçu : image de la fiche « {title} »")

    def _show_preview(self, path: Path, label: str = "") -> None:
        pixmap = read_pixmap(path, 2048)
        if pixmap is None:
            raise CampaignError(f"« {path.name} » n'est pas une image lisible.")
        self.preview.show_pixmap(pixmap)
        self.controls.set_image(path, label)

    def _open_folder(self) -> None:
        folder = self._campaign.illustrations_folder
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
