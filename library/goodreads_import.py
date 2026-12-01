"""
Reconcile a Goodreads library export with the household catalogue.
"""

import csv
import json
import re
import unicodedata

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from django.contrib.auth.models import User
from django.db import transaction

from .author_registry import AuthorRegistry
from .models import Book, ReadingRecord, Shelf
from .services.catalogue import CatalogueMetadata


STATUS_SHELVES = {"read", "to-read", "currently-reading", "did-not-finish"}
AUTHOR_ALIASES = {
    "johnlange": "michaelcrichton",
    "richardbachman": "stephenking",
    "jefferyhudson": "michaelcrichton",
    "leinadzeraus": "danielsuarez",
}
TITLE_ALIASES = {
    "wewishtoinformyouthattomorrowwewillbekilledwithourfamilies": "wewishtoinformyouttwwbkwof",
    "thepowerofgeographytenmapsthatrevealthefutureofourworld": "thepowerofgeographytmtrtfoow",
    "humansabriefhistoryofhowwefckeditallup": "humansabhohwfiau",
    "truthabriefhistoryoftotalbullsht": "truthabhotb",
    "thelonelyskier": "theloneyskier",
    "lordarthursavilescrime": "lordarthursavillescrimeandotherstories",
    "intheheartofthesea": "intotheheartofthesea",
}


def compact(value: str) -> str:
    """
    Normalise book and author text for local catalogue matching.

    Args:
        value: Title or author name from a catalogue or export.

    Returns:
        Lowercase ASCII letters and digits without punctuation.
    """
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", "", plain.casefold())


def isbn_value(value: str) -> str:
    """
    Read an ISBN from Goodreads' spreadsheet-safe CSV cell.

    Args:
        value: CSV ISBN or ISBN-13 cell, possibly wrapped in ="...".

    Returns:
        A checksum-valid ISBN-13 or an empty string.
    """
    digits = re.sub(r"\D", "", value)
    if len(digits) != 13 or sum(int(digit) * (1 if index % 2 == 0 else 3)
                                    for index, digit in enumerate(digits)) % 10:
        return ""
    return digits


def csv_date(value: str) -> date | None:
    """
    Read a Goodreads calendar date or session timestamp.

    Args:
        value: YYYY/MM/DD, YYYY-MM-DD, or month-only YYYY-MM source date.

    Returns:
        Calendar date, or None for an absent value.
    """
    match = re.match(r"^(\d{4})[-/](\d{2})[-/](\d{2})", value)
    if match:
        return date(*(int(part) for part in match.groups()))
    month = re.fullmatch(r"(\d{4})[-/](\d{2})", value.strip())
    return date(int(month.group(1)), int(month.group(2)), 1) if month else None


def positive_int(value: str) -> int | None:
    """
    Parse a positive Goodreads count or publication year.

    Args:
        value: CSV numeric cell.

    Returns:
        Positive integer, or None when the cell has no usable count.
    """
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


@dataclass(frozen=True)
class GoodreadsBook:
    """
    Hold the export fields needed for catalogue and reading reconciliation.

    Args:
        source_id: Stable Goodreads book identifier.
        title: Exported title.
        author: Primary author name.
        isbn13: Valid ISBN-13 when supplied.
        pages: Goodreads page count for newly added books.
        published_year: Original publication year when known.
        publisher: Edition publisher supplied by Goodreads.
        finished_on: Date Read from the CSV.
        status: Reading state from the exclusive shelf.
        rating: Goodreads rating out of five, with zero meaning unrated.
        read_count: Number of finished reads in Goodreads.
        shelves: Custom shelf names for this account.

    Returns:
        Immutable, validated source fields for one Goodreads row.
    """

    source_id: str
    title: str
    author: str
    isbn13: str
    pages: int | None
    published_year: int | None
    publisher: str
    finished_on: date | None
    status: str
    rating: int | None
    read_count: int
    shelves: tuple[str, ...]

    @classmethod
    def from_csv(cls, row: dict[str, str]) -> "GoodreadsBook":
        """
        Convert one Goodreads CSV dictionary into a validated source book.

        Args:
            row: One row from DictReader.

        Returns:
            Source book with normalised ISBN, dates, status, and shelves.
        """
        status = {
            "read": ReadingRecord.Status.READ,
            "currently-reading": ReadingRecord.Status.READING,
            "did-not-finish": ReadingRecord.Status.DNF,
        }.get(row["Exclusive Shelf"], ReadingRecord.Status.WANT)
        rating = int(float(row["My Rating"])) if row["My Rating"].strip() else 0
        names = tuple(dict.fromkeys(name.strip() for name in row["Bookshelves"].split(",")
                                        if name.strip() and name.strip() not in STATUS_SHELVES))
        return cls(
            source_id=row["Book Id"].strip(), title=row["Title"].strip(),
            author=row["Author"].strip(), isbn13=isbn_value(row["ISBN13"]),
            pages=positive_int(row["Number of Pages"]),
            published_year=positive_int(row["Original Publication Year"]),
            publisher=row["Publisher"].strip()[:120],
            finished_on=csv_date(row["Date Read"]), status=status,
            rating=rating * 2 if rating else None,
            read_count=positive_int(row["Read Count"]) or 0, shelves=names,
        )


