"""
Allow local cover paths alongside remote image URLs.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    """
    Store a selected cover as a URL or application relative image path.

    Args:
        dependencies: Earlier cover lock migration.
        operations: Cover field type change without altering stored values.

    Returns:
        A migration that keeps existing cover selections.
    """

    dependencies = [("library", "0007_book_cover_locked_and_longer_url")]

    operations = [
        migrations.AlterField(
            model_name="book",
            name="cover_url",
            field=models.CharField(blank=True, max_length=2_000),
        ),
    ]
