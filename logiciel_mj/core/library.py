"""Dossier de données : liste des campagnes et réglages généraux."""

import json
import re
from pathlib import Path

from .campaign import DB_NAME, Campaign, CampaignError

_RESERVED = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)(\..*)?", re.IGNORECASE)


class Library:
    def __init__(self, root: Path):
        self.root = root
        self._campaigns = root / "Campaigns"
        self._settings_file = root / "Settings" / "settings.json"
        self._campaigns.mkdir(parents=True, exist_ok=True)

    def campaign_names(self) -> list[str]:
        folders = (f for f in self._campaigns.iterdir() if (f / DB_NAME).is_file())
        return sorted((f.name for f in folders), key=str.casefold)

    def create_campaign(self, name: str) -> Campaign:
        # Le nom sert de nom de dossier : une campagne se copie donc telle quelle.
        name = name.strip()
        if not name or name.endswith(".") or re.search(r'[<>:"/\\|?*\x00-\x1f]', name):
            raise CampaignError('Nom vide, terminé par un point ou contenant < > : " / \\ | ? *')
        if _RESERVED.fullmatch(name):
            raise CampaignError(f"« {name} » est un nom réservé par Windows.")
        folder = self._campaigns / name
        if folder.exists():
            raise CampaignError(f"La campagne « {name} » existe déjà.")
        return Campaign.create(folder)

    def campaign_folder(self, name: str) -> Path:
        return self._campaigns / name

    def open_campaign(self, name: str) -> Campaign:
        return Campaign(self.campaign_folder(name))

    def load_settings(self) -> dict:
        try:
            settings = json.loads(self._settings_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return settings if isinstance(settings, dict) else {}

    def save_settings(self, settings: dict) -> None:
        self._settings_file.parent.mkdir(exist_ok=True)
        text = json.dumps(settings, ensure_ascii=False, indent=2)
        self._settings_file.write_text(text, encoding="utf-8")
