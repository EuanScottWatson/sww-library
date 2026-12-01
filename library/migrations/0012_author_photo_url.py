"""
Store a provider-supplied author portrait URL on each author profile.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    """
    Add a portrait URL without changing existing author biography data.

    Args:
        No construction parameters.

    Returns:
        A migration that adds the optional author portrait field.
    """

    dependencies = [
        ("library", "0011_remove_book_genres_delete_genre"),
    ]

    operations = [
        migrations.AddField(
            model_name="author",
            name="photo_url",
            field=models.CharField(blank=True, max_length=2_000),
        ),
    ]
