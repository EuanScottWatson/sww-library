"""
Retain an edition's ASIN when no exact ISBN can be verified.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    """
Add an optional searchable Amazon identifier to catalogue books.

    Args:
        dependencies: Goodreads library import schema.
        operations: Add the indexed optional ASIN field.

    Returns:
        A migration that keeps existing book identifiers intact.
    """

    dependencies = [
        ('library', '0009_book_goodreads_book_id_alter_readingrecord_status_and_more'),
    ]

    operations = [
        migrations.AddField(
            model_name='book',
            name='asin',
            field=models.CharField(blank=True, db_index=True, max_length=10),
        ),
    ]
