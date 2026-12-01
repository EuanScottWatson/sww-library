"""
Expose catalogue and reading models to the household administrator.
"""

from django.contrib import admin

from .models import Author, Book, ReadingRecord, Series, Shelf

admin.site.register([Author, Book, ReadingRecord, Series, Shelf])
