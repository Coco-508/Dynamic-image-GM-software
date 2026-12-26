"""Exécution d'un appel réseau hors du fil de l'interface."""

import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

from ..core.campaign import CampaignError


class BackgroundCall(QObject):
    """La fonction confiée à `start` ne doit toucher ni à la base ni aux widgets."""

    succeeded = Signal(object)  # valeur renvoyée par la fonction
    failed = Signal(str)

    def start(self, function: Callable[[], object]) -> None:
        # Fil « daemon » : quitter le logiciel n'attend pas la réponse.
        threading.Thread(target=self._run, args=(function,), daemon=True).start()

    def _run(self, function: Callable[[], object]) -> None:
        try:
            try:
                result = function()
            except CampaignError as error:
                self.failed.emit(str(error))
            except Exception as error:
                self.failed.emit(f"Erreur inattendue : {type(error).__name__} : {error}")
            else:
                self.succeeded.emit(result)
        except RuntimeError:
            pass  # l'onglet a été détruit entre-temps
