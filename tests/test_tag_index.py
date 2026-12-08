from __future__ import annotations

import logging

import pytest

from piclab.digikam.errors import TagCycleError
from piclab.digikam.models import Tag, TagNode
from piclab.digikam.repositories.tags_index import TagIndex
from piclab.digikam.schema import INTERNAL_TAG_ROOT_NAME


def build_tags() -> list[Tag]:
    return [
        Tag(id=1, parent_id=0, name=INTERNAL_TAG_ROOT_NAME),
        Tag(id=10, parent_id=1, name="Color Label None"),
        Tag(id=11, parent_id=10, name="Internal Child"),
        Tag(id=4, parent_id=0, name="People"),
        Tag(id=5, parent_id=4, name="Tushar Bhatt"),
        Tag(id=6, parent_id=4, name="Shruti Sachan"),
        Tag(id=29, parent_id=0, name="Album"),
        Tag(id=30, parent_id=29, name="Trip"),
    ]


def build_index() -> TagIndex:
    return TagIndex(build_tags(), internal_ids={1, 10})


def find_node(nodes: tuple[TagNode, ...], tag_id: int) -> TagNode | None:
    for node in nodes:
        if node.tag.id == tag_id:
            return node
        found = find_node(node.children, tag_id)
        if found is not None:
            return found
    return None


def test_paths_include_all_ancestors() -> None:
    index = build_index()

    assert index.path(5) == ("People", "Tushar Bhatt")
    assert index.path(11) == (
        INTERNAL_TAG_ROOT_NAME,
        "Color Label None",
        "Internal Child",
    )
    assert index.path(999) is None


def test_internal_status_includes_descendants() -> None:
    index = build_index()

    root = index.get(1)
    color = index.get(10)
    child = index.get(11)
    user = index.get(5)

    assert root is not None and root.is_internal is True
    assert color is not None and color.is_internal is True
    assert child is not None and child.is_internal is True
    assert user is not None and user.is_internal is False


def test_internal_root_is_a_fallback_marker() -> None:
    index = TagIndex(build_tags())

    child = index.get(11)
    album = index.get(30)

    assert child is not None and child.is_internal is True
    assert album is not None and album.is_internal is False


def test_missing_internal_marker_logs_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        index = TagIndex(
            [
                Tag(id=4, parent_id=0, name="People"),
                Tag(id=5, parent_id=4, name="Tushar Bhatt"),
            ]
        )

    assert "No internal tag" in caplog.text
    assert index.all(include_internal=False) == index.all()


def test_cycle_raises_tag_cycle_error() -> None:
    with pytest.raises(TagCycleError):
        TagIndex(
            [
                Tag(id=1, parent_id=2, name="First"),
                Tag(id=2, parent_id=1, name="Second"),
            ]
        )


def test_missing_parent_ends_the_path() -> None:
    index = TagIndex([Tag(id=7, parent_id=99, name="Orphan")])

    assert index.path(7) == ("Orphan",)


def test_all_orders_by_path_and_filters_internal() -> None:
    index = build_index()

    assert [tag.id for tag in index.all(include_internal=False)] == [29, 30, 4, 6, 5]
    assert [tag.id for tag in index.all()] == [1, 10, 11, 29, 30, 4, 6, 5]


def test_ancestors() -> None:
    index = build_index()

    assert [tag.id for tag in index.ancestors(5)] == [4]
    assert [tag.id for tag in index.ancestors(11)] == [1, 10]
    assert [tag.id for tag in index.ancestors(11, include_internal=False)] == []


def test_descendants() -> None:
    index = build_index()

    assert [tag.id for tag in index.descendants(10)] == [11]
    assert index.descendants(10, include_internal=False) == []
    assert [tag.id for tag in index.descendants(4)] == [6, 5]


def test_tree_excludes_internal_tags_by_default() -> None:
    tree = build_index().tree()

    assert [node.tag.id for node in tree] == [29, 4]
    people = find_node(tree, 4)
    assert people is not None
    assert [child.tag.id for child in people.children] == [6, 5]


def test_tree_can_include_internal_tags() -> None:
    tree = build_index().tree(include_internal=True)

    assert [node.tag.id for node in tree] == [1, 29, 4]
    internal = find_node(tree, 1)
    assert internal is not None
    assert [child.tag.id for child in internal.children] == [10]


def test_subtree_contains_only_assigned_tags_and_ancestors() -> None:
    index = build_index()

    tree = index.subtree([5])

    assert [node.tag.id for node in tree] == [4]
    assert [child.tag.id for child in tree[0].children] == [5]


def test_subtree_groups_shared_ancestors() -> None:
    tree = build_index().subtree([5, 6])

    assert [node.tag.id for node in tree] == [4]
    assert [child.tag.id for child in tree[0].children] == [6, 5]


def test_subtree_filters_internal_tags() -> None:
    index = build_index()

    assert index.subtree([11]) == ()

    tree = index.subtree([11], include_internal=True)

    assert [node.tag.id for node in tree] == [1]
    assert [child.tag.id for child in tree[0].children] == [10]
    assert [child.tag.id for child in tree[0].children[0].children] == [11]


def test_subtree_ignores_unknown_ids() -> None:
    assert build_index().subtree([999]) == ()
