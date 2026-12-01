"""
Fill new book details from a reader supplied paperback ISBN.
"""

import re

from dataclasses import dataclass, field, replace
from difflib import SequenceMatcher
from html import unescape
from typing import Any

from django.utils.html import strip_tags

from .covers import GoogleBooksCovers
from .openlibrary import edition_summary, fetch, is_paperback, isbn13, isbn_details, normalise, work_details, work_first_publication_year, work_id


def clean_provider_description(value: str) -> str:
    """
    Convert provider HTML descriptions into readable plain text paragraphs.

    Args:
        value: Description string returned by a metadata provider.

    Returns:
        Plain text with paragraph breaks retained.
    """
    safe_breaks = re.sub(r"</?(?:p|div|li|br|h[1-6])\b[^>]*>", "\n", value, flags=re.IGNORECASE)
    safe_text = strip_tags(re.sub(r"<(script|style)\b[^>]*>.*?</\1>", "", safe_breaks,
                                  flags=re.IGNORECASE | re.DOTALL))
    return re.sub(r"\n{3,}", "\n\n", unescape(safe_text)).strip()


@dataclass(frozen=True)
class BookMetadata:
    """
    Hold book fields found for one explicitly entered ISBN.

    Args:
        isbn13: Validated ISBN-13.
        title: Edition title.
        author: First matching author name.
        page_count: Page total supplied by a metadata provider, when available.
        published_year: First publication year from the work record, when known.
        publisher: Publisher shown by Open Library.
        cover_url: Large cover URL supplied by a metadata provider.
        synopsis: Work description, when supplied.
        work_id: Parent work identifier, when supplied.
        edition_id: Exact edition identifier.
        sources: Provider attribution for each metadata field.

    Returns:
        Immutable metadata used to prefill the Add book form.
    """

    isbn13: str
    title: str
    author: str
    page_count: int | None
    published_year: int | None
    publisher: str
    cover_url: str
    synopsis: str
    work_id: str
    edition_id: str
    sources: dict[str, str] = field(default_factory=dict)

    def form_values(self) -> dict[str, Any]:
        """
        Convert metadata into initial values for the book form.

        Args:
            No parameters.

        Returns:
            Book form field values that the reader can edit.
        """
        return {"isbn": self.isbn13, "title": self.title, "author": self.author,
                "page_count": self.page_count, "published_year": self.published_year,
                "publisher": self.publisher, "synopsis": self.synopsis}


def author_from_edition(edition: dict[str, Any]) -> str:
    """
    Resolve the first author linked from an Open Library edition.

    Args:
        edition: Exact edition document.

    Returns:
        Author name, or an empty string if none can be resolved.
    """
    for item in edition.get("authors", []):
        reference = item.get("author", item)
        identifier = work_id(reference.get("key"))
        if identifier.startswith("OL") and identifier.endswith("A"):
            try:
                return fetch(f"/authors/{identifier}.json").get("name", "")
            except (OSError, ValueError):
                continue
    return ""


def lookup_isbn_metadata(value: str) -> BookMetadata:
    """
    Load exact paperback edition data and the parent work's first publication year.

    Args:
        value: ISBN printed on the reader's paperback copy.

    Returns:
        Available metadata for the exact paperback ISBN.
    """
    identifier = isbn13(value)
    if identifier is None:
        raise ValueError("Enter a valid ISBN-10 or ISBN-13.")
    try:
        edition = isbn_details(identifier)
    except (OSError, ValueError) as openlibrary_error:
        google = GoogleBooksCovers.from_config()
        candidate = google.find_isbn(identifier)
        if candidate is None:
            raise openlibrary_error
        cover_url = google.large_candidate_url(candidate.url) if candidate.url else ""
        return BookMetadata(
            identifier,
            candidate.title,
            candidate.authors[0] if candidate.authors else "",
            candidate.page_count,
            None,
            candidate.publisher[:120],
            cover_url,
            clean_provider_description(candidate.description),
            "",
            "",
            {name: "Google Books · exact ISBN" for name in ("title", "author_names", "isbn13", "page_count", "publisher", "cover_url", "synopsis")},
        )
    if edition.get("physical_format") and not is_paperback(edition):
        raise ValueError("Open Library marks this ISBN as a non-paperback edition.")
    summary = edition_summary(edition)
    linked = edition.get("works", [])
    parent_id = work_id(linked[0].get("key")) if linked else ""
    try:
        work = work_details(parent_id) if parent_id else {}
    except (OSError, ValueError):
        work = {}
    try:
        search = fetch("/search.json", {"q": f"isbn:{identifier}", "limit": 5,
            "fields": "title,author_name,cover_i,key"})
    except (OSError, ValueError):
        search = {}
    title = summary.title or work.get("title", "")
    matches = [item for item in search.get("docs", [])
               if SequenceMatcher(None, normalise(title), normalise(item.get("title"))).ratio() >= .85]
    result = next((item for item in matches if work_id(item.get("key")) == parent_id),
                  matches[0] if matches else {})
    author = (result.get("author_name") or [""])[0] or author_from_edition(edition)
    cover_url = summary.cover_url
    if not cover_url and result.get("cover_i"):
        cover_url = f"https://covers.openlibrary.org/b/id/{result['cover_i']}-L.jpg?default=false"
    if not cover_url:
        cover_url = f"https://covers.openlibrary.org/b/isbn/{identifier}-L.jpg?default=false"
    if not cover_url and title and author:
        try:
            cover_match = GoogleBooksCovers.from_config().find_cover(title, author, identifier)
            cover_url = cover_match.url if cover_match else ""
        except (OSError, ValueError):
            pass
    description = work.get("description") or ""
    synopsis = description.get("value", "") if isinstance(description, dict) else description
    metadata = BookMetadata(identifier, title, author, summary.pages, work_first_publication_year(work),
                        summary.publisher, cover_url, synopsis, parent_id, summary.id,
                        {name: "Open Library · work" if name in ("published_year", "synopsis") else "Open Library · exact ISBN"
                         for name in ("title", "author_names", "isbn13", "page_count", "published_year", "publisher", "cover_url", "synopsis")})
    if not metadata.synopsis or not metadata.author or not metadata.publisher or metadata.page_count is None:
        try:
            candidate = GoogleBooksCovers.from_config().find_isbn(identifier)
        except (OSError, ValueError):
            candidate = None
        if candidate:
            changes = {}
            for name, value in (("synopsis", clean_provider_description(candidate.description)),
                                ("author", candidate.authors[0] if candidate.authors else ""),
                                ("publisher", candidate.publisher[:120]), ("page_count", candidate.page_count)):
                if not getattr(metadata, name) and value:
                    changes[name] = value
                    metadata.sources["author_names" if name == "author" else name] = "Google Books · exact ISBN fallback"
            metadata = replace(metadata, **changes)
    return metadata

