"""Une campagne ouverte : seul point d'accès à sa base et à ses images."""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from PIL import Image as PilImage

from .database import connect, normalize

if TYPE_CHECKING:
    from .gemini import GeminiSettings, GeneratedImage
    from .scene import Scene

DB_NAME = "campaign.db"
IMAGES_DIR = "Images"
ILLUSTRATIONS_DIR = "Illustrations"
IMAGE_SUFFIXES = {"PNG": ".png", "JPEG": ".jpg", "WEBP": ".webp"}

DEFAULT_CATEGORIES = [
    ("Personnages", "character"),
    ("Lieux", "location"),
    ("Quêtes", None),
    ("Objets", None),
    ("Factions", None),
    ("Bestiaire", None),
    ("Événements", None),
]


class CampaignError(ValueError):
    """Opération refusée ; le message est destiné au MJ."""


@dataclass(frozen=True)
class Category:
    id: int
    parent_id: int | None
    name: str


@dataclass(frozen=True)
class EntrySummary:
    id: int
    title: str
    reference: Path | None
    favorite: bool


@dataclass(frozen=True)
class OtherImage:
    """Image d'une fiche qui n'est ni un personnage ni un lieu."""

    entry_id: int
    title: str
    category: str
    path: Path


@dataclass(frozen=True)
class LinkedEntry:
    id: int
    title: str
    category: str


@dataclass(frozen=True)
class Image:
    id: int
    path: Path
    is_reference: bool


@dataclass(frozen=True)
class Entry:
    id: int
    category_id: int
    title: str
    body: str
    appearance: str  # seul texte envoyé à Gemini
    role: str | None  # 'character', 'location' ou None
    tags: list[str]
    images: list[Image]
    favorite: bool
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class IllustrationSubject:
    entry_id: int | None  # None si la fiche a été supprimée depuis
    title: str
    image: str | None  # nom du fichier de référence utilisé


@dataclass(frozen=True)
class Illustration:
    id: int
    path: Path
    created_at: datetime
    description: str
    model: str
    aspect_ratio: str
    image_size: str
    favorite: bool
    characters: list[IllustrationSubject]
    location: IllustrationSubject | None
    parent_id: int | None = None  # illustration dont celle-ci est une variante
    others: list[IllustrationSubject] = field(default_factory=list)  # une entrée par image


def _required(text: str, label: str) -> str:
    text = text.strip()
    if not text:
        raise CampaignError(f"{label} ne peut pas être vide.")
    return text


def _now() -> str:
    return datetime.now().isoformat()


