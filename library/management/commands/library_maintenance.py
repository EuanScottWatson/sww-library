"""
Run persistent cover preservation and daily verified backups outside web workers.
"""

import fcntl
import logging
import signal
import time

from typing import Any

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils import timezone

from library.services.backups import LibraryBackups
from library.services.cover_storage import CoverStorage


logger = logging.getLogger(__name__)


class Command(BaseCommand):
    """
    Keep slow downloads and backup work out of interactive HTTP requests.

    Args:
        No construction parameters.

    Returns:
        Long-lived, singleton maintenance command for the Docker sidecar.
    """

    help = "Preserve selected covers and create one verified backup per day."

    def stop(self, signum: int, frame: Any):
        """
        Request a graceful exit after the current bounded maintenance batch.

        Args:
            signum: Operating-system termination signal.
            frame: Interrupted Python frame supplied by the signal handler.

        Returns:
            No value; updates the command's shutdown flag.
        """
        self.running = False

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Run maintenance until terminated, retaining errors for later retry.

        Args:
            args: Unused positional arguments.
            options: Unused command options.

        Returns:
            Shutdown confirmation after releasing the singleton lock.
        """
        self.running = True
        signal.signal(signal.SIGTERM, self.stop)
        signal.signal(signal.SIGINT, self.stop)
        lock_path = settings.DATA_DIR / "maintenance.lock"
        backups = LibraryBackups()
        backups.directory().mkdir(parents=True, exist_ok=True)
        marker = backups.directory() / ".last-successful-day"
        with lock_path.open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise CommandError("Library maintenance is already running.") from exc
            while self.running:
                close_old_connections()
                today = timezone.localdate().isoformat()
                try:
                    if not marker.exists() or marker.read_text().strip() != today:
                        result = backups.create(settings.LIBRARY_BACKUP_RETAIN)
                        marker.write_text(today)
                        self.stdout.write(f"Daily backup: {result.path}")
                    saved, failed = CoverStorage().run_pending(limit=2)
                    if saved or failed:
                        self.stdout.write(f"Covers: {saved:,} preserved, {failed:,} awaiting retry.")
                except Exception:
                    # A maintenance failure must not kill daily backups or the web app.
                    logger.exception("Library maintenance batch failed; retrying next cycle.")
                close_old_connections()
                for _ in range(15):
                    if not self.running:
                        break
                    time.sleep(1)
        return "Library maintenance stopped."
