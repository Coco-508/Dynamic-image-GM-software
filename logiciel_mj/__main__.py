"""Point d'entrée : `python -m logiciel_mj`."""

import os
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QLibraryInfo, QLocale, QStandardPaths, QTranslator
from PySide6.QtWidgets import QApplication, QMessageBox

from .core.campaign import CampaignError
from .core.library import Library
from .ui.main_window import MainWindow


def data_folder() -> Path:
    if override := os.environ.get("LOGICIEL_MJ_DATA"):
        return Path(override)
    documents = QStandardPaths.StandardLocation.DocumentsLocation
    return Path(QStandardPaths.writableLocation(documents)) / "Logiciel_JDR"


def show_error(kind, error, trace) -> None:
    """Toute exception levée dans un slot Qt arrive ici."""
    if issubclass(kind, CampaignError):
        QMessageBox.warning(QApplication.activeWindow(), "Action impossible", str(error))
        return
    traceback.print_exception(kind, error, trace)
    QMessageBox.critical(QApplication.activeWindow(), "Erreur inattendue", f"{kind.__name__} : {error}")


def main() -> int:
    app = QApplication(sys.argv)
    sys.excepthook = show_error
    translator = QTranslator(app)
    translations = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
    if translator.load(QLocale(QLocale.Language.French), "qtbase", "_", translations):
        app.installTranslator(translator)
    window = MainWindow(Library(data_folder()))
    window.show()
    try:
        window.open_last_campaign()
    except Exception:  # une campagne illisible ne doit pas empêcher le démarrage
        show_error(*sys.exc_info())
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
