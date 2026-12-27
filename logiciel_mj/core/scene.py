"""Traduit une scène choisie par le MJ en contenu envoyé à Gemini."""

import base64
import io
from dataclasses import dataclass
from pathlib import Path

from PIL import Image as PilImage
from PIL import ImageOps

from .campaign import CampaignError

MAX_REFERENCES = 14  # limite documentée par requête
RELIABLE_CHARACTERS = 4  # au-delà, la ressemblance n'est plus garantie par la documentation
MAX_RAW_BYTES = 14_000_000  # 20 Mo par requête, base64 compris
MIME_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}

RULES = """Consignes :
- Reproduis fidèlement chaque personnage d'après son image de référence : visage, morphologie, \
cheveux, vêtements et attributs distinctifs.
- Ne mélange jamais les caractéristiques de deux personnages et n'en représente aucun deux fois.
- Reprends l'architecture et l'ambiance de l'image du lieu, mais pas les personnes qui y figurent.
- Reproduis fidèlement chaque autre élément d'après ses images de référence (forme, matières, \
couleurs) et intègre-le à l'endroit que la scène indique.
- Compose une seule image cohérente ; n'aligne pas les images de référence côte à côte.
- N'ajoute ni texte, ni légende, ni bordure."""


@dataclass(frozen=True)
class Subject:
    """Un personnage, un lieu ou un autre élément de la scène, avec l'image choisie pour le représenter."""

    entry_id: int | None
    title: str
    appearance: str
    image: Path | None


@dataclass(frozen=True)
class Variant:
    """Illustration existante à modifier, et la modification demandée."""

    illustration_id: int
    image: Path
    instruction: str


@dataclass(frozen=True)
class Scene:
    description: str
    characters: tuple[Subject, ...] = ()
    location: Subject | None = None
    variant: Variant | None = None
    others: tuple[Subject, ...] = ()  # une entrée par image, donc parfois plusieurs par fiche

    def subjects(self) -> list[Subject]:
        return [*self.characters, *([self.location] if self.location else []), *self.others]

    def without_image(self) -> list[Subject]:
        return [s for s in self.subjects() if s.image is None]


def check_scene(scene: Scene) -> None:
    if not scene.description.strip():
        raise CampaignError("Décrivez la scène avant de lancer la génération.")
    if len(scene.subjects()) - len(scene.without_image()) > MAX_REFERENCES:
        raise CampaignError(f"Gemini accepte au plus {MAX_REFERENCES} images de référence.")


def build_input(scene: Scene) -> list[dict]:
    """Chaque image suit immédiatement le texte qui la nomme et la décrit."""
    if scene.variant:
        return _variant_input(scene.variant)
    check_scene(scene)
    files = [s.image for s in scene.subjects() if s.image]
    try:
        shrink = sum(f.stat().st_size for f in files) > MAX_RAW_BYTES
        parts = [_text("Crée une illustration de jeu de rôle à partir des éléments suivants.")]
        for character in scene.characters:
            parts += _subject_parts("Personnage", character, shrink)
        if scene.location:
            parts += _subject_parts("Lieu", scene.location, shrink)
        parts += _other_parts(scene.others, shrink)
    except OSError as error:
        raise CampaignError(f"Image de référence illisible : {error}") from error
    names = ", ".join(c.title for c in scene.characters)
    present = f"Personnages présents dans la scène : {names}.\n\n" if names else ""
    parts.append(_text(f"{present}Scène à illustrer :\n{scene.description.strip()}\n\n{RULES}"))
    return parts


def build_entry_input(title: str, category: str, role: str | None, text: str) -> list[dict]:
    """Requête pour l'image d'une seule fiche ; `text` a été relu par le MJ."""
    if not text.strip():
        raise CampaignError("Décrivez ce que l'image doit montrer.")
    framing = {
        "character": "Montre ce personnage seul, en entier et bien visible, sur un fond sobre.",
        "location": "Montre ce lieu dans son ensemble, sans personnage au premier plan.",
    }.get(role, "Montre ce sujet seul et bien visible, sur un fond sobre.")
    return [
        _text(
            f"Crée une illustration de jeu de rôle pour « {title} » (catégorie : {category}).\n"
            f"Description : {text.strip()}\n\n{framing} N'ajoute ni texte, ni légende, ni bordure."
        )
    ]


def _variant_input(variant: Variant) -> list[dict]:
    if not variant.instruction.strip():
        raise CampaignError("Décrivez la modification souhaitée.")
    try:
        shrink = variant.image.stat().st_size > MAX_RAW_BYTES
        image = _image_part(variant.image, shrink)
    except OSError as error:
        raise CampaignError(f"Illustration d'origine illisible : {error}") from error
    return [
        _text("Voici une illustration de jeu de rôle existante."),
        image,
        _text(
            f"Crée une variante de cette illustration.\nModification : {variant.instruction.strip()}\n\n"
            "Conserve tout ce que la modification ne concerne pas : style, composition, décor, "
            "visage, vêtements et attributs de chaque personnage. "
            "N'ajoute ni texte, ni légende, ni bordure."
        ),
    ]


def prompt_text(parts: list[dict]) -> str:
    """Partie textuelle de la requête, conservée avec l'illustration."""
    return "\n\n".join(p["text"] for p in parts if p["type"] == "text")


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


def _subject_parts(kind: str, subject: Subject, shrink: bool) -> list[dict]:
    source = "image de référence ci-après" if subject.image else "aucune image de référence"
    lines = [f"{kind} « {subject.title} » ({source})."]
    if appearance := subject.appearance.strip():
        lines.append(f"Apparence : {appearance}")
    parts = [_text("\n".join(lines))]
    if subject.image:
        parts.append(_image_part(subject.image, shrink))
    return parts


def _other_parts(others: tuple[Subject, ...], shrink: bool) -> list[dict]:
    """Regroupe les images d'une même fiche, sinon Gemini dessinerait l'élément plusieurs fois."""
    groups: dict[int | None, list[Subject]] = {}
    for other in others:
        groups.setdefault(other.entry_id, []).append(other)
    parts = []
    for group in groups.values():
        source = "image de référence ci-après"
        if len(group) > 1:
            source = f"{len(group)} images de référence du même élément ci-après"
        parts.append(_text(f"Autre élément « {group[0].title} » ({source})."))
        parts += [_image_part(other.image, shrink) for other in group]
    return parts


def _image_part(path: Path, shrink: bool) -> dict:
    mime_type, data = MIME_TYPES[path.suffix], path.read_bytes()
    if shrink:
        mime_type, data = "image/jpeg", _shrink(data)
    return {"type": "image", "mime_type": mime_type, "data": base64.b64encode(data).decode("ascii")}


def _shrink(data: bytes) -> bytes:
    """Réduit une image, seulement quand les originaux dépassent la limite de requête."""
    with PilImage.open(io.BytesIO(data)) as source:
        picture = ImageOps.exif_transpose(source)
        picture.thumbnail((1536, 1536))
        output = io.BytesIO()
        picture.convert("RGB").save(output, "JPEG", quality=88)
    return output.getvalue()
