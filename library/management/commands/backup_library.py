"""
Create or verify a backup containing the catalogue and locally selected covers.
"""

import sqlite3
import zipfile

from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from library.services.backups import LibraryBackups


class Command(BaseCommand):
    """
    Offer live snapshots and independent archive verification.

    Args:
        No construction parameters.

    Returns:
        Management command operating on the configured catalogue data.
    """

    help = "Back up the SQLite catalogue and stored covers, or verify an archive."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register verification and retention options.

        Args:
            parser: Django command argument parser.

        Returns:
            Configured parser.
        """
        parser.add_argument("--verify", type=Path)
        parser.add_argument("--retain", type=int, default=settings.LIBRARY_BACKUP_RETAIN)
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Publish a backup or verify the supplied archive without applying it.

        Args:
            args: Unused positional arguments.
            options: Verification path and retention count.

        Returns:
            Archive location and number of verified files.
        """
        try:
            service = LibraryBackups()
            result = service.verify(options["verify"]) if options["verify"] else service.create(options["retain"])
        except (OSError, ValueError, KeyError, sqlite3.DatabaseError, zipfile.BadZipFile) as exc:
            raise CommandError(str(exc)) from exc
        return f"Verified {result.files:,} files: {result.path}"
