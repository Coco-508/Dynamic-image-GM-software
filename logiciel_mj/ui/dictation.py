"""Bouton de dictée : enregistre le micro, puis fait transcrire par Gemini."""

import time
from collections.abc import Callable

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import QPushButton

from ..core import credentials, gemini
from ..core.campaign import CampaignError
from ..core.recorder import MAX_SECONDS, Recorder
from .background import BackgroundCall


class DictationButton(QPushButton):
    transcribed = Signal(str)
    message = Signal(str)  # état ou erreur, à montrer au MJ
    apiRequested = Signal()

    def __init__(self, model: Callable[[], str], names: Callable[[], list[str]]):
        """`names` : noms propres de la scène, pour aider l'orthographe."""
        super().__init__()
        self._model = model
        self._names = names
        self.recorder = Recorder()
        self._recording = False
        self._started = 0.0
        self._timer = QTimer(self, interval=250)
        self._timer.timeout.connect(self._tick)
        self._call = BackgroundCall(self)
        self._call.succeeded.connect(self._succeeded)
        self._call.failed.connect(self._failed)
        self.clicked.connect(self._toggle)
        self._idle()

    def cancel(self) -> None:
        """Coupe le micro sans rien envoyer."""
        if self._recording:
            self._idle()
            self.recorder.cancel()

    def _idle(self) -> None:
        self._recording = False
        self._timer.stop()
        self.setText("🎤 Dicter")
        self.setEnabled(True)

    def _toggle(self) -> None:
        if self._recording:
            self._transcribe()
        elif credentials.read_key() is None:
            self.message.emit("Enregistrez d'abord votre clé API Gemini, puis relancez.")
            self.apiRequested.emit()
        else:
            try:
                self.recorder.start()
            except CampaignError as error:
                self.message.emit(str(error))
                return
            self._recording = True
            self._started = time.monotonic()
            self._timer.start()
            self._tick()

    def _tick(self) -> None:
        seconds = int(time.monotonic() - self._started)
        self.setText(f"■ Terminer ({seconds // 60}:{seconds % 60:02})")
        if seconds >= MAX_SECONDS:
            self._transcribe()

    def _transcribe(self) -> None:
        self._idle()
        try:
            sound = self.recorder.stop()
        except (CampaignError, OSError) as error:
            self.message.emit(str(error))
            return
        api_key, model, names = credentials.read_key(), self._model(), self._names()
        self.setText("Transcription…")
        self.setEnabled(False)
        self._call.start(lambda: gemini.transcribe(api_key, model, sound, names))

    def _succeeded(self, text: str) -> None:
        self._idle()
        self.transcribed.emit(text)

    def _failed(self, message: str) -> None:
        self._idle()
        self.message.emit(message)
