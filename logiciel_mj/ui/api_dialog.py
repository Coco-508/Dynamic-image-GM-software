"""Réglages Gemini. La clé va dans Windows, le reste dans settings.json."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

from ..core import credentials, gemini
from ..core.gemini import GeminiSettings


class ApiDialog(QDialog):
    def __init__(self, settings: GeminiSettings, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Gestion des API")
        self.key = QLineEdit(echoMode=QLineEdit.EchoMode.Password)
        self._test = QPushButton("Tester")
        self._test.clicked.connect(self._test_key)
        self._forget = QPushButton("Oublier la clé")
        self._forget.clicked.connect(self._forget_key)
        self.status = QLabel(wordWrap=True)
        self.model = QComboBox(editable=True)
        self.model.addItems(gemini.MODELS)
        self.model.setCurrentText(settings.model)
        self.transcription = QComboBox(editable=True)
        self.transcription.addItems(gemini.TRANSCRIPTION_MODELS)
        self.transcription.setCurrentText(settings.transcription_model)
        self.ratio = QComboBox()
        self.ratio.addItems(gemini.ASPECT_RATIOS)
        self.ratio.setCurrentText(settings.aspect_ratio)
        self.size_box = QComboBox()
        self.size_box.addItems(gemini.IMAGE_SIZES)
        self.size_box.setCurrentText(settings.image_size)

        key_row = QHBoxLayout()
        for widget in (self.key, self._test, self._forget):
            key_row.addWidget(widget)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        note = QLabel(
            "La clé est conservée par le Gestionnaire d'identification Windows. "
            "Chaque génération est facturée par Google sur votre compte ; "
            "une taille plus grande coûte plus cher. La dictée envoie votre voix à Google.",
            wordWrap=True,
        )
        layout = QFormLayout(self)
        layout.addRow("Clé API Gemini", key_row)
        layout.addRow("", self.status)
        layout.addRow("Modèle d'image", self.model)
        layout.addRow("Format", self.ratio)
        layout.addRow("Taille", self.size_box)
        layout.addRow("Modèle de dictée", self.transcription)
        layout.addRow(note)
        layout.addRow(buttons)
        self.setMinimumWidth(560)
        self._show_key_state()

    def settings(self) -> GeminiSettings:
        return GeminiSettings.from_dict(
            {
                "model": self.model.currentText(),
                "aspect_ratio": self.ratio.currentText(),
                "image_size": self.size_box.currentText(),
                "transcription_model": self.transcription.currentText(),
            }
        )

    def _show_key_state(self) -> None:
        saved = credentials.read_key() is not None
        self.key.setPlaceholderText("Clé enregistrée (laisser vide pour la garder)" if saved else "")
        self._forget.setEnabled(saved)

    def _test_key(self) -> None:
        key = self.key.text().strip() or credentials.read_key()
        if not key:
            self.status.setText("Saisissez d'abord une clé.")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            gemini.check_key(key)
        except gemini.GenerationError as error:
            self.status.setText(str(error))
        else:
            self.status.setText("Clé acceptée. La facturation n'est vérifiée qu'à la génération.")
        finally:
            QApplication.restoreOverrideCursor()

    def _forget_key(self) -> None:
        credentials.delete_key()
        self.status.setText("Clé supprimée de Windows.")
        self._show_key_state()

    def _save(self) -> None:
        if key := self.key.text().strip():
            credentials.save_key(key)
        self.accept()
