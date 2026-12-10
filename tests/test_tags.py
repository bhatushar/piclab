from __future__ import annotations

from typing import TYPE_CHECKING

from piclab.digikam.repositories.tags import TagsRepository
from piclab.digikam.repositories.tags_index import TagIndex

if TYPE_CHECKING:
    from .conftest import RepositoryDatabase


def test_index_builds_paths_and_internal_flags(repository_db: RepositoryDatabase) -> None:
    index = TagsRepository(repository_db).index()

    assert isinstance(index, TagIndex)
    assert index.path(5) == ("People", "Tushar Bhatt")
    tag = index.get(11)
    assert tag is not None
    assert tag.is_internal is True


def test_list_tags_filters_internal_by_default(repository_db: RepositoryDatabase) -> None:
    repository = TagsRepository(repository_db)

    assert [tag.id for tag in repository.list_tags()] == [29, 30, 4, 6, 5]
    assert [tag.id for tag in repository.list_tags(include_internal=True)] == [
        1,
        10,
        11,
        29,
        30,
        4,
        6,
        5,
    ]


def test_tree_filters_internal_by_default(repository_db: RepositoryDatabase) -> None:
    repository = TagsRepository(repository_db)

    assert [node.tag.id for node in repository.tree()] == [29, 4]
    assert [node.tag.id for node in repository.tree(include_internal=True)] == [
        1,
        29,
        4,
    ]


def test_get_tag_and_tag_path(repository_db: RepositoryDatabase) -> None:
    repository = TagsRepository(repository_db)

    tag = repository.get_tag(5)

    assert tag is not None
    assert tag.display_path == "People/Tushar Bhatt"
    assert repository.tag_path(5) == ("People", "Tushar Bhatt")
    assert repository.get_tag(999) is None
    assert repository.tag_path(999) is None


def test_find_tags(repository_db: RepositoryDatabase) -> None:
    repository = TagsRepository(repository_db)

    assert [tag.id for tag in repository.find_tags("tushar")] == [5]
    assert [tag.id for tag in repository.find_tags("Tushar Bhatt", exact=True)] == [5]
    assert repository.find_tags("Tushar", exact=True) == []
    assert repository.find_tags("color") == []
    assert [tag.id for tag in repository.find_tags("color", include_internal=True)] == [10]


def test_assigned_tag_ids(repository_db: RepositoryDatabase) -> None:
    repository = TagsRepository(repository_db)

    assert repository.assigned_tag_ids(1) == {5, 10, 11}
    assert repository.assigned_tag_ids(3) == {6}
    assert repository.assigned_tag_ids(999) == set()


def test_assigned_tag_ids_bulk(repository_db: RepositoryDatabase) -> None:
    repository = TagsRepository(repository_db)

    result = repository.assigned_tag_ids_bulk([1, 2, 999, 1])

    assert set(result) == {1, 2, 999}
    assert result[1] == {5, 10, 11}
    assert result[2] == {5}
    assert result[999] == set()
    assert repository.assigned_tag_ids_bulk([]) == {}


def test_item_ids_for_tag_includes_descendants(repository_db: RepositoryDatabase) -> None:
    repository = TagsRepository(repository_db)

    assert repository.item_ids_for_tag(4) == [1, 2, 5]
    assert repository.item_ids_for_tag(4, include_descendants=False) == [5]


def test_item_ids_for_tag_can_include_trashed_items(repository_db: RepositoryDatabase) -> None:
    repository = TagsRepository(repository_db)

    assert repository.item_ids_for_tag(4, status=None) == [1, 2, 3, 5]


def test_item_ids_for_tag_filters_internal_tags(repository_db: RepositoryDatabase) -> None:
    repository = TagsRepository(repository_db)

    assert repository.item_ids_for_tag(11) == []

    assert repository.item_ids_for_tag(11, include_internal=True) == [1]
    assert repository.item_ids_for_tag(10, include_internal=True) == [1]


def test_item_ids_for_tag_unknown_tag(repository_db: RepositoryDatabase) -> None:
    assert TagsRepository(repository_db).item_ids_for_tag(999) == []
