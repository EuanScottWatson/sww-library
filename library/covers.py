"""
Find missing covers through verified book metadata providers.
"""

import json
import hashlib
import os
import re
import struct
import time

from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from django.core.cache import cache

from .openlibrary import fetch, isbn13, normalise, same_book_result, work_id


def image_dimensions(data: bytes) -> tuple[int, int] | None:
    """
    Read image dimensions from common cover image headers.

    Args:
        data: Image bytes whose header is available.

    Returns:
        Width and height for JPEG, PNG, or GIF data, otherwise None.
    """
    if data.startswith(b"\x89PNG\r\n\x1a\n") and len(data) >= 24:
        return struct.unpack(">II", data[16:24])
    if data[:3] == b"GIF" and len(data) >= 10:
        return struct.unpack("<HH", data[6:10])
    if not data.startswith(b"\xff\xd8"):
        return None
    position = 2
    frame_markers = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
    while position + 4 < len(data):
        if data[position] != 0xFF:
            position += 1
            continue
        while position < len(data) and data[position] == 0xFF:
            position += 1
        if position >= len(data):
            break
        marker = data[position]
        position += 1
        if marker in {0xD8, 0xD9, 0x01} or 0xD0 <= marker <= 0xD7:
            continue
        if position + 2 > len(data):
            break
        segment_size = struct.unpack(">H", data[position:position + 2])[0]
        if marker in frame_markers and position + 7 <= len(data):
            height, width = struct.unpack(">HH", data[position + 3:position + 7])
            return width, height
        if segment_size < 2:
            break
        position += segment_size
    return None


def remote_image_dimensions(image_url: str) -> tuple[int, int] | None:
    """
    Download a cover file and read its pixel dimensions.

    Args:
        image_url: Remote cover image URL to inspect.

    Returns:
        Width and height for a supported image, otherwise None.
    """
    if not image_url:
        return None
    try:
        request = Request(image_url, headers={"User-Agent": "SWW-Library/0.3"})
        with urlopen(request, timeout=15) as response:
            size = int(response.headers.get("Content-Length") or 0)
            if size > 12_000_000:
                return None
            return image_dimensions(response.read(12_000_001))
    except (HTTPError, URLError, OSError, ValueError):
        return None


def high_resolution_cover_url(image_url: str) -> str:
    """
    Accept a cover URL only when its image meets the catalogue size floor.

    Args:
        image_url: Remote cover image URL to inspect.

    Returns:
        The original URL when it resolves to at least 700 by 1,050 pixels.
    """
    dimensions = remote_image_dimensions(image_url)
    if dimensions and dimensions[0] >= 700 and dimensions[1] >= 1_050:
        return image_url
    return ""


def is_supported_cover_url(image_url: str) -> bool:
    """
    Check that a chosen cover URL belongs to a supported image provider.

    Args:
        image_url: Cover URL submitted by the browser.

    Returns:
        True for a verified local cover or an HTTPS provider cover path.
    """
    if image_url == "/static/covers/9781783291182-hard-case-crime.jpg":
        return True
    parsed = urlsplit(image_url)
    if parsed.scheme != "https":
        return False
    if parsed.netloc == "covers.openlibrary.org":
        return bool(re.fullmatch(r"/b/(?:id|olid|isbn)/[A-Za-z0-9-]+-L\.jpg", parsed.path))
    if parsed.netloc == "dam.bibliolive.com":
        return parsed.path == "/macmillanaus/getimage.aspx"
    if parsed.netloc == "images-na.ssl-images-amazon.com":
        return bool(re.fullmatch(r"/images/P/[0-9X]{10}\.01\.L\.jpg", parsed.path))
    if parsed.netloc in {"m.media-amazon.com", "images-eu.ssl-images-amazon.com"}:
        return parsed.path.startswith("/images/")
    if parsed.netloc == "pictures.abebooks.com":
        return parsed.path.startswith("/isbn/")
    return parsed.netloc == "books.google.com" and parsed.path == "/books/content"


@dataclass(frozen=True)
class CoverMatch:
    """
    Describe a cover selected from a matching Open Library work.

    Args:
        url: Large cover image URL.
        source: Provider that supplied the image.
        work_id: Work that supplied the cover.

    Returns:
        An immutable cover match.
    """

    url: str
    source: str
    work_id: str = ""


