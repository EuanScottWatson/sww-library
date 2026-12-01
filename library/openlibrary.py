"""
Provide Open Library lookups for importing books and choosing editions.
"""

import hashlib
import json
import re
import unicodedata

from dataclasses import dataclass
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from django.core.cache import cache


BASE = "https://openlibrary.org"
HEADERS = {"User-Agent": "SWW-Library/0.2 (personal library metadata lookup)"}


@dataclass(frozen=True)
class EditionSummary:
    """
    Hold the edition fields used by the catalogue and picker.

    Args:
        id: Open Library edition identifier.
        title: Edition title.
        isbn13: Validated ISBN-13, if present.
        publisher: Publisher names.
        published: Publication date as supplied by Open Library.
        pages: Edition page count, if known.
        cover_url: Full size cover URL, if present.
        language: Open Library language identifiers.
        physical_format: Binding description supplied by Open Library.

    Returns:
        An immutable edition description.
    """

    id: str
    title: str
    isbn13: str | None
    publisher: str
    published: str
    pages: int | None
    cover_url: str
    language: str
    physical_format: str


@dataclass(frozen=True)
class AuthorSummary:
    """
    Hold useful biography details from an Open Library author record.

    Args:
        id: Open Library author identifier.
        name: Canonical author name.
        bio: Short biography, when supplied.
        birth_date: Birth date as listed by Open Library.
        death_date: Death date as listed by Open Library.
        wikipedia_url: Wikipedia reference supplied by the source record.
        photo_url: Author portrait URL when the author record has a photo.

    Returns:
        An immutable author summary for the catalogue profile.
    """

    id: str
    name: str
    bio: str
    birth_date: str
    death_date: str
    wikipedia_url: str
    photo_url: str


@dataclass(frozen=True)
class EditionChoice:
    """
    Pair a paperback edition with the work used to find it.

    Args:
        summary: Edition metadata shown to the reader.
        work_id: Parent work identifier, if Open Library supplies one.

    Returns:
        An immutable edition choice with its parent work.
    """

    summary: EditionSummary
    work_id: str


@dataclass(frozen=True)
class MatchResult:
    """
    Hold the best work and edition found for a source book.

    Args:
        work_id: Open Library work identifier, if found.
        work: Original work document, if found.
        edition: Edition document, if found.
        score: Match score for title, author, pages, and year.

    Returns:
        An immutable matching result.
    """

    work_id: str | None
    work: dict[str, Any] | None
    edition: dict[str, Any] | None
    score: float

    @property
    def matched(self) -> bool:
        """
        Decide whether the match is strong enough to apply.

        Args:
            No parameters.

        Returns:
            True when a candidate edition meets the confidence threshold.
        """
        return self.edition is not None and self.score >= 105


