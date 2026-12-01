"""
Import one reader's Goodreads CSV and reading-session dates.
"""

import json

from collections import Counter
from pathlib import Path
from typing import Any

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from library.goodreads_import import GoodreadsImporter, read_csv, read_sessions


class Command(BaseCommand):
    """
Reconcile Goodreads books, reading events, and personal shelves.

    Args:
        csv_path: Goodreads library CSV file.
        sessions: JSON reading-session file from the account export.
        user: Local reader account name.
        dry_run: Produce a match report without changing the catalogue.

    Returns:
        An import summary and a JSON match report.
    """

    help = "Import Goodreads library metadata, actual reading dates, and custom shelves."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register Goodreads source and reader selection arguments.

        Args:
            parser: Django command argument parser.

        Returns:
            Parser with CSV, session, reader, and dry-run options.
        """
        parser.add_argument("csv_path", type=Path)
        parser.add_argument("--sessions", type=Path)
        parser.add_argument("--user", default="euan")
        parser.add_argument("--dry-run", action="store_true")
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Read the source files and run an idempotent catalogue import.

        Args:
            args: Unused positional Django command values.
            options: Parsed source, account, session, and dry-run options.

        Returns:
            Counts of match decisions and the report location.
        """
        try:
            user = User.objects.get(username=options["user"])
            rows = read_csv(options["csv_path"])
            sessions = read_sessions(options["sessions"]) if options["sessions"] else {}
        except User.DoesNotExist as exc:
            raise CommandError(f"Reader {options['user']} does not exist.") from exc
        except (OSError, ValueError, KeyError) as exc:
            raise CommandError(f"Could not read Goodreads export: {exc}") from exc
        report = GoodreadsImporter(user, rows, sessions).apply(dry_run=options["dry_run"])
        report_path = Path("data/goodreads-import-report.json")
        report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        decisions = Counter(item["match"] for item in report)
        prefix = "Previewed" if options["dry_run"] else "Imported"
        return f"{prefix} {len(rows):,} Goodreads books; matches: {dict(decisions)}. Report: {report_path}"
