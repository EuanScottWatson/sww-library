"""
Choose an available cover for unread books from their Goodreads ISBN.
"""

import re

from dataclasses import dataclass

from .cover_sources import AmazonISBNImages
from .covers import GoogleBooksCovers, find_work_cover, remote_image_dimensions
from .openlibrary import fetch, same_book_result


@dataclass(frozen=True)
class CoverChoice:
    """
    Hold a cover URL with its source and measured resolution.

    Args:
        url: Direct cover image URL.
        source: Provider that resolved the image.
        width: Measured image width in pixels.
        height: Measured image height in pixels.

    Returns:
        An immutable, checked cover choice.
    """

    url: str
    source: str
    width: int
    height: int


class GoodreadsCoverFinder:
    """
    Find an exact-ISBN cover, then fall back to book and author metadata.

    Args:
        google: Configured Google Books client, when available.

    Returns:
        Cover finder used only for books without a displayed image.
    """

    def __init__(self, google: GoogleBooksCovers | None):
        """
        Keep the configured provider client for repeated cover lookups.

        Args:
            google: Google Books client, or None without an API key.

        Returns:
            Initialised cover finder.
        """
        self.google = google

    def checked(self, url: str, source: str) -> CoverChoice | None:
        """
        Accept a reachable, portrait cover image with usable dimensions.

        Args:
            url: Candidate provider image URL.
            source: Provider label for the import report.

        Returns:
            Measured cover choice or None for a missing placeholder image.
        """
        dimensions = remote_image_dimensions(url)
        if not dimensions:
            return None
        width, height = dimensions
        if width < 180 or height < 260 or height <= width:
            return None
        return CoverChoice(url, source, width, height)

    def openlibrary_title(self, title: str, author: str) -> CoverChoice | None:
        """
        Find a usable Open Library work cover when no ISBN image exists.

        Args:
            title: Simplified title from the Goodreads book row.
            author: Primary author name used to disambiguate work results.

        Returns:
            Largest matching work image, or None when none is available.
        """
        choices = []
        search_titles = [title]
        prefix = title.split(":", 1)[0].strip()
        if len(prefix) >= 12 and prefix != title:
            search_titles.append(prefix)
        for search_title in search_titles:
            try:
                results = fetch("/search.json", {
                    "title": search_title, "author": author, "limit": 15,
                    "fields": "title,author_name,cover_i",
                }).get("docs", [])
            except (OSError, ValueError):
                continue
            for result in results:
                cover_id = result.get("cover_i")
                if not cover_id or not same_book_result(result, search_title, author):
                    continue
                choice = self.checked(
                    f"https://covers.openlibrary.org/b/id/{cover_id}-L.jpg?default=false",
                    "openlibrary-title",
                )
                if choice:
                    choices.append(choice)
                if len(choices) >= 4:
                    return max(choices, key=lambda item: item.width * item.height)
        return max(choices, key=lambda item: item.width * item.height, default=None)

    def find(self, title: str, author: str, isbn: str) -> CoverChoice | None:
        """
        Prefer the largest verified exact-ISBN image for one unread book.

        Args:
            title: Catalogue title used only when ISBN sources have no cover.
            author: Primary author name used for title fallback.
            isbn: Goodreads ISBN-13 stored on the catalogue book.

        Returns:
            Best available cover or None when the providers have no image.
        """
        exact: list[CoverChoice] = []
        if isbn:
            openlibrary = self.checked(
                f"https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg?default=false",
                "openlibrary-isbn",
            )
            if openlibrary:
                exact.append(openlibrary)
            if self.google:
                try:
                    candidate = self.google.find_isbn(isbn)
                except (OSError, ValueError):
                    candidate = None
                if candidate and candidate.url:
                    google = self.checked(self.google.large_candidate_url(candidate.url), "google-isbn")
                    if not google:
                        google = self.checked(candidate.url, "google-isbn")
                    if google:
                        exact.append(google)
            amazon = AmazonISBNImages().find_by_isbn(isbn, title)
            if amazon:
                retailer = self.checked(amazon.url, "amazon-isbn")
                if retailer:
                    exact.append(retailer)
        if exact:
            return max(exact, key=lambda choice: (choice.width * choice.height, choice.source == "openlibrary-isbn"))

        simple_title = re.sub(r"\s*\([^)]*(?:#\d+|collection|classics)[^)]*\)", "", title,
                              flags=re.IGNORECASE).strip()
        if self.google:
            try:
                match = self.google.find_cover(simple_title, author)
            except (OSError, ValueError):
                match = None
            if match:
                google = self.checked(match.url, "google-title")
                if google:
                    return google
        match = find_work_cover(simple_title, author)
        if match:
            return self.checked(match.url, "openlibrary-work")
        return self.openlibrary_title(simple_title, author)
