"""
Gather selectable book covers from catalogue and publisher sources.
"""

from dataclasses import dataclass, field
from typing import Any

from .cover_sources import AmazonISBNImages, HardCaseCrimeCovers, PanMacmillanCovers
from .covers import GoogleBookCandidate, GoogleBooksCovers, is_supported_cover_url
from .openlibrary import EditionChoice, fetch, is_paperback, isbn13, same_book_result, work_editions, work_id


@dataclass(frozen=True)
class BookCoverOption:
    """
    Describe one verified cover image a reader can choose for a book.

    Args:
        url: Direct image URL from a supported cover provider.
        title: Edition or volume title associated with the image.
        source: Provider and edition details for display.
        isbn: ISBN associated with the image, when known.
        display_url: Preserved local display image for the current selection, when available.

    Returns:
        An immutable option for the cover selection grid.
    """

    url: str
    title: str
    source: str
    isbn: str
    display_url: str = ""


@dataclass
class CoverOptionCollection:
    """
    Keep selectable cover URLs unique and restricted to supported sources.

    Args:
        No construction parameters.

    Returns:
        A mutable collection of distinct cover choices.
    """

    options: list[BookCoverOption] = field(default_factory=list)
    seen_urls: set[str] = field(default_factory=set)

    def add(self, url: str, title: str, source: str, isbn: str = "") -> bool:
        """
        Add a unique image from an allowed provider.

        Args:
            url: Candidate image URL.
            title: Title shown with the image.
            source: Provider label shown with the image.
            isbn: Related ISBN when available.

        Returns:
            True if a new selectable cover was added.
        """
        if not url or url in self.seen_urls or not is_supported_cover_url(url):
            return False
        self.seen_urls.add(url)
        self.options.append(BookCoverOption(url, title, source, isbn))
        return True

    def prepend(self, url: str, title: str, source: str, isbn: str = "") -> bool:
        """
        Add a distinct, supported cover before other choices.

        Args:
            url: Candidate image URL.
            title: Title shown with the image.
            source: Provider label shown with the image.
            isbn: Related ISBN when available.

        Returns:
            True if a new selectable cover was added first.
        """
        if not self.add(url, title, source, isbn):
            return False
        self.options.insert(0, self.options.pop())
        return True


