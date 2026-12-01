"""
Fill empty book descriptions and high-resolution covers.
"""

import json

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand

from library.covers import GoogleBookCandidate, GoogleBooksCovers
from library.metadata import clean_provider_description
from library.models import Book
from library.services.catalogue import CatalogueMetadata


@dataclass(frozen=True)
class MetadataEnrichment:
    """
    Summarize provider fields found for one catalogue book.

    Args:
        book_id: Local book record identifier.
        title: Catalogue title used for the lookup.
        fields: Names of fields filled from the chosen volume.
        error: Provider failure, when one occurred.

    Returns:
        An immutable enrichment result for the report.
    """

    book_id: int
    title: str
    fields: tuple[str, ...]
    error: str = ""


class Command(BaseCommand):
    """
    Fill missing metadata without changing identifiers or reading data.

    Args:
        No construction parameters.

    Returns:
        A command that updates empty metadata fields and writes a report.
    """

    help = "Fill missing book descriptions, covers, and publisher details from Google Books."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register the optional maximum number of books to process.

        Args:
            parser: Django management command argument parser.

        Returns:
            The parser configured with the limit argument.
        """
        parser.add_argument("--limit", type=int)
        return parser

    def apply_candidate(self, book: Book, candidate: GoogleBookCandidate, provider: GoogleBooksCovers) -> tuple[str, ...]:
        """
        Fill only missing book fields from a verified title-author match.

        Args:
            book: Catalogue record being enriched.
            candidate: Google Books candidate matching its title and author.
            provider: Configured Google Books provider used to validate image size.

        Returns:
            Names of the book fields updated by this candidate.
        """
        fields = []
        if not CatalogueMetadata.is_locked(book, "synopsis") and not book.synopsis and candidate.description:
            book.synopsis = clean_provider_description(candidate.description)
            fields.append("synopsis")
        if not CatalogueMetadata.is_locked(book, "publisher") and not book.publisher and candidate.publisher:
            book.publisher = candidate.publisher[:120]
            fields.append("publisher")
        if not CatalogueMetadata.is_locked(book, "cover_url") and not book.cover_url and book.isbn13 and book.isbn13 in candidate.isbns:
            cover_url = provider.largest_available_url(candidate.url)
            if cover_url:
                book.cover_url = cover_url
                fields.append("cover_url")
        if fields:
            CatalogueMetadata.mark(book, fields, "Google Books · enrichment")
            book.save(update_fields=[*fields, "metadata_state"])
        return tuple(fields)

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Enrich missing fields and write a report of matched and empty results.

        Args:
            args: Unused positional command arguments.
            options: Optional maximum number of catalogue books to process.

        Returns:
            A summary of changed records for Django to print.
        """
        provider = GoogleBooksCovers.from_config()
        books = Book.objects.prefetch_related("authors").order_by("id")
        if options.get("limit"):
            books = books[:options["limit"]]
        results = []
        for book in books:
            if book.synopsis and book.publisher and book.published_year and book.cover_url:
                continue
            authors = list(book.authors.all())
            author = authors[0].name if authors else ""
            try:
                candidates = provider.find_candidates(book.title, author, book.isbn13)
                fields = self.apply_candidate(book, candidates[0], provider) if candidates else ()
                results.append(MetadataEnrichment(book.id, book.title, fields))
            except (OSError, ValueError) as exc:
                results.append(MetadataEnrichment(book.id, book.title, (), str(exc)))
        report_path = Path("data/metadata-enrichment-report.json")
        report_path.write_text(json.dumps([asdict(result) for result in results], indent=2), encoding="utf-8")
        changed = sum(bool(result.fields) for result in results)
        return f"Updated {changed:,} of {len(results):,} books with missing metadata. See {report_path}."
