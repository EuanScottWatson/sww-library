"""
Add local cover state and preserve existing catalogue values as protected data.
"""

from typing import Any

from django.db import migrations, models


def protect_existing(apps: Any, schema_editor: Any):
    """
    Record existing populated values without guessing their historical provider.

    Args:
        apps: Historical model registry supplied by Django.
        schema_editor: Migration database connection.

    Returns:
        No value; marks current catalogue data as protected in place.
    """
    Book = apps.get_model("library", "Book")
    for book in Book.objects.using(schema_editor.connection.alias).iterator():
        names = [name for name in ("title", "subtitle", "isbn13", "publisher", "published_year", "synopsis", "page_count", "page_count_override") if getattr(book, name) is not None and getattr(book, name) != ""]
        if book.authors.exists():
            names.append("author_names")
        state = {name: {"source": "Existing catalogue · historical source unknown", "locked": True} for name in names}
        if book.cover_url:
            state["cover_url"] = {"source": "Previously selected cover", "locked": book.cover_locked}
        book.metadata_state = state
        book.save(update_fields=["metadata_state"])


class Migration(migrations.Migration):
    """
    Store cover preservation status and editable field provenance.

    Args:
        No construction parameters.

    Returns:
        Forward schema migration that retains existing metadata and page counts.
    """

    dependencies = [("library", "0014_merge_transliterated_author_duplicates")]
    operations = [
        migrations.AddField(model_name="book", name="cover_storage", field=models.JSONField(blank=True, default=dict)),
        migrations.AddField(model_name="book", name="metadata_state", field=models.JSONField(blank=True, default=dict)),
        migrations.RunPython(protect_existing, migrations.RunPython.noop),
    ]
