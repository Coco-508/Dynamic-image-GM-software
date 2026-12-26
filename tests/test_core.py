import sqlite3

import pytest
from PIL import Image as PilImage

from logiciel_mj.core.campaign import CampaignError
from logiciel_mj.core.database import connect


def category_id(campaign, name):
    return next(c.id for c in campaign.categories() if c.name == name)


def stored_files(campaign):
    return list((campaign.folder / "Images").iterdir())


def test_campaign_survives_reopening(library):
    campaign = library.create_campaign("Eldoria")
    entry_id = campaign.add_entry(category_id(campaign, "Personnages"), "Aldric")
    campaign.update_entry(entry_id, "Aldric", "Marchand", ["PNJ", "pnj", " "])
    campaign.close()

    assert library.campaign_names() == ["Eldoria"]
    campaign = library.open_campaign("Eldoria")
    entry = campaign.entry(entry_id)
    campaign.close()
    assert (entry.title, entry.body, len(entry.tags)) == ("Aldric", "Marchand", 1)


@pytest.mark.parametrize("name", ["", "a/b", "..", "NUL", "fin."])
def test_invalid_campaign_names(library, name):
    with pytest.raises(CampaignError):
        library.create_campaign(name)


def test_duplicate_campaign(library, campaign):
    with pytest.raises(CampaignError):
        library.create_campaign(campaign.name)


def test_newer_schema_is_refused(tmp_path):
    db = sqlite3.connect(tmp_path / "campaign.db")
    db.execute("PRAGMA user_version = 999")
    db.close()
    with pytest.raises(ValueError):
        connect(tmp_path / "campaign.db")


def test_corrupt_settings_are_ignored(library):
    library.save_settings({"last_campaign": "Été"})
    assert library.load_settings() == {"last_campaign": "Été"}
    (library.root / "Settings" / "settings.json").write_text("{", encoding="utf-8")
    assert library.load_settings() == {}


def test_reorder_categories(campaign):
    lieux = category_id(campaign, "Lieux")
    campaign.shift_category(lieux, -1)
    campaign.shift_category(lieux, -1)
    assert [c.name for c in campaign.categories()][:2] == ["Lieux", "Personnages"]


def test_category_cannot_move_into_itself(campaign):
    parent = category_id(campaign, "Personnages")
    child = campaign.add_category("PNJ", parent)
    with pytest.raises(CampaignError):
        campaign.move_category(parent, child)
    campaign.move_category(child, None)
    assert campaign.subtree(parent) == {parent}


def test_delete_category_moving_content(campaign, picture):
    source, target = category_id(campaign, "Objets"), category_id(campaign, "Lieux")
    child = campaign.add_category("Armes", source)
    entry_id = campaign.add_entry(source, "Épée")
    campaign.import_image(entry_id, picture)

    campaign.delete_category(source, move_content_to=target)

    assert campaign.entry(entry_id).category_id == target
    assert child in campaign.subtree(target)
    assert len(stored_files(campaign)) == 1


def test_delete_category_with_content(campaign, picture):
    source = category_id(campaign, "Objets")
    child = campaign.add_category("Armes", source)
    entry_id = campaign.add_entry(child, "Épée")
    campaign.import_image(entry_id, picture)
    assert not campaign.is_category_empty(source)

    campaign.delete_category(source)

    assert campaign.entries() == []
    assert stored_files(campaign) == []


def test_search_ignores_case_and_accents(campaign):
    objets, lieux = category_id(campaign, "Objets"), category_id(campaign, "Lieux")
    sword = campaign.add_entry(objets, "Épée ancienne")
    tower = campaign.add_entry(lieux, "Tour")
    campaign.update_entry(tower, "Tour", "On y trouve une épée", ["Donjon"])

    def ids(*args):
        return {e.id for e in campaign.entries(*args)}

    assert ids(None, "EPEE") == {sword, tower}
    assert ids(objets, "epee") == {sword}
    assert ids(None, "donjon epee") == {tower}
    assert ids(None, "%") == set()


def test_sort_and_subcategories(campaign):
    parent = category_id(campaign, "Personnages")
    child = campaign.add_category("PNJ", parent)
    for owner, title in [(child, "Zoé"), (parent, "Émile"), (child, "Fanny")]:
        campaign.add_entry(owner, title)
    assert [e.title for e in campaign.entries(parent)] == ["Émile", "Fanny", "Zoé"]
    newest = campaign.entries(parent, newest_first=True)
    assert [e.title for e in newest] == ["Fanny", "Émile", "Zoé"]


def test_exactly_one_reference_image(campaign, picture):
    entry_id = campaign.add_entry(category_id(campaign, "Personnages"), "Aldric")
    first, second = (campaign.import_image(entry_id, picture) for _ in range(2))

    def references():
        return [i.id for i in campaign.entry(entry_id).images if i.is_reference]

    assert references() == [first]
    campaign.set_reference(second)
    assert references() == [second]
    campaign.delete_image(second)
    assert references() == [first]
    assert len(stored_files(campaign)) == 1
    campaign.delete_entry(entry_id)
    assert stored_files(campaign) == []


def test_import_keeps_original_bytes(campaign, picture):
    entry_id = campaign.add_entry(category_id(campaign, "Lieux"), "Tour")
    campaign.import_image(entry_id, picture)
    assert campaign.entries()[0].reference.read_bytes() == picture.read_bytes()


def test_unusable_images_are_refused(campaign, tmp_path):
    entry_id = campaign.add_entry(category_id(campaign, "Lieux"), "Tour")
    fake = tmp_path / "fake.png"
    fake.write_text("pas une image")
    bitmap = tmp_path / "image.bmp"
    PilImage.new("RGB", (4, 4)).save(bitmap)
    for source in (fake, bitmap, tmp_path / "absent.png"):
        with pytest.raises(CampaignError):
            campaign.import_image(entry_id, source)
    assert stored_files(campaign) == []
