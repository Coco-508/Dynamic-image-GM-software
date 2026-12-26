import os
import sys

# Deux écrans simulés, à définir avant tout import de PySide6. Chemin relatif :
# Qt prendrait le « : » de « C: » pour un séparateur d'options.
_screens = os.path.relpath(os.path.join(os.path.dirname(__file__), "screens.json"))
os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + _screens.replace("\\", "/")

import pytest
from PIL import Image as PilImage

from logiciel_mj.core import credentials, gemini
from logiciel_mj.core.library import Library


@pytest.fixture(autouse=True)
def isolated_api(monkeypatch):
    """Ni la vraie clé du MJ, ni le vrai Gemini (facturé) ne sont accessibles aux tests."""
    monkeypatch.setattr(credentials, "TARGET", f"LogicielMJ/Tests/{os.getpid()}")
    monkeypatch.setattr(gemini, "BASE_URL", "http://127.0.0.1:9")
    yield
    credentials.delete_key()


@pytest.fixture(autouse=True)
def slot_errors(monkeypatch):
    """Qt avale les exceptions levées dans les slots : elles doivent faire échouer le test."""
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda _kind, error, _trace: errors.append(error))
    yield
    assert errors == []


@pytest.fixture
def library(tmp_path):
    return Library(tmp_path / "data")


@pytest.fixture
def campaign(library):
    campaign = library.create_campaign("Test")
    yield campaign
    campaign.close()


@pytest.fixture
def picture(tmp_path):
    path = tmp_path / "portrait.png"
    PilImage.new("RGB", (40, 60), "darkred").save(path)
    return path
