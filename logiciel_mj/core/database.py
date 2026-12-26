"""Ouverture de `campaign.db` et migrations de schéma."""

import sqlite3
import unicodedata
from pathlib import Path

# Une entrée par version de schéma. Ne jamais modifier une migration publiée :
# en ajouter une à la fin. `PRAGMA user_version` retient la dernière appliquée.
MIGRATIONS = [
    """
    CREATE TABLE category (
        id        INTEGER PRIMARY KEY,
        parent_id INTEGER REFERENCES category(id) ON DELETE CASCADE,
        name      TEXT NOT NULL,
        position  INTEGER NOT NULL,
        -- 'character' ou 'location' : permet à l'onglet 2 de retrouver les
        -- personnages et les lieux même si le MJ renomme la catégorie.
        role      TEXT
    );
    CREATE TABLE entry (
        id          INTEGER PRIMARY KEY,
        category_id INTEGER NOT NULL REFERENCES category(id) ON DELETE CASCADE,
        title       TEXT NOT NULL,
        body        TEXT NOT NULL DEFAULT '',
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    );
    CREATE INDEX entry_category ON entry(category_id);
    CREATE TABLE entry_tag (
        entry_id INTEGER NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        tag      TEXT NOT NULL,
        PRIMARY KEY (entry_id, tag)
    );
    CREATE TABLE image (
        id           INTEGER PRIMARY KEY,
        entry_id     INTEGER NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        filename     TEXT NOT NULL UNIQUE,
        is_reference INTEGER NOT NULL DEFAULT 0
    );
    CREATE INDEX image_entry ON image(entry_id);
    CREATE UNIQUE INDEX one_reference_per_entry ON image(entry_id) WHERE is_reference = 1;
    """,
    """
    ALTER TABLE entry ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0;
    CREATE TABLE illustration (
        id           INTEGER PRIMARY KEY,
        filename     TEXT NOT NULL UNIQUE,
        created_at   TEXT NOT NULL,
        description  TEXT NOT NULL,
        prompt       TEXT NOT NULL,
        model        TEXT NOT NULL,
        aspect_ratio TEXT NOT NULL,
        image_size   TEXT NOT NULL
    );
    -- Le titre est recopié : l'historique reste lisible si la fiche est supprimée.
    CREATE TABLE illustration_entry (
        illustration_id INTEGER NOT NULL REFERENCES illustration(id) ON DELETE CASCADE,
        entry_id        INTEGER REFERENCES entry(id) ON DELETE SET NULL,
        role            TEXT NOT NULL,
        title           TEXT NOT NULL
    );
    CREATE INDEX illustration_entry_illustration ON illustration_entry(illustration_id);
    CREATE INDEX illustration_entry_entry ON illustration_entry(entry_id);
    """,
    """
    -- Seul texte d'une fiche envoyé à Gemini ; `body` reste privé.
    ALTER TABLE entry ADD COLUMN appearance TEXT NOT NULL DEFAULT '';
    """,
    """
    ALTER TABLE illustration ADD COLUMN favorite INTEGER NOT NULL DEFAULT 0;
    -- Fichier de référence utilisé, pour régénérer avec la même image de lieu.
    ALTER TABLE illustration_entry ADD COLUMN image TEXT;
    """,
    """
    -- Lien réciproque, enregistré une seule fois : le plus petit identifiant d'abord.
    CREATE TABLE entry_link (
        low_id  INTEGER NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        high_id INTEGER NOT NULL REFERENCES entry(id) ON DELETE CASCADE,
        PRIMARY KEY (low_id, high_id),
        CHECK (low_id < high_id)
    );
    CREATE INDEX entry_link_high ON entry_link(high_id);
    ALTER TABLE illustration ADD COLUMN parent_id INTEGER
        REFERENCES illustration(id) ON DELETE SET NULL;
    CREATE INDEX illustration_parent ON illustration(parent_id);
    """,
]


def normalize(text: str) -> str:
    """Forme de comparaison sans casse ni accents (« Épée » -> « epee »)."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    try:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.create_function("norm", 1, normalize, deterministic=True)
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise ValueError("Cette campagne a été créée avec une version plus récente du logiciel.")
        for number, script in enumerate(MIGRATIONS[version:], start=version + 1):
            db.executescript(f"BEGIN; {script} PRAGMA user_version = {number}; COMMIT;")
    except BaseException:
        db.close()
        raise
    return db
