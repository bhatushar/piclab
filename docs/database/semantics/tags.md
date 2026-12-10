# Tag semantics

Tags are hierarchical in digiKam. The library builds an in-memory tree for each
operation, filters digiKam’s internal tags, and exposes three output shapes.

The implementation lives in
`src/piclab/digikam/repositories/tags_index.py`,
`src/piclab/digikam/repositories/tags.py`, and
`src/piclab/digikam/metadata/tags.py`.

## Tag tree

```mermaid
flowchart LR
    Root[Tag roots] --> People[People]
    Root --> Album[Album]
    Root --> Internal[_Digikam_Internal_Tags_]
    People --> Tushar[Tushar Bhatt]
    People --> Shruti[Shruti Sachan]
    Album --> Trip[Trip]
    Internal --> Label[Color Label None]
    Label --> Child[Internal Child]
```

`TagIndex` stores:

- Every tag by id.
- A child list per parent, sorted case-insensitively by name, then id.
- A computed full path for every tag.
- An `is_internal` flag for every tag.

Paths are computed by walking parent links up to the root. A cycle raises
`TagCycleError` instead of looping forever.

## Internal tags

digiKam marks internal tags in two ways:

1. A row in `TagProperties` with `property = 'internalTag'`.
2. A root tag named `_Digikam_Internal_Tags_`.

`TagsRepository.index()` reads the property rows and passes their tag ids to
`TagIndex`. `TagIndex` also locates the internal root by name. Every descendant
of an internal seed is marked internal, because internal subtrees can be nested
arbitrarily deep.

If neither source exists, the library logs a warning and treats no tags as
internal. Listing, search, tag-shape, and item-by-tag APIs hide internal tags
by default; pass `include_internal=True` to include them. Direct id lookups
such as `get_tag()` and `tag_path()` return the requested tag regardless.

## Output shapes

Given an item assigned to `People/Tushar Bhatt`:

```mermaid
flowchart TB
    Assigned[Assigned tag<br/>People / Tushar Bhatt] --> Flat
    Assigned --> Nested
    Assigned --> Base

    Flat["Flat<br/>Tag(path=('People', 'Tushar Bhatt'))"]
    Nested["Nested<br/>TagNode(People) -> TagNode(Tushar Bhatt)"]
    Base["Base<br/>BaseTag(name='Tushar Bhatt')"]
```

### Flat

`get_tags()` and `get_tags_bulk()` return only the tags assigned to the item.
Each `Tag` contains its full ancestral path and `display_path`.

- Parent tags are not returned unless they are also assigned.
- Results are sorted by case-insensitive full path, then id.
- This is the default shape for listing an item’s tags.

### Nested

`get_tags_nested()` and `get_tags_nested_bulk()` return a forest of `TagNode`
objects containing:

- The assigned tags.
- The ancestors needed to connect them to the roots.
- No unrelated siblings.

When internal tags are excluded, a visible tag below an internal ancestor is
attached to its nearest visible ancestor, or promoted to a root if none exists.
This keeps the visible tree connected without exposing internal nodes.

### Base

`get_tags_base()` and `get_tags_base_bulk()` return `BaseTag(id, name)` values.
They contain no parent information and no path. Use this shape for compact
display or simple name matching.

## Repository-level queries

`TagsRepository` also supports:

| Method | Behaviour |
| --- | --- |
| `list_tags()` | All visible tags by default, as flat `Tag` objects. |
| `tree()` | Full visible tag forest. |
| `get_tag(tag_id)` | One tag with path and internal flag. |
| `tag_path(tag_id)` | Full path tuple, or `None`. |
| `find_tags(text)` | Case-insensitive substring search. |
| `assigned_tag_ids(item_id)` | Directly assigned tag ids. |
| `item_ids_for_tag(tag_id)` | Items carrying a tag. |

`item_ids_for_tag()` includes descendant tags by default, filters by item
status, and returns an empty list when the requested tag is internal and
`include_internal=False`.

The index is rebuilt per operation because digiKam may write while the library
reads. There is no cross-call tag cache.

## Related documents

- [Design](../design.md)
- [Date-time semantics](date-time.md)
- [Usage guide](../usage.md)
- [Test plan](../test-plan.md)
