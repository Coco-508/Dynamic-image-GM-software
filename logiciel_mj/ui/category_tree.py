"""Menu latéral : arborescence des catégories et actions associées."""

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtWidgets import (
    QInputDialog,
    QMenu,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..core.campaign import Campaign

ID_ROLE = Qt.ItemDataRole.UserRole


def choose_category(
    parent: QWidget, campaign: Campaign, prompt: str, excluded: set[int], allow_root: bool = False
) -> tuple[bool, int | None]:
    """Demande une catégorie. Renvoie (confirmé, id), id None désignant la racine."""
    categories = {c.id: c for c in campaign.categories()}

    def path(category_id: int | None) -> str:
        names = []
        while category_id is not None:
            names.append(categories[category_id].name)
            category_id = categories[category_id].parent_id
        return " › ".join(reversed(names))

    ids: list[int | None] = [None] if allow_root else []
    ids += [i for i in categories if i not in excluded]
    if not ids:
        QMessageBox.information(parent, prompt, "Aucune autre catégorie n'est disponible.")
        return False, None
    labels = ["(Racine)" if i is None else path(i) for i in ids]
    # Des catégories peuvent être homonymes : on numérote les doublons.
    labels = [f"{l} ({n})" if labels.count(l) > 1 else l for n, l in enumerate(labels, 1)]
    label, confirmed = QInputDialog.getItem(parent, prompt, "Catégorie :", labels, 0, False)
    return (True, ids[labels.index(label)]) if confirmed else (False, None)


class CategoryTree(QWidget):
    selected = Signal()
    contentChanged = Signal()  # des fiches ont pu être déplacées ou supprimées

    def __init__(self, campaign: Campaign):
        super().__init__()
        self._campaign = campaign
        self.tree = QTreeWidget(headerHidden=True)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_menu)
        self.tree.currentItemChanged.connect(lambda *_: self.selected.emit())
        add = QPushButton("+ Ajouter une catégorie")
        add.clicked.connect(lambda: self._add(None))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.tree)
        layout.addWidget(add)
        self.reload()

    def current_id(self) -> int | None:
        item = self.tree.currentItem()
        return item.data(0, ID_ROLE) if item else None

    def reload(self, select: int | None = None) -> None:
        select = select or self.current_id()
        # Une catégorie sans enfant est toujours « repliée » : ne pas en tenir compte.
        collapsed = {
            i for i, item in self._items().items() if item.childCount() and not item.isExpanded()
        }
        self.tree.blockSignals(True)
        self.tree.clear()
        categories = self._campaign.categories()
        items = {c.id: QTreeWidgetItem([c.name]) for c in categories}
        for category in categories:
            item = items[category.id]
            item.setData(0, ID_ROLE, category.id)
            if category.parent_id is None:
                self.tree.addTopLevelItem(item)
            else:
                items[category.parent_id].addChild(item)
        for category_id, item in items.items():
            item.setExpanded(category_id not in collapsed)
        self.tree.setCurrentItem(items.get(select) or self.tree.topLevelItem(0))
        self.tree.blockSignals(False)
        self.selected.emit()

    def _items(self) -> dict[int, QTreeWidgetItem]:
        found, pending = {}, [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]
        while pending:
            item = pending.pop()
            found[item.data(0, ID_ROLE)] = item
            pending += [item.child(i) for i in range(item.childCount())]
        return found

    def _show_menu(self, position: QPoint) -> None:
        item = self.tree.itemAt(position)
        if item is None:
            return
        category_id, name = item.data(0, ID_ROLE), item.text(0)
        menu = QMenu(self)
        menu.addAction("Ajouter une sous-catégorie…", lambda: self._add(category_id))
        menu.addAction("Renommer…", lambda: self._rename(category_id, name))
        menu.addAction("Déplacer vers…", lambda: self._move(category_id))
        menu.addAction("Monter", lambda: self._shift(category_id, -1))
        menu.addAction("Descendre", lambda: self._shift(category_id, 1))
        menu.addSeparator()
        menu.addAction("Supprimer…", lambda: self._delete(category_id, name))
        menu.exec(self.tree.viewport().mapToGlobal(position))

    def _add(self, parent_id: int | None) -> None:
        name, confirmed = QInputDialog.getText(self, "Nouvelle catégorie", "Nom :")
        if confirmed:
            new_id = self._campaign.add_category(name, parent_id)
            self.reload(select=new_id)

    def _rename(self, category_id: int, name: str) -> None:
        name, confirmed = QInputDialog.getText(self, "Renommer la catégorie", "Nom :", text=name)
        if confirmed:
            self._campaign.rename_category(category_id, name)
            self.reload()

    def _move(self, category_id: int) -> None:
        excluded = self._campaign.subtree(category_id)
        confirmed, target = choose_category(
            self, self._campaign, "Déplacer la catégorie", excluded, allow_root=True
        )
        if confirmed:
            self._campaign.move_category(category_id, target)
            self.reload()

    def _shift(self, category_id: int, offset: int) -> None:
        self._campaign.shift_category(category_id, offset)
        self.reload()

    def _delete(self, category_id: int, name: str) -> None:
        target = None
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Supprimer la catégorie")
        cancel = box.addButton("Annuler", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        move = None
        if self._campaign.is_category_empty(category_id):
            box.setText(f"Supprimer « {name} » ?")
            delete = box.addButton("Supprimer", QMessageBox.ButtonRole.DestructiveRole)
        else:
            box.setText(f"« {name} » contient des fiches ou des sous-catégories.")
            box.setInformativeText("La suppression du contenu et de ses images est définitive.")
            move = box.addButton("Déplacer le contenu…", QMessageBox.ButtonRole.AcceptRole)
            delete = box.addButton("Tout supprimer", QMessageBox.ButtonRole.DestructiveRole)
        box.exec()
        if move is not None and box.clickedButton() is move:
            excluded = self._campaign.subtree(category_id)
            confirmed, target = choose_category(
                self, self._campaign, "Déplacer le contenu", excluded
            )
            if not confirmed:
                return
        elif box.clickedButton() is not delete:
            return
        self._campaign.delete_category(category_id, move_content_to=target)
        self.reload()
        self.contentChanged.emit()
