from __future__ import annotations

from typing import TYPE_CHECKING

from piclab.digikam.metadata.tags import TagService
from piclab.digikam.models import BaseTag, TagNode

if TYPE_CHECKING:
    from .conftest import RepositoryDatabase


def make_service(database: RepositoryDatabase) -> TagService:
    return TagService(database)


def find_node(nodes: list[TagNode], tag_id: int) -> TagNode | None:
    for node in nodes:
        if node.tag.id == tag_id:
            return node
        found = find_node(list(node.children), tag_id)
        if found is not None:
            return found
    return None


def test_flat_tags_use_full_paths(repository_db: RepositoryDatabase) -> None:
    tags = make_service(repository_db).get(1)

    assert [tag.id for tag in tags] == [5]
    assert tags[0].path == ("People", "Tushar Bhatt")
    assert tags[0].display_path == "People/Tushar Bhatt"


def test_flat_tags_exclude_ancestors(repository_db: RepositoryDatabase) -> None:
    tags = make_service(repository_db).get(4)

    assert [tag.id for tag in tags] == [30]
    assert tags[0].display_path == "Album/Trip"


def test_flat_tags_exclude_internal_by_default(repository_db: RepositoryDatabase) -> None:
    service = make_service(repository_db)

    assert [tag.id for tag in service.get(1)] == [5]
    assert [tag.id for tag in service.get(1, include_internal=True)] == [10, 11, 5]


def test_flat_tags_for_missing_item(repository_db: RepositoryDatabase) -> None:
    assert make_service(repository_db).get(999) == []


def test_flat_tags_bulk(repository_db: RepositoryDatabase) -> None:
    result = make_service(repository_db).get_bulk([1, 3, 999, 1])

    assert list(result) == [1, 3, 999]
    assert [tag.id for tag in result[1]] == [5]
    assert [tag.id for tag in result[3]] == [6]
    assert result[999] == []


def test_nested_tags_include_shared_ancestors(repository_db: RepositoryDatabase) -> None:
    tree = make_service(repository_db).get_nested(1)

    assert [node.tag.id for node in tree] == [4]
    assert [child.tag.id for child in tree[0].children] == [5]


def test_nested_tags_for_deep_tag(repository_db: RepositoryDatabase) -> None:
    tree = make_service(repository_db).get_nested(4)

    assert [node.tag.id for node in tree] == [29]
    assert [child.tag.id for child in tree[0].children] == [30]


def test_nested_tags_can_include_internal(repository_db: RepositoryDatabase) -> None:
    tree = make_service(repository_db).get_nested(1, include_internal=True)

    assert [node.tag.id for node in tree] == [1, 4]
    internal = find_node(tree, 1)
    assert internal is not None
    assert [child.tag.id for child in internal.children] == [10]
    assert [child.tag.id for child in internal.children[0].children] == [11]


def test_nested_tags_bulk(repository_db: RepositoryDatabase) -> None:
    result = make_service(repository_db).get_nested_bulk([4, 5])

    assert list(result) == [4, 5]
    assert [node.tag.id for node in result[4]] == [29]
    assert [node.tag.id for node in result[5]] == [4]


def test_base_tags_strip_parent_paths(repository_db: RepositoryDatabase) -> None:
    tags = make_service(repository_db).get_base(4)

    assert tags == [BaseTag(id=30, name="Trip")]


def test_base_tags_exclude_internal_by_default(repository_db: RepositoryDatabase) -> None:
    service = make_service(repository_db)

    assert service.get_base(1) == [BaseTag(id=5, name="Tushar Bhatt")]
    assert service.get_base(1, include_internal=True) == [
        BaseTag(id=10, name="Color Label None"),
        BaseTag(id=11, name="Internal Child"),
        BaseTag(id=5, name="Tushar Bhatt"),
    ]


def test_base_tags_bulk(repository_db: RepositoryDatabase) -> None:
    result = make_service(repository_db).get_base_bulk([1, 4])

    assert result[1] == [BaseTag(id=5, name="Tushar Bhatt")]
    assert result[4] == [BaseTag(id=30, name="Trip")]
