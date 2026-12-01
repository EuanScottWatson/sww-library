"""
Replace automatic ISBN matches with verified paperback editions.
"""

import json

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand
from django.db import transaction

from library.management.commands.import_pymongo_books import Command as ImportCommand
from library.models import Book, ReadingRecord
from library.openlibrary import EditionSummary, edition_isbn, edition_summary, is_paperback, score_edition, work_editions


@dataclass(frozen=True)
class PaperbackChoice:
    """
    Record the paperback decision for one catalogue book.

    Args:
        book_id: Catalogue book identifier.
        source_pages: Page count recorded in the original export.
        edition: Best verified paperback edition, if found.
        score: Matching score for that edition.
        status: Matched, unmatched, locked, or lookup error.

    Returns:
        An immutable decision to apply to the catalogue.
    """

    book_id: int
    source_pages: int | None
    edition: EditionSummary | None
    score: float
    status: str


class Command(BaseCommand):
    """
    Repair automatic ISBN choices while preserving manual editions.

    Args:
        source: Original PyMongo text export.

    Returns:
        A paperback match report and updated catalogue metadata.
    """

    help = "Keep only verified paperback ISBNs and restore source page counts."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register the original export path.

        Args:
            parser: Django command argument parser.

        Returns:
            The parser with a source path argument.
        """
        parser.add_argument("source", type=Path)
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Compare each source book to paperback editions of its known work.

        Args:
            args: Unused positional command arguments.
            options: Parsed path to the original export.

        Returns:
            A command output summary and JSON report.
        """
        source_rows = ImportCommand().read_source(options["source"])
        records = {record.source_book_num: record for record in ReadingRecord.objects.select_related("book").filter(
            source_book_num__in=[row["book_num"] for row in source_rows]
        )}
        used_isbns = set(Book.objects.filter(edition_locked=True).exclude(isbn13__isnull=True).values_list("isbn13", flat=True))
        choices: dict[int, PaperbackChoice] = {}
        for row in source_rows:
            record = records.get(row["book_num"])
            if record is None or record.book_id in choices:
                continue
            book = record.book
            source_pages = row.get("total_pages") or None
            if book.edition_locked or book.goodreads_book_id:
                reason = "manual-edition" if book.edition_locked else "goodreads-edition"
                choices[book.id] = PaperbackChoice(book.id, source_pages, None, 0, reason)
                continue
            if not book.openlibrary_work_id:
                choices[book.id] = PaperbackChoice(book.id, source_pages, None, 0, "no-work")
                continue
            try:
                work = {"title": row["title"], "author_name": [row["author"]]}
                candidates = sorted(((score_edition(row, work, edition), edition_summary(edition))
                                     for edition in work_editions(book.openlibrary_work_id, limit=200)
                                     if is_paperback(edition) and edition_isbn(edition)),
                                    key=lambda item: item[0], reverse=True)
                selected = next(((score, summary) for score, summary in candidates
                                 if score >= 105 and summary.isbn13 and summary.isbn13 not in used_isbns), None)
                if selected:
                    score, summary = selected
                    used_isbns.add(summary.isbn13)
                    choices[book.id] = PaperbackChoice(book.id, source_pages, summary, score, "paperback")
                else:
                    choices[book.id] = PaperbackChoice(book.id, source_pages, None, 0, "no-paperback-match")
            except Exception as exc:
                choices[book.id] = PaperbackChoice(book.id, source_pages, None, 0, f"lookup-error: {exc}")
            self.stdout.write(f"{len(choices)}: {row['title']} — {choices[book.id].status}")

        with transaction.atomic():
            checked_ids = [choice.book_id for choice in choices.values()
                           if choice.status == "paperback"]
            Book.objects.filter(pk__in=checked_ids).update(isbn13=None)
            for choice in choices.values():
                book = Book.objects.get(pk=choice.book_id)
                changed = []
                if choice.source_pages is not None:
                    book.page_count = choice.source_pages
                    changed.append("page_count")
                if choice.status == "paperback":
                    book.isbn13 = choice.edition.isbn13 if choice.edition else None
                    book.openlibrary_edition_id = choice.edition.id if choice.edition else ""
                    book.publisher = choice.edition.publisher if choice.edition else ""
                    changed.extend(("isbn13", "openlibrary_edition_id", "publisher"))
                    if not book.cover_locked:
                        book.cover_url = choice.edition.cover_url if choice.edition else ""
                        changed.append("cover_url")
                if changed:
                    book.save(update_fields=changed)

        report = [{"book_id": choice.book_id, "status": choice.status, "isbn13": choice.edition.isbn13 if choice.edition else None,
                   "source_pages": choice.source_pages, "score": choice.score} for choice in choices.values()]
        Path("data/paperback-reconcile-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        matched = sum(choice.status == "paperback" for choice in choices.values())
        return f"Checked {len(choices):,} books; {matched:,} verified paperbacks. See data/paperback-reconcile-report.json"
