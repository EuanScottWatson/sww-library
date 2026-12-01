"""
Fill missing author biographies and portraits using exact-name Wikipedia matches.
"""

import json
import time

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand
from django.db.models import Q

from library.author_registry import openlibrary_id_is_available
from library.author_metadata import WikipediaAuthorLookup
from library.models import Author
from library.openlibrary import find_author_summary


@dataclass(frozen=True)
class AuthorBioResult:
    """
    Record the biography lookup outcome for one author profile.

    Args:
        author_id: Local author profile identifier.
        name: Catalogue author name.
        status: Matched, no-match, or provider-error outcome.
        source_url: Article URL when a biography was found.

    Returns:
        An immutable author lookup report row.
    """

    author_id: int
    name: str
    status: str
    source_url: str = ""


class Command(BaseCommand):
    """
    Fill missing author biographies and portraits without altering books.

    Args:
        No construction parameters.

    Returns:
        A command that saves exact-name matches and writes a result report.
    """

    help = "Fill missing author biographies and photos from exact Wikipedia article matches."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register an optional maximum number of authors to process.

        Args:
            parser: Django management command argument parser.

        Returns:
            The parser configured with an optional author limit.
        """
        parser.add_argument("--limit", type=int)
        parser.add_argument("--retry-errors", action="store_true")
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Look up authors with missing biography or portrait data and save exact matches.

        Args:
            args: Unused positional command arguments.
            options: Optional author limit or request to retry the previous errors.

        Returns:
            Summary counts for saved, unmatched, and failed lookups.
        """
        report_path = Path("data/author-bio-report.json")
        authors = Author.objects.filter(
            Q(bio="") | Q(photo_url="") | Q(birth_date="") | Q(death_date=""),
        ).order_by("id")
        if options.get("retry_errors") and report_path.exists():
            prior_results = json.loads(report_path.read_text(encoding="utf-8"))
            failed_ids = [result["author_id"] for result in prior_results
                          if result.get("status") == "provider_error"]
            authors = authors.filter(id__in=failed_ids)
        if options.get("limit"):
            authors = authors[:options["limit"]]
        authors = list(authors)
        lookup = WikipediaAuthorLookup()
        results = []
        for position, author in enumerate(authors, start=1):
            if position == 1 or position % 10 == 0:
                self.stdout.write(f"Checking author metadata {position:,} of {len(authors):,}.")
            update_fields = []
            matched = False
            provider_error = False
            try:
                summary = find_author_summary(author.name)
            except (OSError, ValueError):
                summary = None
                provider_error = True
            if summary:
                matched = True
                if not author.openlibrary_id and openlibrary_id_is_available(author, summary.id):
                    author.openlibrary_id = summary.id
                    update_fields.append("openlibrary_id")
                for field_name in ("bio", "birth_date", "death_date", "wikipedia_url", "photo_url"):
                    if not getattr(author, field_name) and getattr(summary, field_name):
                        setattr(author, field_name, getattr(summary, field_name))
                        update_fields.append(field_name)
            if not author.bio or not author.photo_url or not author.birth_date or not author.death_date:
                try:
                    biography = lookup.find_biography(author.name)
                    if biography:
                        matched = True
                        if not author.bio:
                            author.bio = biography.text
                            update_fields.append("bio")
                        if biography.url and not author.wikipedia_url:
                            author.wikipedia_url = biography.url
                            update_fields.append("wikipedia_url")
                        photo_url = biography.photo_url or biography.wikidata_photo_url
                        if photo_url and not author.photo_url:
                            author.photo_url = photo_url
                            update_fields.append("photo_url")
                        if biography.birth_date and not author.birth_date:
                            author.birth_date = biography.birth_date
                            update_fields.append("birth_date")
                        if biography.death_date and not author.death_date:
                            author.death_date = biography.death_date
                            update_fields.append("death_date")
                except (OSError, ValueError):
                    provider_error = True
            if update_fields:
                author.save(update_fields=list(dict.fromkeys(update_fields)))
            results.append(AuthorBioResult(
                author.id,
                author.name,
                "matched" if matched else "provider_error" if provider_error else "no_match",
                author.wikipedia_url,
            ))
            time.sleep(1)
        report_path.write_text(json.dumps([asdict(result) for result in results], indent=2), encoding="utf-8")
        matched = sum(result.status == "matched" for result in results)
        errors = sum(result.status == "provider_error" for result in results)
        return f"Updated metadata for {matched:,} authors; {errors:,} lookup errors across {len(results):,} authors. See {report_path}."