@dataclass(frozen=True)
class GoogleBookCandidate:
    """
    Hold the cover and identifiers from a Google Books volume.

    Args:
        url: Best image link returned for the volume.
        image_size: Rank of the returned image size.
        title: Volume title.
        authors: Volume author names.
        isbns: ISBN-13 identifiers on the volume.
        volume_id: Google Books volume identifier.
        description: Description provided by Google Books.
        categories: Subject categories provided by Google Books.
        publisher: Publisher shown for the volume.
        published_date: Publication date shown for the volume.
        verified_paperback_isbn: Paperback ISBN connecting the volume to an edition.
        paperback_confirmation_required: Whether the user must confirm an unlisted binding.
        page_count: Total page count supplied by Google Books, when available.

    Returns:
        An immutable candidate cover with matching fields.
    """

    url: str
    image_size: int
    title: str
    authors: tuple[str, ...]
    isbns: tuple[str, ...]
    volume_id: str = ""
    description: str = ""
    categories: tuple[str, ...] = ()
    publisher: str = ""
    published_date: str = ""
    verified_paperback_isbn: str = ""
    paperback_confirmation_required: bool = False
    page_count: int | None = None


def abbreviated_title_prefix(title: str) -> str:
    """
    Recover a searchable title prefix from an export abbreviation.

    Args:
        title: Catalogue title that may end with capital initials.

    Returns:
        The unabbreviated prefix, or an empty string for complete titles.
    """
    if ":" in title:
        prefix, suffix = title.rsplit(":", 1)
        if suffix.strip().isupper() and len(suffix.strip()) >= 6:
            return prefix.strip()
    words = title.split()
    if len(words) > 2 and words[-1].isupper() and len(words[-1]) >= 6:
        return " ".join(words[:-1])
    return ""


def author_matches(author: str, candidates: tuple[str, ...]) -> bool:
    """
    Match an author even when a middle name is present in one source.

    Args:
        author: Catalogue author name.
        candidates: Author names returned by Google Books.

    Returns:
        True when a candidate shares a close name or first and last names.
    """
    expected = normalise(author)
    expected_names = expected.split()
    for candidate in candidates:
        found = normalise(candidate)
        found_names = found.split()
        if SequenceMatcher(None, expected, found).ratio() >= .82:
            return True
        if len(expected_names) >= 2 and len(found_names) >= 2:
            if expected_names[0] == found_names[0] and expected_names[-1] == found_names[-1]:
                return True
    return False


