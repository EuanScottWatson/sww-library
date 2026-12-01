"""
Track catalogue field provenance and apply explicitly reviewed metadata changes.

Page counts from the reader remain authoritative. Preview tokens are signed,
bound to a book snapshot, and cannot override protected fields.
"""

import hashlib
import json

from dataclasses import dataclass
from typing import Any

from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from library.author_registry import AuthorRegistry
from library.metadata import BookMetadata
from library.models import Author, Book


@dataclass(frozen=True)
class FieldProposal:
    """
    Describe a current field and a provider suggestion for review.

    Args:
        name: Catalogue field identifier.
        label: Human-readable field name.
        current: Current catalogue value.
        suggested: Provider suggestion, when available.
        source: Provider supplying the suggestion.
        current_source: Recorded origin of the current value.
        locked: Whether provider changes are blocked.
        changed: Whether the suggestion differs from the current value.

    Returns:
        An immutable comparison row for the metadata review page.
    """

    name: str
    label: str
    current: Any
    suggested: Any
    source: str
    current_source: str
    locked: bool
    changed: bool


class CatalogueMetadata:
    """
    Keep manual corrections, field locks, and refresh previews consistent.

    Args:
        No construction parameters.

    Returns:
        A reusable service for catalogue forms and provider previews.
    """

    FIELDS = {"title": "Title", "subtitle": "Subtitle", "author_names": "Authors", "isbn13": "Paperback ISBN", "publisher": "Publisher", "published_year": "First publication year", "synopsis": "Description", "cover_url": "Cover URL"}
    SALT = "library.metadata-preview.v1"

    @staticmethod
    def value(book: Book, name: str) -> Any:
        """
        Read one editable value, including the linked author list.

        Args:
            book: Catalogue book being reviewed.
            name: Editable field identifier.

        Returns:
            Current field value or newline-separated authors.
        """
        if name == "author_names":
            return "\n".join(book.authors.order_by("name").values_list("name", flat=True))
        return getattr(book, name)

    @staticmethod
    def is_locked(book: Book, name: str) -> bool:
        """
        Resolve protection consistently for forms, previews and provider commands.

        Args:
            book: Shared catalogue entry.
            name: Field identifier being considered for a provider update.

        Returns:
            Whether the field is protected, including authoritative page counts.
        """
        if name in ("page_count", "page_count_override"):
            return True
        return bool(book.metadata_state.get(name, {}).get("locked") or
                    name == "cover_url" and book.cover_locked or
                    name == "isbn13" and book.edition_locked)

    @classmethod
    def fingerprint(cls, book: Book) -> str:
        """
        Identify the exact catalogue snapshot used for a provider preview.

        Args:
            book: Catalogue book and its protection state.

        Returns:
            Stable hash that changes when editable values or locks change.
        """
        values = {name: cls.value(book, name) for name in cls.FIELDS}
        values["metadata_state"] = book.metadata_state
        values["page_count"] = book.page_count
        values["page_count_override"] = book.page_count_override
        return hashlib.sha256(json.dumps(values, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    @classmethod
    def mark(cls, book: Book, names: list[str], source: str, locked: bool = False) -> dict[str, Any]:
        """
        Record the origin and protection status of fields changed together.

        Args:
            book: Book whose provenance is being updated.
            names: Names of fields supplied by the caller.
            source: Human-readable data origin.
            locked: Whether future provider changes should be blocked.

        Returns:
            Updated field state, also assigned to the book for its next save.
        """
        state = dict(book.metadata_state)
        for name in names:
            state[name] = {"source": source, "locked": locked, "updated_at": timezone.now().isoformat()}
        book.metadata_state = state
        return state

    @classmethod
    def preview(cls, book: Book, metadata: BookMetadata) -> tuple[list[FieldProposal], str]:
        """
        Build field comparisons and a signed proposal without updating the book.

        Args:
            book: Current shared catalogue entry.
            metadata: Exact-ISBN metadata returned by a provider.

        Returns:
            Comparison rows and a signed token for the reviewed save request.
        """
        proposed = {"title": metadata.title, "author_names": metadata.author, "isbn13": metadata.isbn13, "publisher": metadata.publisher, "published_year": metadata.published_year, "synopsis": metadata.synopsis, "cover_url": metadata.cover_url}
        rows = []
        for name, suggested in proposed.items():
            current = cls.value(book, name)
            state = book.metadata_state.get(name, {})
            locked = cls.is_locked(book, name)
            rows.append(FieldProposal(name, cls.FIELDS[name], current, suggested, metadata.sources.get(name, "ISBN provider lookup"), state.get("source", "Existing catalogue"), locked, bool(suggested) and suggested != current))
        rows.append(FieldProposal("page_count", "Recorded page count", book.effective_page_count, metadata.page_count, metadata.sources.get("page_count", "ISBN provider lookup"), book.metadata_state.get("page_count_override" if book.page_count_override is not None else "page_count", {}).get("source", "Reader's recorded count"), True, metadata.page_count != book.effective_page_count))
        token = signing.dumps({"book": book.pk, "snapshot": cls.fingerprint(book), "values": proposed, "sources": metadata.sources}, salt=cls.SALT, compress=True)
        return rows, token

    @classmethod
    def apply(cls, book_id: int, token: str, selected: list[str]) -> Book:
        """
        Apply selected unlocked suggestions against the original preview snapshot.

        Args:
            book_id: Catalogue identifier for the reviewed book.
            token: Signed preview token, valid for one hour.
            selected: Names of fields explicitly checked by the reader.

        Returns:
            Updated book; raises ValueError if the preview is stale or tampered.
        """
        try:
            proposal = signing.loads(token, salt=cls.SALT, max_age=3600)
        except signing.BadSignature as exc:
            raise ValueError("This preview expired. Search again before saving.") from exc
        with transaction.atomic():
            book = Book.objects.select_for_update().get(pk=book_id)
            if proposal["book"] != book_id or proposal["snapshot"] != cls.fingerprint(book):
                raise ValueError("The book changed after this preview. Search again to review the latest values.")
            for name in dict.fromkeys(selected):
                if name not in cls.FIELDS or name not in proposal["values"]:
                    raise ValueError("An invalid metadata field was selected.")
                if cls.is_locked(book, name):
                    raise ValueError("Unlock the protected field in Edit book details before applying metadata.")
                value = proposal["values"][name]
                if not value:
                    continue
                try:
                    model_field = Author._meta.get_field("name") if name == "author_names" else Book._meta.get_field(name)
                    value = model_field.clean(value, book)
                except ValidationError as exc:
                    raise ValueError(f"Invalid {cls.FIELDS[name].lower()}: {'; '.join(exc.messages)}") from exc
                if name == "published_year" and not 1 <= value <= 9999:
                    raise ValueError("The first publication year must be between 1 and 9999.")
                if name == "author_names":
                    book.authors.set([AuthorRegistry().get_or_create(value)])
                else:
                    setattr(book, name, value)
                cls.mark(book, [name], proposal["sources"].get(name, "ISBN provider lookup"), locked=name in ("cover_url", "isbn13"))
                if name == "cover_url":
                    book.cover_locked = True
                elif name == "isbn13":
                    book.edition_locked = True
            if "isbn13" in selected:
                book.openlibrary_work_id = ""
                book.openlibrary_edition_id = ""
            book.save()
        return book
