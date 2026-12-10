from __future__ import annotations

from typing import TYPE_CHECKING

from piclab.digikam.metadata.text import TextService

if TYPE_CHECKING:
    from .conftest import RepositoryDatabase


def make_service(database: RepositoryDatabase) -> TextService:
    return TextService(database)


def test_get_text_metadata(repository_db: RepositoryDatabase) -> None:
    text = make_service(repository_db).get(1)

    assert text.title == "title"
    assert text.description == "desc"
    assert text.comment == "desc"
    assert text.headline == "headline"


def test_prefers_x_default_language(repository_db: RepositoryDatabase) -> None:
    text = make_service(repository_db).get(2)

    assert text.description == "hello"
    assert text.title is None
    assert text.headline is None


def test_explicit_language_overrides_default(repository_db: RepositoryDatabase) -> None:
    text = make_service(repository_db).get(2, language="fr")

    assert text.description == "bonjour"


def test_missing_language_falls_back_to_default(repository_db: RepositoryDatabase) -> None:
    text = make_service(repository_db).get(2, language="en")

    assert text.description == "hello"


def test_missing_text_metadata(repository_db: RepositoryDatabase) -> None:
    text = make_service(repository_db).get(999)

    assert text.title is None
    assert text.description is None
    assert text.headline is None


def test_get_text_metadata_bulk(repository_db: RepositoryDatabase) -> None:
    result = make_service(repository_db).get_bulk([1, 2, 999, 1])

    assert list(result) == [1, 2, 999]
    assert result[1].description == "desc"
    assert result[2].description == "hello"
    assert result[999].description is None


def test_convenience_accessors(repository_db: RepositoryDatabase) -> None:
    service = make_service(repository_db)

    assert service.get_title(1) == "title"
    assert service.get_description(1) == "desc"
    assert service.get_comment(1) == "desc"
    assert service.get_headline(1) == "headline"
    assert service.get_title(999) is None