def fetch(path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Fetch JSON from an Open Library API path.

    Args:
        path: API path beginning with a slash.
        params: Optional query parameters.

    Returns:
        The decoded JSON object.
    """
    url = BASE + path + ("?" + urlencode(params) if params else "")
    cache_key = f"openlibrary:json:{hashlib.sha256(url.encode('utf-8')).hexdigest()}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    with urlopen(Request(url, headers=HEADERS), timeout=15) as response:
        result = json.load(response)
    cache.set(cache_key, result, timeout=3600)
    return result


def normalise(value: Any) -> str:
    """
    Make text comparable across punctuation, case, and accents.

    Args:
        value: Text or a value convertible to text.

    Returns:
        Lowercase ASCII words separated by single spaces.
    """
    value = str(value or "").translate(str.maketrans({"ł": "l", "Ł": "L"}))
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", value).strip()


def same_book_result(result: dict[str, Any], title: str, author: str) -> bool:
    """
    Accept a search result with a close title and matching author.

    Args:
        result: Open Library search document.
        title: Catalogue title to compare.
        author: Catalogue author to compare.

    Returns:
        True when the result is likely the same book.
    """
    expected_title = normalise(title)
    raw_candidate_title = str(result.get("title") or "")
    candidate_title = normalise(raw_candidate_title)
    title_without_series = normalise(re.split(r"\s*[\(\[]", raw_candidate_title, maxsplit=1)[0])
    if not expected_title or max(
        SequenceMatcher(None, expected_title, candidate_title).ratio(),
        SequenceMatcher(None, expected_title, title_without_series).ratio(),
    ) < .88:
        return False
    if not author:
        return True
    expected_author = normalise(author)
    return any(SequenceMatcher(None, expected_author, normalise(name)).ratio() >= .82
               for name in result.get("author_name", []))


def isbn13(value: Any) -> str | None:
    """
    Validate an ISBN and convert ISBN-10 values to ISBN-13.

    Args:
        value: Raw ISBN value.

    Returns:
        A valid ISBN-13 or None.
    """
    digits = re.sub(r"[^0-9Xx]", "", str(value or ""))
    if len(digits) == 10:
        if not digits[:9].isdigit() or (not digits[-1].isdigit() and digits[-1].upper() != "X"):
            return None
        if sum((10 - i) * (10 if d.upper() == "X" else int(d)) for i, d in enumerate(digits)) % 11:
            return None
        core = "978" + digits[:9]
        digits = core + str((10 - sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(core)) % 10) % 10)
    if len(digits) != 13 or not digits.isdigit():
        return None
    return digits if sum(int(d) * (1 if i % 2 == 0 else 3) for i, d in enumerate(digits)) % 10 == 0 else None


def work_id(value: str | None) -> str:
    """
    Extract an Open Library identifier from a key or URL path.

    Args:
        value: Full key or identifier.

    Returns:
        The final path component.
    """
    return (value or "").rsplit("/", 1)[-1]


def edition_isbn(edition: dict[str, Any]) -> str | None:
    """
    Find the first valid ISBN-13 recorded for an edition.

    Args:
        edition: Open Library edition document.

    Returns:
        A valid ISBN-13 or None.
    """
    for value in edition.get("isbn_13", []) + edition.get("isbn_10", []):
        result = isbn13(value)
        if result:
            return result
    return None


def is_paperback(edition: dict[str, Any]) -> bool:
    """
    Accept only editions explicitly described as paperback.

    Args:
        edition: Open Library edition document.

    Returns:
        True for paperback, mass market, trade paperback, or softcover bindings.
    """
    description = normalise(edition.get("physical_format"))
    if any(name in description for name in ("hardcover", "hardback", "kindle", "ebook", "e book", "digital", "audio")):
        return False
    return any(name in description for name in ("paperback", "softcover", "soft cover", "softback"))


def edition_summary(edition: dict[str, Any]) -> EditionSummary:
    """
    Extract fields used in the edition picker.

    Args:
        edition: Open Library edition document.

    Returns:
        An edition summary object.
    """
    covers = edition.get("covers") or []
    edition_identifier = work_id(edition.get("key"))
    cover_url = f"https://covers.openlibrary.org/b/id/{covers[0]}-L.jpg?default=false" if covers else ""
    return EditionSummary(
        id=edition_identifier,
        title=edition.get("title", ""),
        isbn13=edition_isbn(edition),
        publisher=", ".join(edition.get("publishers") or [])[:120],
        published=edition.get("publish_date", ""),
        pages=edition.get("number_of_pages"),
        cover_url=cover_url,
        language=", ".join(work_id(x.get("key")) for x in edition.get("languages", [])),
        physical_format=edition.get("physical_format", ""),
    )


def work_editions(identifier: str, limit: int = 100) -> list[dict[str, Any]]:
    """
    Retrieve editions for one Open Library work.

    Args:
        identifier: Open Library work identifier.
        limit: Maximum number of editions returned.

    Returns:
        Edition documents from the API.
    """
    cache_key = f"openlibrary:work-editions:v2:{identifier}:{limit}"
    cached = cache.get(cache_key)
    if cached is not None:
        return cached
    editions = []
    requested_limit = max(0, limit)
    page_size = max(1, min(100, requested_limit))
    for offset in range(0, requested_limit, page_size):
        page = fetch(f"/works/{quote(identifier)}/editions.json",
                     {"limit": page_size, "offset": offset})
        entries = page.get("entries", [])
        editions.extend(entries)
        if len(entries) < page_size or offset + len(entries) >= page.get("size", requested_limit):
            break
    cache.set(cache_key, editions, timeout=3600)
    return editions


def search_paperback_editions(title: str, author: str, current_edition_id: str = "") -> list[EditionChoice]:
    """
    Merge paperback and reader-confirmable editions across matching works.

    Args:
        title: Title to find in Open Library.
        author: Author name used to reject unrelated works.
        current_edition_id: Current edition to keep when duplicate ISBNs occur.

    Returns:
        One choice per ISBN, with unlisted bindings requiring paperback confirmation.
    """
    search = fetch("/search.json", {"title": title, "author": author, "limit": 40,
                                    "fields": "key,title,author_name,edition_count"})
    works = [item for item in search.get("docs", []) if same_book_result(item, title, author)]
    choices: dict[str, EditionChoice] = {}
    seen_works: set[str] = set()
    for work in works:
        identifier = work_id(work.get("key"))
        if not identifier or identifier in seen_works:
            continue
        seen_works.add(identifier)
        try:
            editions = work_editions(identifier, limit=500)
        except (OSError, ValueError):
            continue
        for edition in editions:
            if edition.get("physical_format") and not is_paperback(edition):
                continue
            summary = edition_summary(edition)
            if not summary.isbn13:
                continue
            choice = EditionChoice(summary, identifier)
            existing = choices.get(summary.isbn13)
            priority = (summary.id == current_edition_id, bool(summary.cover_url), bool(summary.pages))
            old_priority = ((existing.summary.id == current_edition_id, bool(existing.summary.cover_url),
                             bool(existing.summary.pages)) if existing else (False, False, False))
            if priority > old_priority:
                choices[summary.isbn13] = choice
    return sorted(choices.values(), key=lambda choice: (choice.summary.id != current_edition_id,
                                                       not is_paperback({"physical_format": choice.summary.physical_format}),
                                                       choice.summary.language not in ("", "eng"),
                                                       not bool(choice.summary.cover_url),
                                                       choice.summary.title.casefold(),
                                                       choice.summary.published))


def work_details(identifier: str) -> dict[str, Any]:
    """
    Retrieve work metadata such as subjects.

    Args:
        identifier: Open Library work identifier.

    Returns:
        The work document.
    """
    return fetch(f"/works/{quote(identifier)}.json")


def work_first_publication_year(work: dict[str, Any]) -> int | None:
    """
    Extract the original publication year recorded on an Open Library work.

    Args:
        work: Open Library work document.

    Returns:
        First publication year, or None when the work has no usable date.
    """
    match = re.search(r"\b(?:1[5-9]|20)\d{2}\b", str(work.get("first_publish_date") or ""))
    return int(match.group()) if match else None


def author_details(identifier: str) -> AuthorSummary:
    """
    Retrieve biography details for one identified Open Library author.

    Args:
        identifier: Open Library author identifier or author key.

    Returns:
        A normalized author summary.
    """
    key = work_id(identifier)
    record = fetch(f"/authors/{quote(key)}.json")
    biography = record.get("bio") or ""
    if isinstance(biography, dict):
        biography = biography.get("value", "")
    photo_ids = record.get("photos", [])
    if not isinstance(photo_ids, list):
        photo_ids = []
    photo_id = next((photo for photo in photo_ids if isinstance(photo, int) and photo > 0), None)
    photo_url = f"https://covers.openlibrary.org/a/id/{photo_id}-L.jpg?default=false" if photo_id else ""
    return AuthorSummary(key, record.get("name", ""), str(biography),
                         record.get("birth_date", ""), record.get("death_date", ""),
                         record.get("wikipedia", ""), photo_url)


def find_author_summary(author_name: str) -> AuthorSummary | None:
    """
    Find an exact Open Library author profile and retrieve its structured data.

    Args:
        author_name: Catalogue author name to search for.

    Returns:
        Exact-name author summary, or None when the search has no safe match.
    """
    response = fetch("/search/authors.json", {"q": author_name, "limit": 10})
    target = normalise(author_name)
    candidates: list[dict[str, Any]] = []
    for result in response.get("docs", []):
        result_names = [result.get("name", ""), *result.get("alternate_names", [])]
        if target in {normalise(name) for name in result_names if name} and result.get("key"):
            candidates.append(result)
    if not candidates:
        return None
    best = max(candidates, key=lambda result: result.get("work_count", 0))
    summary = author_details(best["key"])
    return summary


def edition_details(identifier: str) -> dict[str, Any]:
    """
    Retrieve one edition document.

    Args:
        identifier: Open Library edition identifier.

    Returns:
        The edition document.
    """
    return fetch(f"/books/{quote(identifier)}.json")


def isbn_details(value: str) -> dict[str, Any]:
    """
    Retrieve the edition associated with an ISBN.

    Args:
        value: ISBN-10 or ISBN-13.

    Returns:
        The corresponding edition document.
    """
    identifier = isbn13(value)
    if identifier is None:
        raise ValueError("Enter a valid ISBN-10 or ISBN-13.")
    return fetch(f"/isbn/{quote(identifier)}.json")


def score_edition(row: dict[str, Any], work: dict[str, Any], edition: dict[str, Any]) -> float:
    """
    Rank an edition against the original reading export.

    Args:
        row: Source title, author, year, and page count.
        work: Search result for the parent work.
        edition: Candidate edition document.

    Returns:
        A numeric match score, or -1 for a clearly wrong work.
    """
    if not is_paperback(edition):
        return -1
    source_title = normalise(row["title"])
    source_author = normalise(row["author"])
    title = normalise(edition.get("title") or work.get("title"))
    work_title = normalise(work.get("title"))
    title_similarity = max(SequenceMatcher(None, source_title, title).ratio(), SequenceMatcher(None, source_title, work_title).ratio())
    authors = normalise(" ".join(work.get("author_name") or []))
    author_similarity = SequenceMatcher(None, source_author, authors).ratio()
    if source_author in authors or authors in source_author:
        author_similarity = 1
    if title_similarity < .77 or (authors and author_similarity < .55):
        return -1
    score = title_similarity * 60 + author_similarity * 35
    source_pages, candidate_pages = row.get("total_pages"), edition.get("number_of_pages")
    if source_pages and candidate_pages:
        difference = abs(int(source_pages) - int(candidate_pages))
        score += 30 if difference <= 2 else 23 if difference <= 10 else 10 if difference <= 30 else -min(difference / 10, 25)
    year = re.search(r"\d{4}", edition.get("publish_date", ""))
    if row.get("year_published") and year:
        difference = abs(int(row["year_published"]) - int(year.group()))
        score += 10 if difference == 0 else 5 if difference <= 2 else -min(difference, 10)
    if edition.get("languages") and not any(work_id(lang.get("key")) == "eng" for lang in edition["languages"]):
        score -= 20
    if edition_isbn(edition):
        score += 3
    return round(score, 2)


def find_best_edition(row: dict[str, Any], preferred_work_id: str | None = None) -> MatchResult:
    """
    Search several works and editions for the best source match.

    Args:
        row: One reading record from the original export.
        preferred_work_id: Previously identified work to inspect first.

    Returns:
        Best candidate and confidence score.
    """
    source_isbn = isbn13(row.get("isbn"))
    if source_isbn:
        try:
            edition = isbn_details(source_isbn)
            works = edition.get("works") or []
            if works:
                identifier = work_id(works[0]["key"])
                work = work_details(identifier)
                if is_paperback(edition) and score_edition(row, {**work, "author_name": [row["author"]]}, edition) >= 70:
                    return MatchResult(identifier, work, edition, 999)
        except Exception:
            pass
    if preferred_work_id:
        try:
            preferred_work = work_details(preferred_work_id)
            preferred_work["author_name"] = [row["author"]]
            preferred_candidates = [(score_edition(row, preferred_work, edition), edition)
                                    for edition in work_editions(preferred_work_id)]
            if preferred_candidates:
                preferred_score, preferred_edition = max(preferred_candidates, key=lambda item: item[0])
                if preferred_score >= 105:
                    return MatchResult(preferred_work_id, preferred_work, preferred_edition, preferred_score)
        except Exception:
            pass
    search = fetch("/search.json", {"title": row["title"], "author": row["author"], "limit": 5,
                                     "fields": "key,title,author_name,first_publish_year"})
    candidates = []
    for work in search.get("docs", [])[:4]:
        identifier = work_id(work.get("key"))
        if not identifier:
            continue
        try:
            editions = work_editions(identifier)
        except Exception:
            continue
        for edition in editions:
            score = score_edition(row, work, edition)
            if score > 0:
                candidates.append((score, identifier, work, edition))
    if not candidates:
        return MatchResult(None, None, None, 0)
    score, identifier, work, edition = max(candidates, key=lambda item: item[0])
    details = work_details(identifier)
    details["author_name"] = work.get("author_name", [])
    return MatchResult(identifier, details, edition, score)
