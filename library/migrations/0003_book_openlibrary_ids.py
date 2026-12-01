from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("library", "0002_alter_readingrecord_unique_together_and_more")]

    operations = [
        migrations.AddField(
            model_name="book", name="openlibrary_work_id",
            field=models.CharField(blank=True, db_index=True, max_length=32),
        ),
        migrations.AddField(
            model_name="book", name="openlibrary_edition_id",
            field=models.CharField(blank=True, max_length=32),
        ),
    ]
