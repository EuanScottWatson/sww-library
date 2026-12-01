"""
Preserve manually chosen covers and allow full provider image URLs.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    """
    Add a cover lock and a larger URL field to catalogue books.

    Args:
        dependencies: Earlier library migrations required by this change.
        operations: Database changes for cover selection persistence.

    Returns:
        A migration that preserves existing book and reading records.
    """

    dependencies = [("library", "0006_author_birth_date_author_death_date_and_more")]

    operations = [
        migrations.AddField(
            model_name="book",
            name="cover_locked",
            field=models.BooleanField(default=False),
        ),
        migrations.AlterField(
            model_name="book",
            name="cover_url",
            field=models.URLField(blank=True, max_length=2_000),
        ),
        migrations.RunSQL(
            "UPDATE library_book SET cover_locked = 1 WHERE cover_url <> ''",
            reverse_sql=migrations.RunSQL.noop,
        ),
    ]
