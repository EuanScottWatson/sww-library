"""
Download pending selected covers and retain originals plus display variants.
"""

from typing import Any

from django.core.management.base import BaseCommand

from library.services.cover_storage import CoverStorage


class Command(BaseCommand):
    """
    Process selected cover URLs without searching for replacement images.

    Args:
        No construction parameters.

    Returns:
        A bounded preservation command that retains user selections.
    """

    help = "Preserve selected covers locally; provider URLs and page counts stay intact."

    def add_arguments(self, parser: Any) -> Any:
        """
        Register the maximum number of covers to process.

        Args:
            parser: Django command argument parser.

        Returns:
            Configured parser.
        """
        parser.add_argument("--limit", type=int, default=10)
        return parser

    def handle(self, *args: Any, **options: Any) -> str:
        """
        Process pending covers and report successes and retryable failures.

        Args:
            args: Unused positional arguments.
            options: Maximum number of selected covers to process.

        Returns:
            Counts of preserved and unavailable images.
        """
        saved, failed = CoverStorage().run_pending(max(1, options["limit"]))
        return f"Preserved {saved:,} covers; {failed:,} unavailable images will be retried."
