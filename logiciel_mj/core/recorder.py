"""Enregistrement du micro par défaut de Windows (commandes MCI, sans dépendance)."""

import array
import ctypes
import tempfile
import wave
from pathlib import Path

from .campaign import CampaignError

MAX_SECONDS = 300  # environ 10 Mo, sous la limite de 20 Mo d'une requête
_MIN_SECONDS = 0.3
_SILENCE_PEAK = 100  # sur 32 767
_FORMAT = (
    "time format ms bitspersample 16 channels 1 samplespersec 16000 bytespersec 32000 alignment 2"
)
_NO_MICROPHONE = (
    "Micro indisponible. Vérifiez qu'il est branché et autorisé dans Paramètres Windows > "
    "Confidentialité et sécurité > Microphone."
)


def _mci(command: str) -> None:
    if ctypes.windll.winmm.mciSendStringW(command, None, 0, None):
        raise CampaignError(_NO_MICROPHONE)


class Recorder:
    """MCI lie l'enregistrement au fil qui l'a ouvert : tout appeler depuis le même fil."""

    def __init__(self) -> None:
        self._open = False

    def start(self) -> None:
        self.cancel()
        _mci("open new type waveaudio alias dictee")
        self._open = True
        try:
            _mci(f"set dictee {_FORMAT}")
            _mci("record dictee")
        except CampaignError:
            self.cancel()
            raise

    def stop(self) -> bytes:
        """Arrête et renvoie le fichier WAV ; il ne reste rien sur le disque."""
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "dictee.wav"
            try:
                _mci("stop dictee")
                _mci(f'save dictee "{file}"')
            finally:
                self.cancel()
            data = file.read_bytes()
            _check_sound(file)
        return data

    def cancel(self) -> None:
        if self._open:
            self._open = False
            _mci("close dictee")


def _check_sound(file: Path) -> None:
    """Évite d'envoyer un silence, que l'IA pourrait « transcrire » en inventant du texte."""
    with wave.open(str(file)) as sound:
        frames = sound.readframes(sound.getnframes())
        seconds = sound.getnframes() / sound.getframerate()
    if seconds < _MIN_SECONDS:
        raise CampaignError("Enregistrement trop court.")
    samples = array.array("h", frames)
    if max(max(samples), -min(samples)) < _SILENCE_PEAK:
        raise CampaignError(f"Aucun son enregistré. {_NO_MICROPHONE}")
