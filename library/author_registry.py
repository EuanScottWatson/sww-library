"""
Reuse author profiles when imported names differ only in punctuation or spacing.
"""

from .models import Author
from .openlibrary import normalise


def openlibrary_id_is_available(author: Author, identifier: str) -> bool:
    """
    Check whether an Open Library author ID is unassigned or belongs to this profile.

    Args:
        author: Local author profile that may receive the identifier.
        identifier: Open Library author ID to assign.

    Returns:
        True when assigning the identifier will not conflict with another profile.
    """
    return not Author.objects.filter(openlibrary_id=identifier).exclude(pk=author.pk).exists()


class AuthorRegistry:
    """
    Resolve author names to one existing catalogue profile.

    Args:
        No construction parameters.

    Returns:
        A lookup registry containing the current author profiles.
    """

    def __init__(self):
        """
        Index current authors by their punctuation-insensitive names.

        Args:
            No parameters.

        Returns:
            An initialised author registry.
        """
        self._authors: dict[str, Author] = {
            normalise(author.name): author
            for author in Author.objects.all().order_by("id")
        }

    def get_or_create(self, name: str) -> Author:
        """
        Reuse a matching profile or create a cleaned author name.

        Args:
            name: Author name from a form or imported catalogue record.

        Returns:
            Existing or newly created author profile.
        """
        cleaned_name = " ".join(name.split())
        key = normalise(cleaned_name)
        if not key:
            raise ValueError("An author name must contain at least one letter or number.")
        author = self._authors.get(key)
        if author is None:
            author = Author.objects.create(name=cleaned_name)
            self._authors[key] = author
        return author
