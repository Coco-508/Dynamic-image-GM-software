"""Préparation de l'image d'une fiche : le MJ voit et corrige le texte envoyé à Gemini."""

from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core.campaign import Entry
from ..core.gemini import ASPECT_RATIOS

DEFAULT_RATIOS = {"character": "3:4", "location": "16:9"}


class EntryImageDialog(QDialog):
    def __init__(self, entry: Entry, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(f"Générer une image de « {entry.title} »")
        self.resize(520, 340)
        self._notes = entry.body.strip()
        self.text = QPlainTextEdit(placeholderText="Décrivez ce que l'image doit montrer…")
        # Les notes peuvent contenir des secrets : jamais reprises sans un clic du MJ.
        self.text.setPlainText(entry.appearance if entry.role else "")
        self.text.textChanged.connect(self._update_button)
        self.notes_button = QPushButton("Ajouter les notes de la fiche")
        self.notes_button.setEnabled(bool(self._notes))
        self.notes_button.clicked.connect(self._add_notes)
        self.ratio = QComboBox()
        self.ratio.addItems(ASPECT_RATIOS)
        self.ratio.setCurrentText(DEFAULT_RATIOS.get(entry.role, "1:1"))
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.generate_button = self.buttons.addButton(
            "Générer", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        form = QFormLayout()
        form.addRow("Format", self.ratio)
        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Seuls ce texte, le titre et la catégorie de la fiche sont envoyés à Gemini. "
                "Retirez-en les secrets. Chaque génération est facturée.",
                wordWrap=True,
            )
        )
        layout.addWidget(self.text)
        layout.addWidget(self.notes_button)
        layout.addLayout(form)
        layout.addWidget(self.buttons)
        self._update_button()

    def _add_notes(self) -> None:
        self.text.setPlainText(f"{self.text.toPlainText().strip()}\n{self._notes}".strip())
        self.notes_button.setEnabled(False)

    def _update_button(self) -> None:
        self.generate_button.setEnabled(bool(self.text.toPlainText().strip()))
