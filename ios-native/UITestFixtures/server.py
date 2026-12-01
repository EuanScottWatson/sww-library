"""
Run the simulator's isolated Django server with deterministic ISBN providers.
"""

import os
import sys

from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "sww_library.settings")

import django

django.setup()

from django.core.management import execute_from_command_line

from library import discovery_views
from library.metadata import BookMetadata
from library.services.discovery import BookDiscovery, DiscoveryResult


def fixture_metadata(value: str) -> BookMetadata:
    """
    Return known book details for the simulator's test ISBN.
    """
    if value != "9780140328721":
        raise ValueError("Unknown simulator ISBN")
    return BookMetadata(
        value,
        "Simulator ISBN Book",
        "Simulator ISBN Author",
        240,
        1988,
        "Simulator Press",
        "",
        "A test description.",
        "",
        "",
    )


def fixture_search(
    self: BookDiscovery, source: str, isbn: str, title: str, author: str, current_edition: str = ""
) -> DiscoveryResult:
    """
    Avoid contacting external cover providers during simulator tests.
    """
    return DiscoveryResult()


discovery_views.lookup_isbn_metadata = fixture_metadata
BookDiscovery.search = fixture_search
execute_from_command_line([sys.argv[0], "runserver", "127.0.0.1:18782", "--noreload"])
