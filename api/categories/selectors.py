from collections import defaultdict
from dataclasses import dataclass

from .models import Category


@dataclass(frozen=True)
class CategoryNode:
    category: Category
    path: tuple[Category, ...]
    effective_active: bool
    blocked_by: Category | None

    @property
    def depth(self):
        return len(self.path) - 1


def _read_categories():
    return list(Category.objects.all())


def _path_for(category, by_id):
    chain = []
    seen = set()
    current = category
    while current is not None:
        if current.pk in seen:
            break
        seen.add(current.pk)
        chain.append(current)
        if current.parent_id is None:
            break
        current = by_id.get(current.parent_id)
        if current is None:
            break
    chain.reverse()
    return tuple(chain)


def _node_for(category, by_id):
    path = _path_for(category, by_id)
    ancestors = path[:-1] if path and path[-1].pk == category.pk else ()
    blocked_by = next(
        (ancestor for ancestor in ancestors if not ancestor.is_active),
        None,
    )
    effective_active = bool(category.is_active and blocked_by is None)
    return CategoryNode(
        category=category,
        path=path,
        effective_active=effective_active,
        blocked_by=blocked_by,
    )


def _tree_key(node):
    # The terminal (0,) sorts a parent before its children while keeping
    # sibling comparison to (sort_order, name, id).
    return tuple(
        (item.sort_order, item.name.casefold(), item.pk) for item in node.path
    ) + ((0,),)


def load_category_nodes():
    """Return every category once, in deterministic depth-first order.

    One query is used for the whole tree. Paths and effective availability
    are derived in memory, so callers never issue one query per ancestor.
    """
    categories = _read_categories()
    by_id = {category.pk: category for category in categories}
    nodes = [_node_for(category, by_id) for category in categories]
    return sorted(nodes, key=_tree_key)


def public_category_nodes():
    return [node for node in load_category_nodes() if node.effective_active]


def category_node(category_id):
    return next(
        (
            node
            for node in load_category_nodes()
            if node.category.pk == category_id
        ),
        None,
    )


def descendant_ids(category_id, nodes=None):
    """Return every descendant id, excluding the category itself."""
    nodes = nodes if nodes is not None else load_category_nodes()
    children = defaultdict(list)
    for node in nodes:
        parent_id = node.category.parent_id
        if parent_id is not None:
            children[parent_id].append(node.category.pk)

    found = set()
    stack = list(children.get(category_id, ()))
    while stack:
        current = stack.pop()
        if current in found:
            continue
        found.add(current)
        stack.extend(children.get(current, ()))
    return found


def path_label(node):
    return " / ".join(item.name for item in node.path)
