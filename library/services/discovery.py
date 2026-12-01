"""
Run independent book discovery sources for progressively delivered results.

HTTP requests query one source at a time. A provider failure leaves the other
sources usable, and no narrower cover filters are introduced for performance.
"""

from dataclasses import dataclass, field, replace

from library.cover_discovery import BookCoverOption, cover_options_for_isbn
from library.cover_sources import AmazonISBNImages
from library.covers import GoogleBooksCovers
from library.openlibrary import EditionChoice, edition_summary, isbn_details, is_paperback, search_paperback_editions, work_id


@dataclass
class DiscoveryResult:
    """
    Hold one source's independently renderable search results.

    Args:
        covers: Displayable image candidates, checked by the browser.
        editions: Paperback editions offered by Open Library.
        error: Safe provider failure message, when the lookup failed.

    Returns:
        A result that can appear without waiting for other providers.
    """

    covers: list[BookCoverOption] = field(default_factory=list)
    editions: list[EditionChoice] = field(default_factory=list)
    error: str = ""


class BookDiscovery:
    """
    Coordinate one provider without mixing lookups into Django page views.

    Args:
        No construction parameters.

    Returns:
        Independently reusable discovery service.
    """

    SOURCES = {"openlibrary": "Open Library", "google": "Google Books", "publishers": "Publishers and retailers"}

    def search(self, source: str, isbn: str, title: str, author: str, current_edition: str = "") -> DiscoveryResult:
        """
        Retrieve covers and paperback editions from a single source.

        Args:
            source: Registered provider identifier.
            isbn: Reader-supplied paperback ISBN, when present.
            title: Book name used for broad cover searches.
            author: Author name used to disambiguate book searches.
            current_edition: Selected Open Library edition identifier.

        Returns:
            Available choices with a source-specific error on failure.
        """
        result = DiscoveryResult()
        try:
            if source == "openlibrary":
                if isbn:
                    try:
                        edition = isbn_details(isbn)
                        if is_paperback(edition) or not edition.get("physical_format"):
                            works = edition.get("works", [])
                            summary = edition_summary(edition)
                            title = summary.title or title
                            result.editions.append(EditionChoice(summary, work_id(works[0].get("key")) if works else ""))
                    except (OSError, ValueError):
                        pass
                else:
                    result.editions = search_paperback_editions(title, author, current_edition)
                failures: list[str] = []
                result.covers = cover_options_for_isbn(isbn, title, author, result.editions, providers=("openlibrary",), errors=failures)
                if failures:
                    result.error = "Some Open Library searches failed. Available matches are shown."
            elif source == "google":
                google = GoogleBooksCovers.from_config()
                if isbn:
                    try:
                        exact = google.find_isbn(isbn)
                    except (OSError, ValueError):
                        exact = None
                    if exact:
                        title = exact.title or title
                        author = exact.authors[0] if exact.authors else author
                candidates = {}
                for search_author in dict.fromkeys((author, "")):
                    try:
                        for candidate in google.find_candidates(title, search_author, isbn):
                            candidates.setdefault(candidate.volume_id, candidate)
                    except (OSError, ValueError):
                        result.error = "Some Google Books searches failed. Available matches are shown."
                enlarged = [replace(candidate, url=google.large_candidate_url(candidate.url)) for candidate in candidates.values() if candidate.url]
                result.covers = cover_options_for_isbn(isbn, title, author, google_candidates=enlarged, providers=("google",))
            elif source == "publishers":
                result.covers = cover_options_for_isbn(isbn, title, author, providers=("publishers",))
                retailer = AmazonISBNImages().find_by_isbn(isbn, title)
                if retailer and all(option.url != retailer.url for option in result.covers):
                    result.covers.append(BookCoverOption(retailer.url, retailer.title, "Amazon · ISBN cover", retailer.isbn))
            else:
                raise ValueError("Unknown book source.")
        except (OSError, ValueError):
            result.error = f"{self.SOURCES.get(source, 'Book source')} could not complete this search. Try this source again."
        return result