@dataclass(frozen=True)
class ReadingSession:
    """
    Hold exact dates for one Goodreads reading session.

    Args:
        started_on: Date the reading session began.
        finished_on: Date the reading session ended, if supplied.

    Returns:
        A pair of source dates for one read.
    """

    started_on: date | None
    finished_on: date | None


class GoodreadsImporter:
    """
    Match books, retain chosen covers and page counts, and import reading data.

    Args:
        user: Reader whose Goodreads export is being imported.
        rows: Parsed Goodreads library rows.
        sessions: Reading sessions indexed by normalised title.

    Returns:
        An importer that can preview or apply a repeatable update.
    """

    def __init__(self, user: User, rows: list[GoodreadsBook],
                 sessions: dict[str, list[ReadingSession]]):
        """
        Prepare catalogue indexes for matching without modifying records.

        Args:
            user: Reader who owns these books and shelves.
            rows: Validated CSV book rows.
            sessions: Reading sessions keyed by compact title.

        Returns:
            The initialised importer.
        """
        self.user = user
        self.rows = rows
        self.sessions = sessions
        self.authors = AuthorRegistry()
        self.books = list(Book.objects.prefetch_related("authors"))
        self.by_goodreads_id = {book.goodreads_book_id: book for book in self.books if book.goodreads_book_id}
        self.by_isbn = {book.isbn13: book for book in self.books if book.isbn13}
        self.matched_ids: set[int] = set()

    def match(self, row: GoodreadsBook) -> tuple[Book | None, str]:
        """
        Resolve a CSV row to one existing book without reusing another match.

        Args:
            row: Goodreads book being reconciled.

        Returns:
            Existing book and match reason, or None and a new-book reason.
        """
        direct = self.by_goodreads_id.get(row.source_id)
        if direct:
            return direct, "goodreads-id"
        if row.isbn13 and row.isbn13 in self.by_isbn:
            direct = self.by_isbn[row.isbn13]
            if direct.id not in self.matched_ids:
                return direct, "isbn"
        title = compact(row.title)
        alias = next((replacement for source, replacement in TITLE_ALIASES.items()
                      if title.startswith(source)), title)
        without_series = compact(re.sub(r"\([^)]*(?:#\d+|collection|classics)[^)]*\)", "", row.title,
                                        flags=re.IGNORECASE))
        candidates: list[tuple[float, Book]] = []
        for book in self.books:
            if book.id in self.matched_ids:
                continue
            name = compact(book.title)
            source_author = AUTHOR_ALIASES.get(compact(row.author), compact(row.author))
            same_author = any(
                compact(author.name) == source_author
                or SequenceMatcher(None, compact(author.name), source_author).ratio() >= 0.82
                for author in book.authors.all()
            )
            exact = name in {title, alias, without_series}
            contained = len(name) >= 5 and (name in title or name in without_series or title in name)
            similarity = SequenceMatcher(None, title, name).ratio()
            numbered_title = name.isdigit() and title.startswith(name) and same_author
            if exact and same_author:
                score = 1.1
            elif numbered_title:
                score = 1.05
            elif contained and same_author:
                score = 0.87 + min(len(name), len(title)) / max(len(name), len(title)) * 0.1
            elif same_author and similarity >= 0.84:
                score = similarity
            else:
                continue
            candidates.append((score, book))
        candidates.sort(key=lambda pair: pair[0], reverse=True)
        if candidates and (len(candidates) == 1 or candidates[0][0] - candidates[1][0] >= 0.05):
            return candidates[0][1], "title-author" if candidates[0][0] >= 1.0 else "title"
        return None, "new-or-ambiguous" if candidates else "new"

    def dates_for(self, row: GoodreadsBook) -> list[ReadingSession]:
        """
        Pick Goodreads sessions and use Date Read where a finish is absent.

        Args:
            row: Source book with a Date Read and read count.

        Returns:
            Chronological reading events, including a missing-date fallback.
        """
        sessions = sorted(self.sessions.get(compact(row.title), []),
                          key=lambda item: (item.finished_on or date.max, item.started_on or date.max))
        if row.status == ReadingRecord.Status.READ:
            completed = [session for session in sessions if session.finished_on]
            if not completed:
                completed = [ReadingSession(None, row.finished_on)]
            while len(completed) < row.read_count:
                completed.insert(0, ReadingSession(None, None))
            return completed
        if row.status in {ReadingRecord.Status.READING, ReadingRecord.Status.DNF}:
            return [sessions[-1]] if sessions else [ReadingSession(None, None)]
        return [ReadingSession(None, None)]

    def apply(self, dry_run: bool = False) -> list[dict[str, str | int]]:
        """
        Reconcile all rows and optionally save books, reads, and shelves.

        Args:
            dry_run: When true, only inspect matches and return a report.

        Returns:
            One match decision per Goodreads CSV row.
        """
        report: list[dict[str, str | int]] = []
        with transaction.atomic():
            for row in self.rows:
                book, reason = self.match(row)
                if book and book.id:
                    self.matched_ids.add(book.id)
                report.append({"goodreads_id": row.source_id, "title": row.title,
                               "book_id": book.id if book else 0, "match": reason})
                if dry_run:
                    continue
                if book is None:
                    book = Book.objects.create(
                        title=row.title, goodreads_book_id=row.source_id,
                        isbn13=row.isbn13 or None, page_count=row.pages,
                        published_year=row.published_year, publisher=row.publisher,
                    )
                    book.authors.add(self.authors.get_or_create(row.author))
                    CatalogueMetadata.mark(book, ["title", "author_names", "isbn13", "page_count", "published_year", "publisher"], "Goodreads import", locked=True)
                    book.save(update_fields=["metadata_state"])
                    self.books.append(book)
                    if row.isbn13:
                        self.by_isbn[row.isbn13] = book
                else:
                    changed = []
                    if not book.goodreads_book_id:
                        book.goodreads_book_id = row.source_id
                        changed.append("goodreads_book_id")
                    if row.isbn13 and not CatalogueMetadata.is_locked(book, "isbn13") and row.isbn13 != book.isbn13:
                        if row.isbn13 not in self.by_isbn or self.by_isbn[row.isbn13].id == book.id:
                            self.by_isbn.pop(book.isbn13, None)
                            book.isbn13 = row.isbn13
                            self.by_isbn[row.isbn13] = book
                            changed.append("isbn13")
                    if changed:
                        CatalogueMetadata.mark(book, changed, "Goodreads import", locked=True)
                        book.save(update_fields=[*changed, "metadata_state"])
                for name in row.shelves:
                    shelf, _ = Shelf.objects.get_or_create(user=self.user, name=name)
                    shelf.books.add(book)
                existing = list(ReadingRecord.objects.filter(user=self.user, book=book).order_by("finished_on", "id"))
                for index, session in enumerate(self.dates_for(row)):
                    record = existing[index] if index < len(existing) else ReadingRecord(user=self.user, book=book)
                    record.status = row.status
                    record.started_on = session.started_on
                    record.finished_on = session.finished_on
                    if record.rating is None:
                        record.rating = row.rating
                    record.save()
                self.matched_ids.add(book.id)
            if dry_run:
                transaction.set_rollback(True)
        return report


def read_csv(path: Path) -> list[GoodreadsBook]:
    """
    Parse Goodreads' CSV export as validated source books.

    Args:
        path: Goodreads library export path.

    Returns:
        Parsed book rows in export order.
    """
    with path.open(newline="", encoding="utf-8-sig") as source:
        return [GoodreadsBook.from_csv(row) for row in csv.DictReader(source)]


def read_sessions(path: Path) -> dict[str, list[ReadingSession]]:
    """
    Index Goodreads reading sessions by their book title.

    Args:
        path: JSON reading sessions file from the account export.

    Returns:
        Sessions grouped under compact book titles.
    """
    sessions: dict[str, list[ReadingSession]] = defaultdict(list)
    for row in json.loads(path.read_text(encoding="utf-8")):
        if "book" in row:
            sessions[compact(row["book"])].append(
                ReadingSession(csv_date(row["started_at"]), csv_date(row["ended_at"]))
            )
    return sessions
