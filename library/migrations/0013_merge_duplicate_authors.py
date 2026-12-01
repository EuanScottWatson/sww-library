"""
Merge author profiles whose names differ only in punctuation or spacing.
"""

import re
import unicodedata

from typing import Any

from django.db import migrations


def author_key(name: str) -> str:
    """
    Normalize author names for exact duplicate detection.

    Args:
        name: Stored author display name.

    Returns:
        Lowercase ASCII letters and digits without punctuation.
    """
    ascii_name = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().casefold()
    return re.sub(r"[^a-z0-9]+", "", ascii_name)


def merge_duplicate_authors(apps: Any, schema_editor: Any):
    """
    Merge duplicate author profiles and preserve their book relationships.

    Args:
        apps: Historical Django model registry for this migration.
        schema_editor: Database schema editor for the active connection.

    Returns:
        No explicit value; duplicate rows and metadata are merged in place.
    """
    Author = apps.get_model("library", "Author")
    Book = apps.get_model("library", "Book")
    relation = Book.authors.through
    grouped: dict[str, list[Any]] = {}
    for author in Author.objects.order_by("id"):
        grouped.setdefault(author_key(author.name), []).append(author)

    metadata_fields = (
        "bio", "photo_url", "openlibrary_id", "birth_date", "death_date", "wikipedia_url",
    )
    for authors in grouped.values():
        if len(authors) < 2:
            continue
        canonical = authors[0]
        for duplicate in authors[1:]:
            changed_fields = []
            for field_name in metadata_fields:
                if not getattr(canonical, field_name) and getattr(duplicate, field_name):
                    setattr(canonical, field_name, getattr(duplicate, field_name))
                    changed_fields.append(field_name)
            if changed_fields:
                canonical.save(update_fields=changed_fields)

            for book_author in relation.objects.filter(author_id=duplicate.pk):
                already_linked = relation.objects.filter(
                    book_id=book_author.book_id,
                    author_id=canonical.pk,
                ).exists()
                if already_linked:
                    book_author.delete()
                else:
                    relation.objects.filter(pk=book_author.pk).update(author_id=canonical.pk)
            duplicate.delete()


class Migration(migrations.Migration):
    """
    Apply punctuation-insensitive author deduplication to existing data.
    """

    dependencies = [("library", "0012_author_photo_url")]

    operations = [migrations.RunPython(merge_duplicate_authors, migrations.RunPython.noop)]
