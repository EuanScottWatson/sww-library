"""
Add Goodreads book identifiers, did-not-finish status, and personal shelves.
"""

import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """
Store Goodreads-linked reading state and per-reader book groupings.

    Args:
        dependencies: Existing library schema and configured user model.
        operations: Identifier, status choices, and shelf table changes.

    Returns:
        A migration preserving all earlier catalogue and reading data.
    """

    dependencies = [
        ('library', '0008_book_cover_path'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.AddField(
            model_name='book',
            name='goodreads_book_id',
            field=models.CharField(blank=True, max_length=32, null=True, unique=True),
        ),
        migrations.AlterField(
            model_name='readingrecord',
            name='status',
            field=models.CharField(choices=[('want', 'Want to read'), ('reading', 'Currently reading'), ('read', 'Read'), ('dnf', 'Did not finish')], default='want', max_length=12),
        ),
        migrations.CreateModel(
            name='Shelf',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100)),
                ('books', models.ManyToManyField(blank=True, related_name='shelves', to='library.book')),
                ('user', models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name='shelves', to=settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['name'],
                'constraints': [models.UniqueConstraint(fields=('user', 'name'), name='unique_reader_shelf')],
            },
        ),
    ]