@dataclass(frozen=True)
class GoogleBooksCovers:
    """
    Search public Google Books volumes using the configured API key.

    Args:
        api_key: Google Books API key.

    Returns:
        A cover finder that checks ISBN or title and author before selecting.
    """

    api_key: str

    @classmethod
    def from_config(cls) -> "GoogleBooksCovers":
        """
        Load the API key from the environment or local data file.

        Args:
            No parameters.

        Returns:
            A configured Google Books cover finder.
        """
        key_file = Path(__file__).resolve().parent.parent / "data" / "google_books_api_key"
        api_key = os.getenv("GOOGLE_BOOKS_API_KEY") or (key_file.read_text().strip() if key_file.exists() else "")
        if not api_key:
            raise ValueError("Google Books API key is not configured.")
        return cls(api_key)

    def search(self, title: str) -> list[dict[str, Any]]:
        """
        Retrieve Google Books volumes for a title with limited retries.

        Args:
            title: Catalogue title to search.

        Returns:
            Volume documents returned by Google Books.
        """
        search_hash = hashlib.sha256(title.casefold().strip().encode("utf-8")).hexdigest()
        cache_key = f"google-books:search:{search_hash}"
        cached = cache.get(cache_key)
        if cached is not None:
            return cached
        url = "https://www.googleapis.com/books/v1/volumes?" + urlencode({
            "q": title, "maxResults": 40, "printType": "books", "key": self.api_key,
        })
        request = Request(url, headers={"User-Agent": "SWW-Library/0.3"})
        for attempt in range(3):
            try:
                with urlopen(request, timeout=15) as response:
                    items = json.load(response).get("items", [])
                    cache.set(cache_key, items, timeout=3600)
                    return items
            except HTTPError as exc:
                if exc.code in (429, 503) and attempt < 2:
                    time.sleep(attempt * 2 + 1)
                    continue
                raise OSError(f"Google Books returned HTTP {exc.code}.") from exc
            except URLError as exc:
                raise OSError("Google Books could not be reached.") from exc
        return []

    def large_candidate_url(self, image_url: str) -> str:
        """
        Request Google's largest image variant without fetching it server-side.

        Args:
            image_url: Image link advertised for a Google Books volume.

        Returns:
            HTTPS image URL with Google's largest zoom option requested.
        """
        secure_url = image_url.replace("http://", "https://", 1)
        if "books.google.com/books/content" not in secure_url:
            return secure_url
        if re.search(r"[?&]zoom=\d+", secure_url):
            return re.sub(r"([?&]zoom=)\d+", r"\g<1>4", secure_url, count=1)
        separator = "&" if "?" in secure_url else "?"
        return f"{secure_url}{separator}zoom=4"

    def candidate(self, volume: dict[str, Any]) -> GoogleBookCandidate | None:
        """
        Extract image, page, and identifier fields from a Google Books volume.

        Args:
            volume: Google Books volume document.

        Returns:
            Candidate metadata, or None when there is no cover link.
        """
        info = volume.get("volumeInfo") or {}
        links = info.get("imageLinks") or {}
        sizes = ("extraLarge", "large", "medium", "small", "thumbnail", "smallThumbnail")
        found = next(((len(sizes) - index, links[size]) for index, size in enumerate(sizes) if links.get(size)), None)
        image_url, image_size = (found[1], found[0]) if found else ("", 0)
        identifiers = tuple(value for item in info.get("industryIdentifiers", [])
                            if (value := isbn13(item.get("identifier"))))
        return GoogleBookCandidate(
            image_url.replace("http://", "https://", 1), image_size, info.get("title", ""),
            tuple(info.get("authors") or []), identifiers, volume.get("id", ""),
            info.get("description", ""), tuple(info.get("categories") or []),
            info.get("publisher", ""), info.get("publishedDate", ""),
            page_count=info.get("pageCount"),
        )

    def largest_available_url(self, image_url: str) -> str:
        """
        Use Google's larger cover variant when the returned thumbnail has one.

        Args:
            image_url: Best image URL advertised by the Books API.

        Returns:
            A reachable larger variant, or the original image URL.
        """
        if "books.google.com/books/content" not in image_url:
            return image_url
        candidates = []
        for zoom in (4, 0, 3):
            enlarged = re.sub(r"zoom=\d+", f"zoom={zoom}", image_url, count=1)
            if enlarged not in candidates:
                candidates.append(enlarged)
        if image_url not in candidates:
            candidates.append(image_url)
        for candidate_url in candidates:
            try:
                if high_resolution_cover_url(candidate_url):
                    return candidate_url
            except (HTTPError, URLError, OSError, ValueError):
                continue
        return ""

    def fetch_volume(self, volume_id: str) -> GoogleBookCandidate | None:
        """
        Fetch a selected Google Books volume before accepting its metadata.

        Args:
            volume_id: Google Books volume identifier from the result list.

        Returns:
            Selected candidate metadata, or None when no cover is available.
        """
        url = f"https://www.googleapis.com/books/v1/volumes/{volume_id}?" + urlencode({"key": self.api_key})
        request = Request(url, headers={"User-Agent": "SWW-Library/0.3"})
        try:
            with urlopen(request, timeout=15) as response:
                return self.candidate(json.load(response))
        except HTTPError as exc:
            raise OSError(f"Google Books returned HTTP {exc.code}.") from exc
        except URLError as exc:
            raise OSError("Google Books could not be reached.") from exc

    def find_isbn(self, identifier: str) -> GoogleBookCandidate | None:
        """
        Find a Google Books volume that lists the supplied ISBN exactly.

        Args:
            identifier: Validated ISBN-13 from the reader's paperback.

        Returns:
            The best exact ISBN volume, or None when Google has no matching record.
        """
        matches = [
            candidate
            for volume in self.search(f"isbn:{identifier}")
            if (candidate := self.candidate(volume)) is not None and identifier in candidate.isbns
        ]
        return max(matches, key=lambda candidate: candidate.image_size, default=None)

    def find_candidates(self, title: str, author: str, isbn: str | None = None) -> list[GoogleBookCandidate]:
        """
        Find likely Google Books matches for a user to inspect.

        Args:
            title: Catalogue title to compare.
            author: Catalogue author to compare.
            isbn: Existing catalogue ISBN, when known.

        Returns:
            Up to 40 title and author matches, with exact ISBN matches first.
        """
        expected_isbn = isbn13(isbn) if isbn else None
        prefix = abbreviated_title_prefix(title)
        queries = [f"isbn:{expected_isbn}"] if expected_isbn else []
        queries.append(f"{prefix or title} {author}".strip())
        if not expected_isbn:
            queries.append(title)
        ranked: dict[str, tuple[int, float, GoogleBookCandidate]] = {}
        for query in dict.fromkeys(queries):
            for volume in self.search(query):
                candidate = self.candidate(volume)
                if candidate is None or (author and not author_matches(author, candidate.authors)):
                    continue
                similarity = SequenceMatcher(None, normalise(title), normalise(candidate.title)).ratio()
                prefix_match = bool(prefix and normalise(candidate.title).startswith(normalise(prefix)))
                if similarity < .72 and not prefix_match:
                    continue
                exact = int(bool(expected_isbn and expected_isbn in candidate.isbns))
                ranked[candidate.volume_id] = max(ranked.get(candidate.volume_id, (0, 0.0, candidate)),
                                                   (exact, similarity, candidate), key=lambda item: item[:2])
        ordered = sorted(ranked.values(), key=lambda item: (item[0], item[1], item[2].image_size), reverse=True)
        return [candidate for _, _, candidate in ordered[:40]]

    def find_cover(self, title: str, author: str, isbn: str | None = None,
                   strict_isbn: bool = False) -> CoverMatch | None:
        """
        Select a Google cover only for a reliable ISBN or title-author match.

        Args:
            title: Catalogue book title.
            author: Primary catalogue author.
            isbn: Exact catalogue ISBN-13 when one is recorded.
            strict_isbn: Require Google Books to list that exact ISBN.

        Returns:
            Matching cover URL or None when results cannot be trusted.
        """
        expected_isbn = isbn13(isbn) if isbn else None
        if strict_isbn and not expected_isbn:
            return None
        prefix = abbreviated_title_prefix(title)
        queries = [f"isbn:{expected_isbn}"] if expected_isbn else []
        if not strict_isbn:
            queries.extend((f"{prefix or title} {author}".strip(), title))
        for query in queries:
            matches = []
            for volume in self.search(query):
                candidate = self.candidate(volume)
                if candidate is None:
                    continue
                title_similarity = SequenceMatcher(None, normalise(title), normalise(candidate.title)).ratio()
                title_match = title_similarity >= .82 or bool(prefix and
                    normalise(candidate.title).startswith(normalise(prefix)))
                exact_isbn_match = bool(expected_isbn and expected_isbn in candidate.isbns)
                acceptable = (title_match and (not author or author_matches(author, candidate.authors))
                              and (not strict_isbn or exact_isbn_match))
                if acceptable:
                    matches.append((int(exact_isbn_match), title_similarity * 100 + candidate.image_size,
                                    candidate))
            if matches:
                for _, _, selected in sorted(matches, key=lambda item: (item[0], item[1]), reverse=True):
                    image_url = self.largest_available_url(selected.url)
                    if image_url:
                        return CoverMatch(image_url, "google_books")
        return None


def find_work_cover(title: str, author: str, preferred_work_id: str = "") -> CoverMatch | None:
    """
    Find a large cover for a matching work without changing edition data.

    Args:
        title: Book title in the catalogue.
        author: Primary author name.
        preferred_work_id: Existing work identifier to favour when it has a cover.

    Returns:
        The best matching cover, or None if no reliable image is available.
    """
    search = fetch("/search.json", {"title": title, "author": author, "limit": 20,
                                    "fields": "key,title,author_name,cover_i,edition_count"})
    matches = [result for result in search.get("docs", [])
               if result.get("cover_i") and same_book_result(result, title, author)]
    if not matches:
        return None
    matches.sort(key=lambda result: (work_id(result.get("key")) != preferred_work_id,
                                     -(result.get("edition_count") or 0)))
    selected = matches[0]
    image_url = high_resolution_cover_url(
        f"https://covers.openlibrary.org/b/id/{selected['cover_i']}-L.jpg?default=false"
    )
    if not image_url:
        return None
    return CoverMatch(image_url, "openlibrary_work", work_id(selected.get("key")))
