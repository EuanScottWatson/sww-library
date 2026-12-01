"""
Protect manually chosen editions from later automatic imports.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    """
    Add an edition lock to the Book table.

    Args:
        dependencies: Required earlier library migration.
        operations: Database field addition.

    Returns:
        A migration that defaults existing books to automatic matching.
    """

    dependencies = [("library", "0004_book_page_count_override")]

    operations = [
        migrations.AddField(
            model_name="book", name="edition_locked",
            field=models.BooleanField(default=False),
        ),
    ]
