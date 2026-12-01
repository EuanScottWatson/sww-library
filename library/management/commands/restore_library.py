"""
Verify or restore a catalogue backup during stopped-service maintenance.
"""

import sqlite3
import zipfile

from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from library.services.backups import LibraryBackups


class Command(BaseCommand):
    """
    Keep restore dry by default and require explicit stopped-service confirmation.

    Args:
        No construction parameters.

    Returns:
        A command that validates archives before replacing catalogue data.
    """

    help = "Verify a backup; use --apply --services-stopped for an offline restore."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register the archive and explicit restore switches.

        Args:
            parser: Django command argument parser.

        Returns:
            Configured parser.
        """
        parser.add_argument("archive", type=Path)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--services-stopped", action="store_true")
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Validate the archive or restore it after maintenance confirmation.

        Args:
            args: Unused positional arguments.
            options: Archive path, apply flag, and stopped-service assertion.

        Returns:
            Verification or restoration outcome.
        """
        if options["apply"] and not options["services_stopped"]:
            raise CommandError("Stop the library and maintenance services, then pass --services-stopped.")
        service = LibraryBackups()
        try:
            result = service.restore(options["archive"]) if options["apply"] else service.verify(options["archive"])
        except (OSError, ValueError, KeyError, sqlite3.DatabaseError, zipfile.BadZipFile) as exc:
            raise CommandError(str(exc)) from exc
        return f"{'Restored' if options['apply'] else 'Verified'} {result.files:,} files from {result.path}."
