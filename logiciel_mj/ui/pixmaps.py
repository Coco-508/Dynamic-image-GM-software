"""Vignettes, décodées par Pillow : Qt Essentials ne lit pas le WebP."""

from functools import lru_cache
from pathlib import Path

from PIL import Image as PilImage
from PIL import ImageOps
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap


@lru_cache(maxsize=2048)  # sûr : un fichier importé n'est jamais modifié
def thumbnail(path: Path | None, size: int) -> QPixmap:
    """Vignette d'une image, ou vignette neutre si elle est absente ou illisible."""
    pixmap = read_pixmap(path, size) if path is not None else None
    if pixmap is None:
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.lightGray)
    return pixmap


def read_pixmap(path: Path, size: int) -> QPixmap | None:
    """Image réduite pour tenir dans un carré, sans cache ; None si elle est illisible."""
    try:
        with PilImage.open(path) as source:
            source.draft("RGB", (size, size))  # décodage JPEG accéléré
            picture = ImageOps.exif_transpose(source)
            picture.thumbnail((size, size))
            picture = picture.convert("RGBA")
    except (OSError, SyntaxError, ValueError, PilImage.DecompressionBombError):
        return None
    data = picture.tobytes()
    width, height = picture.size
    image = QImage(data, width, height, width * 4, QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(image.copy())
