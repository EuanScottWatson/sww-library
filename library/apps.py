"""
Register the household library application with Django.
"""

from django.apps import AppConfig


class LibraryConfig(AppConfig):
    """
    Register the household library Django application.

    Args:
        No construction parameters.

    Returns:
        Django application configuration for the library.
    """

    default_auto_field = "django.db.models.BigAutoField"
    name = "library"
