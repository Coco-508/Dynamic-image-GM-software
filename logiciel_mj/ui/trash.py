"""Suppression récupérable, par la Corbeille de Windows."""

from pathlib import Path

from PySide6.QtCore import QFile


def move_to_trash(path: Path) -> bool:
    return bool(QFile.moveToTrash(str(path)))