class Campaign:
    def __init__(self, folder: Path):
        self.folder = folder
        self._images = folder / IMAGES_DIR
        self._images.mkdir(exist_ok=True)
        self.illustrations_folder = folder / ILLUSTRATIONS_DIR
        self.illustrations_folder.mkdir(exist_ok=True)
        self._db = connect(folder / DB_NAME)

    @classmethod
    def create(cls, folder: Path) -> "Campaign":
        folder.mkdir(parents=True)
        campaign = cls(folder)
        with campaign._db:
            campaign._db.executemany(
                "INSERT INTO category (name, role, position) VALUES (?, ?, ?)",
                [(name, role, i) for i, (name, role) in enumerate(DEFAULT_CATEGORIES)],
            )
        return campaign

    @property
    def name(self) -> str:
        return self.folder.name

    def close(self) -> None:
        self._db.close()

    # --- Catégories ---

    def categories(self) -> list[Category]:
        """Toutes les catégories, dans l'ordre d'affichage entre sœurs."""
        rows = self._db.execute("SELECT id, parent_id, name FROM category ORDER BY position, id")
        return [Category(**row) for row in rows]

    def add_category(self, name: str, parent_id: int | None = None) -> int:
        name = _required(name, "Le nom de la catégorie")
        with self._db:
            return self._db.execute(
                "INSERT INTO category (parent_id, name, position) VALUES (?, ?, ?)",
                (parent_id, name, self._next_position(parent_id)),
            ).lastrowid

    def rename_category(self, category_id: int, name: str) -> None:
        name = _required(name, "Le nom de la catégorie")
        with self._db:
            self._db.execute("UPDATE category SET name = ? WHERE id = ?", (name, category_id))

    def move_category(self, category_id: int, parent_id: int | None) -> None:
        if parent_id in self.subtree(category_id):
            raise CampaignError("Une catégorie ne peut pas être déplacée dans elle-même.")
        with self._db:
            self._db.execute(
                "UPDATE category SET parent_id = ?, position = ? WHERE id = ?",
                (parent_id, self._next_position(parent_id), category_id),
            )

    def shift_category(self, category_id: int, offset: int) -> None:
        """Décale une catégorie parmi ses sœurs (-1 : monter, +1 : descendre)."""
        categories = self.categories()
        parent_id = next(c.parent_id for c in categories if c.id == category_id)
        siblings = [c.id for c in categories if c.parent_id == parent_id]
        old = siblings.index(category_id)
        new = max(0, min(len(siblings) - 1, old + offset))
        siblings.insert(new, siblings.pop(old))
        with self._db:
            self._db.executemany(
                "UPDATE category SET position = ? WHERE id = ?",
                [(position, id_) for position, id_ in enumerate(siblings)],
            )

    def subtree(self, category_id: int) -> set[int]:
        """La catégorie et toutes ses descendantes."""
        rows = self._db.execute(
            """WITH RECURSIVE sub(id) AS (
                   SELECT ? UNION SELECT c.id FROM category c JOIN sub ON c.parent_id = sub.id
               ) SELECT id FROM sub""",
            (category_id,),
        )
        return {row["id"] for row in rows}

    def is_category_empty(self, category_id: int) -> bool:
        return len(self.subtree(category_id)) == 1 and not self.entries(category_id)

    def delete_category(self, category_id: int, move_content_to: int | None = None) -> None:
        """Supprime une catégorie, après avoir déplacé son contenu si demandé.

        Sans destination, les sous-catégories, fiches et images sont supprimées.
        """
        subtree = self.subtree(category_id)
        if move_content_to in subtree:
            raise CampaignError("Choisissez une destination hors de la catégorie supprimée.")
        files: list[Path] = []
        with self._db:
            if move_content_to is not None:
                self._db.execute(
                    "UPDATE entry SET category_id = ? WHERE category_id = ?",
                    (move_content_to, category_id),
                )
                offset = self._next_position(move_content_to)
                self._db.execute(
                    "UPDATE category SET parent_id = ?, position = position + ? WHERE parent_id = ?",
                    (move_content_to, offset, category_id),
                )
            else:
                marks = ",".join("?" * len(subtree))
                files = self._files(f"entry.category_id IN ({marks})", subtree)
            self._db.execute("DELETE FROM category WHERE id = ?", (category_id,))
        self._remove_files(files)

    def _next_position(self, parent_id: int | None) -> int:
        return self._db.execute(
            "SELECT COALESCE(MAX(position) + 1, 0) FROM category WHERE parent_id IS ?", (parent_id,)
        ).fetchone()[0]

    # --- Fiches ---

    def entries(
        self, category_id: int | None = None, search: str = "", newest_first: bool = False
    ) -> list[EntrySummary]:
        """Fiches d'une catégorie et de ses descendantes (toute la campagne si None).

        Chaque mot de `search` doit figurer dans le titre, le texte ou les tags.
        """
        conditions, params = ["1"], []
        if category_id is not None:
            subtree = self.subtree(category_id)
            conditions.append(f"e.category_id IN ({','.join('?' * len(subtree))})")
            params += subtree
        for word in normalize(search).split():
            conditions.append(
                """(instr(norm(e.title), ?) OR instr(norm(e.body), ?)
                    OR instr(norm(e.appearance), ?) OR EXISTS (
                    SELECT 1 FROM entry_tag t WHERE t.entry_id = e.id AND instr(norm(t.tag), ?)))"""
            )
            params += [word] * 4
        order = "e.created_at DESC, e.id DESC" if newest_first else "norm(e.title), e.id"
        return self._summaries(" AND ".join(conditions), params, order)

    def entries_with_role(self, role: str) -> list[EntrySummary]:
        """Fiches des catégories 'character' ou 'location', favoris en premier."""
        return self._summaries(
            """e.category_id IN (WITH RECURSIVE sub(id) AS (
                   SELECT id FROM category WHERE role = ?
                   UNION SELECT c.id FROM category c JOIN sub ON c.parent_id = sub.id
               ) SELECT id FROM sub)""",
            [role],
            "e.favorite DESC, norm(e.title), e.id",
        )

    def other_images(self) -> list[OtherImage]:
        """Toutes les images des fiches hors personnages et lieux (sous-catégories comprises)."""
        rows = self._db.execute(
            """WITH RECURSIVE sub(id) AS (
                   SELECT id FROM category WHERE role IN ('character', 'location')
                   UNION SELECT c.id FROM category c JOIN sub ON c.parent_id = sub.id
               )
               SELECT e.id, e.title, c.name, i.filename FROM image i
               JOIN entry e ON e.id = i.entry_id JOIN category c ON c.id = e.category_id
               WHERE e.category_id NOT IN (SELECT id FROM sub)
               ORDER BY norm(e.title), e.id, i.is_reference DESC, i.id"""
        )
        return [
            OtherImage(r["id"], r["title"], r["name"], self._images / r["filename"]) for r in rows
        ]

    def _summaries(self, condition: str, params: list, order: str) -> list[EntrySummary]:
        rows = self._db.execute(
            f"""SELECT e.id, e.title, e.favorite, i.filename FROM entry e
                LEFT JOIN image i ON i.entry_id = e.id AND i.is_reference = 1
                WHERE {condition} ORDER BY {order}""",
            params,
        )
        return [
            EntrySummary(
                id=r["id"],
                title=r["title"],
                reference=self._images / r["filename"] if r["filename"] else None,
                favorite=bool(r["favorite"]),
            )
            for r in rows
        ]

    def entry(self, entry_id: int) -> Entry:
        row = self._db.execute("SELECT * FROM entry WHERE id = ?", (entry_id,)).fetchone()
        if row is None:
            raise CampaignError("Cette fiche n'existe plus.")
        tags = self._db.execute(
            "SELECT tag FROM entry_tag WHERE entry_id = ? ORDER BY norm(tag)", (entry_id,)
        )
        images = self._db.execute("SELECT * FROM image WHERE entry_id = ? ORDER BY id", (entry_id,))
        return Entry(
            id=row["id"],
            category_id=row["category_id"],
            title=row["title"],
            body=row["body"],
            appearance=row["appearance"],
            role=self._category_role(row["category_id"]),
            tags=[t["tag"] for t in tags],
            images=[
                Image(i["id"], self._images / i["filename"], bool(i["is_reference"])) for i in images
            ],
            favorite=bool(row["favorite"]),
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def _category_role(self, category_id: int) -> str | None:
        """Rôle de la catégorie ou de son plus proche parent qui en a un."""
        row = self._db.execute(
            """WITH RECURSIVE up(role, parent_id, depth) AS (
                   SELECT role, parent_id, 0 FROM category WHERE id = ?
                   UNION ALL SELECT c.role, c.parent_id, up.depth + 1
                   FROM category c JOIN up ON c.id = up.parent_id
               ) SELECT role FROM up WHERE role IS NOT NULL ORDER BY depth LIMIT 1""",
            (category_id,),
        ).fetchone()
        return row["role"] if row else None

    def add_entry(self, category_id: int, title: str) -> int:
        title, now = _required(title, "Le titre"), _now()
        with self._db:
            return self._db.execute(
                "INSERT INTO entry (category_id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (category_id, title, now, now),
            ).lastrowid

    def update_entry(
        self,
        entry_id: int,
        title: str,
        body: str,
        tags: Iterable[str],
        appearance: str | None = None,
    ) -> None:
        """Met à jour les textes d'une fiche ; `appearance` None reste inchangé."""
        title = _required(title, "Le titre")
        unique_tags = {normalize(t.strip()): t.strip() for t in tags if t.strip()}
        with self._db:
            self._db.execute(
                """UPDATE entry SET title = ?, body = ?, appearance = COALESCE(?, appearance),
                   updated_at = ? WHERE id = ?""",
                (title, body, appearance, _now(), entry_id),
            )
            self._db.execute("DELETE FROM entry_tag WHERE entry_id = ?", (entry_id,))
            self._db.executemany(
                "INSERT INTO entry_tag (entry_id, tag) VALUES (?, ?)",
                [(entry_id, tag) for tag in unique_tags.values()],
            )

    def set_favorite(self, entry_id: int, favorite: bool) -> None:
        with self._db:
            self._db.execute("UPDATE entry SET favorite = ? WHERE id = ?", (favorite, entry_id))

    def move_entry(self, entry_id: int, category_id: int) -> None:
        with self._db:
            self._db.execute(
                "UPDATE entry SET category_id = ?, updated_at = ? WHERE id = ?",
                (category_id, _now(), entry_id),
            )

    def delete_entry(self, entry_id: int) -> None:
        files = self._files("entry.id = ?", [entry_id])
        with self._db:
            self._db.execute("DELETE FROM entry WHERE id = ?", (entry_id,))
        self._remove_files(files)

    # --- Liens entre fiches ---

    def linked_entries(self, entry_id: int) -> list[LinkedEntry]:
        rows = self._db.execute(
            """SELECT e.id, e.title, c.name AS category FROM entry_link l
               JOIN entry e ON e.id = CASE l.low_id WHEN ?1 THEN l.high_id ELSE l.low_id END
               JOIN category c ON c.id = e.category_id
               WHERE ?1 IN (l.low_id, l.high_id) ORDER BY norm(c.name), norm(e.title), e.id""",
            (entry_id,),
        )
        return [LinkedEntry(**row) for row in rows]

    def link_entries(self, first_id: int, second_id: int) -> None:
        """Relie deux fiches dans les deux sens ; sans effet si elles le sont déjà."""
        if first_id != second_id:
            with self._db:
                self._db.execute(
                    "INSERT OR IGNORE INTO entry_link VALUES (?, ?)", sorted((first_id, second_id))
                )

    def unlink_entries(self, first_id: int, second_id: int) -> None:
        with self._db:
            self._db.execute(
                "DELETE FROM entry_link WHERE low_id = ? AND high_id = ?",
                sorted((first_id, second_id)),
            )

    # --- Images ---

    def import_image(self, entry_id: int, source: Path) -> int:
        """Copie l'image telle quelle ; la première d'une fiche devient sa référence."""
        try:
            with PilImage.open(source) as picture:
                suffix = IMAGE_SUFFIXES.get(picture.format)
                picture.verify()
        except (OSError, SyntaxError, ValueError, PilImage.DecompressionBombError) as error:
            raise CampaignError(f"« {source.name} » n'est pas une image lisible.") from error
        if suffix is None:
            raise CampaignError(f"« {source.name} » : seuls PNG, JPEG et WebP sont acceptés.")
        return self._store_image(entry_id, source.read_bytes(), suffix)

    def add_generated_image(self, entry_id: int, image: "GeneratedImage") -> int:
        self.entry(entry_id)  # refuse une fiche supprimée entre-temps
        return self._store_image(entry_id, image.data, image.suffix)

    def _store_image(self, entry_id: int, data: bytes, suffix: str) -> int:
        target = self._images / f"{uuid.uuid4().hex}{suffix}"
        try:
            target.write_bytes(data)
            with self._db:
                image_id = self._db.execute(
                    """INSERT INTO image (entry_id, filename, is_reference) VALUES (?1, ?2,
                       NOT EXISTS (SELECT 1 FROM image WHERE entry_id = ?1 AND is_reference = 1))""",
                    (entry_id, target.name),
                ).lastrowid
                self._touch(entry_id)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return image_id

    def set_reference(self, image_id: int) -> None:
        with self._db:
            entry_id = self._image_entry(image_id)
            self._db.execute("UPDATE image SET is_reference = 0 WHERE entry_id = ?", (entry_id,))
            self._db.execute("UPDATE image SET is_reference = 1 WHERE id = ?", (image_id,))
            self._touch(entry_id)

    def delete_image(self, image_id: int) -> None:
        """Supprime une image ; si c'était la référence, la plus ancienne restante la remplace."""
        files = self._files("image.id = ?", [image_id])
        with self._db:
            entry_id = self._image_entry(image_id)
            self._db.execute("DELETE FROM image WHERE id = ?", (image_id,))
            self._db.execute(
                """UPDATE image SET is_reference = 1
                   WHERE id = (SELECT MIN(id) FROM image WHERE entry_id = ?1)
                   AND NOT EXISTS (SELECT 1 FROM image WHERE entry_id = ?1 AND is_reference = 1)""",
                (entry_id,),
            )
            self._touch(entry_id)
        self._remove_files(files)

    # --- Illustrations ---

    def save_illustration(
        self, image: "GeneratedImage", scene: "Scene", prompt: str, settings: "GeminiSettings"
    ) -> Path:
        """Enregistre l'image et tout ce qui a servi à la produire."""
        now = datetime.now()
        filename = f"{now:%Y-%m-%d_%H%M%S}_{uuid.uuid4().hex[:8]}{image.suffix}"
        target = self.illustrations_folder / filename
        subjects = [("character", s) for s in scene.characters]
        if scene.location:
            subjects.append(("location", scene.location))
        subjects += [("other", s) for s in scene.others]
        try:
            target.write_bytes(image.data)
            with self._db:
                illustration_id = self._db.execute(
                    """INSERT INTO illustration (filename, created_at, description, prompt, model,
                       aspect_ratio, image_size, parent_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?, (SELECT id FROM illustration WHERE id = ?))""",
                    (filename, now.isoformat(), scene.description, prompt, settings.model,
                     settings.aspect_ratio, settings.image_size,
                     scene.variant.illustration_id if scene.variant else None),
                ).lastrowid
                # La sous-requête donne NULL si la fiche a été supprimée entre-temps.
                self._db.executemany(
                    """INSERT INTO illustration_entry (illustration_id, entry_id, role, title, image)
                       VALUES (?, (SELECT id FROM entry WHERE id = ?), ?, ?, ?)""",
                    [
                        (illustration_id, s.entry_id, role, s.title, s.image and s.image.name)
                        for role, s in subjects
                    ],
                )
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return target

    def illustrations(self) -> list[Illustration]:
        """Toutes les illustrations, de la plus récente à la plus ancienne."""
        characters: dict[int, list[IllustrationSubject]] = {}
        locations: dict[int, IllustrationSubject] = {}
        others: dict[int, list[IllustrationSubject]] = {}
        for row in self._db.execute("SELECT * FROM illustration_entry ORDER BY rowid"):
            subject = IllustrationSubject(row["entry_id"], row["title"], row["image"])
            if row["role"] == "location":
                locations[row["illustration_id"]] = subject
            else:
                group = others if row["role"] == "other" else characters
                group.setdefault(row["illustration_id"], []).append(subject)
        rows = self._db.execute("SELECT * FROM illustration ORDER BY created_at DESC, id DESC")
        return [
            Illustration(
                id=r["id"],
                path=self.illustrations_folder / r["filename"],
                created_at=datetime.fromisoformat(r["created_at"]),
                description=r["description"],
                model=r["model"],
                aspect_ratio=r["aspect_ratio"],
                image_size=r["image_size"],
                favorite=bool(r["favorite"]),
                characters=characters.get(r["id"], []),
                location=locations.get(r["id"]),
                parent_id=r["parent_id"],
                others=others.get(r["id"], []),
            )
            for r in rows
        ]

    def set_illustration_favorite(self, illustration_id: int, favorite: bool) -> None:
        with self._db:
            self._db.execute(
                "UPDATE illustration SET favorite = ? WHERE id = ?", (favorite, illustration_id)
            )

    def delete_illustration(self, illustration_id: int) -> None:
        """Retire l'illustration de la base ; l'interface met son fichier à la Corbeille."""
        with self._db:
            self._db.execute("DELETE FROM illustration WHERE id = ?", (illustration_id,))

    def _touch(self, entry_id: int) -> None:
        self._db.execute("UPDATE entry SET updated_at = ? WHERE id = ?", (_now(), entry_id))

    def _image_entry(self, image_id: int) -> int:
        row = self._db.execute("SELECT entry_id FROM image WHERE id = ?", (image_id,)).fetchone()
        if row is None:
            raise CampaignError("Cette image n'existe plus.")
        return row["entry_id"]

    def _files(self, condition: str, params: Iterable[int]) -> list[Path]:
        rows = self._db.execute(
            f"SELECT filename FROM image JOIN entry ON entry.id = image.entry_id WHERE {condition}",
            tuple(params),
        )
        return [self._images / row["filename"] for row in rows]

    @staticmethod
    def _remove_files(files: Iterable[Path]) -> None:
        # Appelé après la transaction : un fichier verrouillé ne laisse qu'un
        # orphelin sur le disque, jamais une fiche pointant vers une image absente.
        for file in files:
            try:
                file.unlink(missing_ok=True)
            except OSError:
                pass
