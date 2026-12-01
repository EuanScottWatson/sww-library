"""
Add a persistent page count correction to catalogue books.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    """
    Apply the page count override column to the Book table.

    Args:
        dependencies: Required earlier library migration.
        operations: Database field addition.

    Returns:
        A migration that retains existing book page counts.
    """

    dependencies = [("library", "0003_book_openlibrary_ids")]

    operations = [
        migrations.AddField(
            model_name="book", name="page_count_override",
            field=models.PositiveIntegerField(blank=True, null=True),
        ),
    ]
