"""
Remove provider-assigned genres in favour of reader-owned shelves.
"""

from django.db import migrations


class Migration(migrations.Migration):
    """
    Drop the Genre model and its relation from catalogue books.

    Args:
        No construction parameters.

    Returns:
        A migration that leaves Goodreads and personal shelf data intact.
    """

    dependencies = [
        ('library', '0010_book_asin'),
    ]

    operations = [
        migrations.RemoveField(
            model_name='book',
            name='genres',
        ),
        migrations.DeleteModel(
            name='Genre',
        ),
    ]