def cover_options_for_isbn(
    identifier: str,
    title: str,
    author: str,
    edition_choices: list[EditionChoice] | None = None,
    google_candidates: list[GoogleBookCandidate] | None = None,
    providers: tuple[str, ...] = ("openlibrary", "google", "publishers"),
    errors: list[str] | None = None,
) -> list[BookCoverOption]:
    """
    Gather cover choices for a title across works, editions, and providers.

    Args:
        identifier: Reader supplied paperback ISBN, when available.
        title: Resolved book title used for provider searches.
        author: Resolved author name used to find paperback editions.
        edition_choices: Paperback Open Library editions already retrieved.
        google_candidates: Google Books matches already retrieved for the ISBN.
        providers: Independent sources to query for incremental results.
        errors: Optional collection for reporting recoverable provider failures.

    Returns:
        Distinct image URLs; the browser checks that each image loads.
    """
    normalized_isbn = isbn13(identifier) if identifier else None
    if not normalized_isbn and not title:
        return []
    editions = edition_choices or []
    known_paperback_isbns = {normalized_isbn} if normalized_isbn else set()
    for choice in editions:
        edition = choice.summary
        if edition.isbn13 and is_paperback({"physical_format": edition.physical_format}):
            known_paperback_isbns.add(edition.isbn13)

    collection = CoverOptionCollection()

    if normalized_isbn and "openlibrary" in providers:
        collection.add(
            f"https://covers.openlibrary.org/b/isbn/{normalized_isbn}-L.jpg?default=false",
            title,
            "Open Library · ISBN cover",
            normalized_isbn,
        )
        retailer_cover = AmazonISBNImages().find_by_isbn(normalized_isbn, title)
        if retailer_cover:
            collection.add(retailer_cover.url, retailer_cover.title,
                       "Amazon · ISBN cover", retailer_cover.isbn)
    hard_case_cover = HardCaseCrimeCovers().find_by_isbn(normalized_isbn or "", title) if "publishers" in providers else None
    if hard_case_cover:
        collection.prepend(
            hard_case_cover.url,
            hard_case_cover.title,
            "Hard Case Crime · verified paperback cover",
            hard_case_cover.isbn,
        )
    publisher_cover = PanMacmillanCovers().find_by_isbn(normalized_isbn or "", title) if normalized_isbn and "publishers" in providers else None
    if publisher_cover:
        collection.add(
            publisher_cover.url,
            publisher_cover.title,
            "Pan Macmillan · Paperback cover",
            publisher_cover.isbn,
        )
    if title and "openlibrary" in providers:
        try:
            work_results: dict[str, dict[str, Any]] = {}
            for parameters in ({"title": title, "author": author}, {"title": title}):
                try:
                    search = fetch("/search.json", {
                        **parameters,
                        "limit": 40,
                        "fields": "key,title,author_name,cover_i,editions,editions.key,editions.title,editions.covers,editions.isbn_10,editions.isbn_13,editions.physical_format",
                    })
                except (OSError, ValueError):
                    if errors is not None:
                        errors.append("Open Library search failed.")
                    continue
                for result in search.get("docs", []):
                    identifier = work_id(result.get("key"))
                    if identifier:
                        work_results.setdefault(identifier, result)
            for identifier, result in work_results.items():
                if not same_book_result(result, title, ""):
                    continue
                if result.get("cover_i"):
                    collection.add(
                        f"https://covers.openlibrary.org/b/id/{result['cover_i']}-L.jpg?default=false",
                        result.get("title", title),
                        "Open Library · work cover",
                    )
                try:
                    all_editions = work_editions(identifier, limit=500)
                except (OSError, ValueError):
                    if errors is not None:
                        errors.append("Open Library edition lookup failed.")
                    all_editions = result.get("editions", {}).get("docs", [])
                for edition in all_editions:
                    edition_title = edition.get("title") or result.get("title", title)
                    edition_isbns = [isbn13(value) for value in (
                        (edition.get("isbn_13") or []) + (edition.get("isbn_10") or [])
                    )]
                    edition_isbn_value = next((value for value in edition_isbns if value), "")
                    for cover_id in edition.get("covers", []):
                        collection.add(
                            f"https://covers.openlibrary.org/b/id/{cover_id}-L.jpg?default=false",
                            edition_title,
                            "Open Library · edition cover",
                            edition_isbn_value,
                        )
        except (OSError, ValueError):
            pass
    for choice in editions:
        edition = choice.summary
        if edition.isbn13:
            collection.add(
                edition.cover_url,
                edition.title,
                "Open Library · edition cover",
                edition.isbn13,
            )
            retailer_cover = AmazonISBNImages().find_by_isbn(edition.isbn13, edition.title)
            if retailer_cover:
                collection.add(retailer_cover.url, retailer_cover.title,
                           "Amazon · ISBN cover", retailer_cover.isbn)

    if "google" not in providers:
        return collection.options

    candidates = google_candidates
    candidates_by_id = {candidate.volume_id: candidate for candidate in candidates or []}
    google: GoogleBooksCovers | None = None
    if title and candidates is None:
        try:
            google = GoogleBooksCovers.from_config()
            for candidate in google.find_candidates(title, author, normalized_isbn):
                candidates_by_id.setdefault(candidate.volume_id, candidate)
        except (OSError, ValueError):
            google = None
    for candidate in candidates_by_id.values():
        matching_isbn = next((value for value in candidate.isbns if value in known_paperback_isbns), "")
        candidate_url = candidate.url
        if google and candidate_url:
            candidate_url = google.large_candidate_url(candidate_url)
        source = "Google Books · paperback ISBN" if matching_isbn else "Google Books · cover match"
        collection.add(candidate_url, candidate.title, source, matching_isbn)
    return collection.options
