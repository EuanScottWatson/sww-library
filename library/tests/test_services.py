"""
Cover reading consistency, metadata protection, image preservation, and recovery.
"""

import hashlib
import io
import json
import sqlite3
import tempfile
import warnings
import zipfile

from datetime import date
from pathlib import Path
from unittest.mock import patch

from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase, override_settings
from PIL import Image

from library.forms import BookDetailsForm
from library.metadata import BookMetadata
from library.models import Author, Book, ReadingRecord
from library.services.backups import LibraryBackups
from library.services.catalogue import CatalogueMetadata
from library.services.cover_storage import CoverStorage
from library.services.discovery import DiscoveryResult
from library.services.reading import ReadingMetrics


class CatalogueRulesTests(TestCase):
    """
    Verify shared catalogue rules with separate reader sessions.

    Args:
        No construction parameters beyond Django's test framework.

    Returns:
        Database-isolated regression coverage for application rules.
    """

    def setUp(self):
        """
        Create two readers and an authoritative book length.

        Args:
            No parameters; fixtures belong to this test instance.

        Returns:
            No value; prepares isolated catalogue fixtures.
        """
        self.euan = User.objects.create_user("euan")
        self.rebecca = User.objects.create_user("rebecca")
        self.book = Book.objects.create(title="Example", page_count=400, page_count_override=450)
        self.book.authors.add(Author.objects.create(name="Example Author"))

    def metadata(self, title: str = "Provider title") -> BookMetadata:
        """
        Build an exact-ISBN suggestion with an intentionally different page count.

        Args:
            title: Provider suggestion for the book title.

        Returns:
            Metadata suitable for a signed preview.
        """
        return BookMetadata("9781529099966", title, "Example Author", 999, 1935, "Publisher", "", "Description", "", "", {"title": "Test provider"})

    def test_rereads_use_authoritative_pages_and_latest_rating(self):
        """
        Count rereads separately without weighting book ratings by reread count.

        Args:
            No parameters; uses isolated reader and book fixtures.

        Returns:
            No value; asserts common metrics and dashboard/statistics totals.
        """
        first = ReadingRecord.objects.create(user=self.euan, book=self.book, status="read", current_page=3, rating=2, finished_on=date(2025, 1, 1))
        second = ReadingRecord.objects.create(user=self.euan, book=self.book, status="read", current_page=0, rating=10, finished_on=date(2025, 3, 1))
        self.assertEqual(sum(ReadingMetrics.pages(record) for record in (first, second)), 900)
        self.assertEqual(ReadingMetrics.average([second, first]), 10)
        self.client.force_login(self.euan)
        dashboard = self.client.get("/")
        stats = self.client.get("/stats/")
        self.assertEqual(dashboard.context["pages_read"], stats.context["total_pages"])
        self.assertEqual(stats.context["annual"][0]["books"], 2)
        self.assertEqual(len(stats.context["longest_reads"]), 1)

    def test_progress_status_rules_are_consistent(self):
        """
        Ignore progress for want-to-read and complete finished books consistently.

        Args:
            No parameters; uses the shared annotated-value calculation.

        Returns:
            No value; verifies unfinished, unknown-length and completed progress.
        """
        self.assertEqual(ReadingMetrics.progress_values("want", 99, 100), 0)
        self.assertEqual(ReadingMetrics.progress_values("read", 0, None), 100)
        self.assertEqual(ReadingMetrics.progress_values("reading", 200, 100), 100)
        self.assertIsNone(ReadingMetrics.progress_values("dnf", 20, None))

    def test_reading_edit_requires_owner(self):
        """
        Reject another reader's edit route even when their profile is selected.

        Args:
            No parameters; uses isolated accounts.

        Returns:
            No value; asserts ownership at the HTTP boundary.
        """
        record = ReadingRecord.objects.create(user=self.euan, book=self.book)
        self.client.force_login(self.rebecca)
        response = self.client.post(f"/readings/{record.pk}/edit/?user={self.euan.pk}", {"status": "read"})
        self.assertEqual(response.status_code, 404)
        record.refresh_from_db()
        self.assertEqual(record.status, "want")

    def test_metadata_preview_keeps_page_counts_and_protected_fields(self):
        """
        Apply an unlocked description while protecting title and page count.

        Args:
            No parameters; uses isolated catalogue metadata.

        Returns:
            No value; asserts signed preview protections and provider provenance.
        """
        CatalogueMetadata.mark(self.book, ["title"], "Manual edit", locked=True)
        self.book.save()
        rows, token = CatalogueMetadata.preview(self.book, self.metadata())
        self.assertTrue(next(row for row in rows if row.name == "page_count").locked)
        with self.assertRaises(ValueError):
            CatalogueMetadata.apply(self.book.pk, token, ["title"])
        updated = CatalogueMetadata.apply(self.book.pk, token, ["synopsis"])
        self.assertEqual(updated.title, "Example")
        self.assertEqual(updated.page_count, 400)
        self.assertEqual(updated.page_count_override, 450)
        self.assertEqual(updated.synopsis, "Description")

    def test_stale_and_tampered_previews_are_rejected(self):
        """
        Reject outdated or modified proposals instead of overwriting newer edits.

        Args:
            No parameters; uses isolated catalogue metadata.

        Returns:
            No value; asserts both snapshot and signature validation.
        """
        _, token = CatalogueMetadata.preview(self.book, self.metadata())
        Book.objects.filter(pk=self.book.pk).update(title="New manual title")
        with self.assertRaises(ValueError):
            CatalogueMetadata.apply(self.book.pk, token, ["title"])
        with self.assertRaises(ValueError):
            CatalogueMetadata.apply(self.book.pk, token + "altered", ["title"])

    def test_manual_form_edits_lock_cover_and_provenance(self):
        """
        Protect manually entered covers and record their origin.

        Args:
            No parameters; uses the existing editable book fixture.

        Returns:
            No value; asserts form validation and metadata state after saving.
        """
        initial = BookDetailsForm(instance=self.book).initial
        initial["cover_url"] = "https://m.media-amazon.com/images/I/example.jpg"
        form = BookDetailsForm(initial, instance=self.book)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertTrue(saved.cover_locked)
        self.assertEqual(saved.metadata_state["cover_url"]["source"], "Manual edit")

    def test_provider_request_is_independent_and_shell_is_immediate(self):
        """
        Render Identify without provider calls and route each lookup independently.

        Args:
            No parameters; uses authenticated catalogue access.

        Returns:
            No value; asserts immediate shells and a source-specific response.
        """
        self.client.force_login(self.euan)
        with patch("library.services.discovery.BookDiscovery.search", return_value=DiscoveryResult(error="Source unavailable")) as lookup:
            self.assertEqual(self.client.get(f"/books/{self.book.pk}/identify/").status_code, 200)
            lookup.assert_not_called()
            response = self.client.get("/lookup/", {"source": "publishers", "q": "Example"})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["error"], "Source unavailable")
            self.assertEqual(lookup.call_args.args[0], "publishers")


class StorageAndBackupTests(SimpleTestCase):
    """
    Exercise image variants and archive restore in disposable filesystem paths.

    Args:
        No construction parameters beyond Django's test framework.

    Returns:
        File-isolated checks that never restore the live catalogue.
    """

    def test_trusted_cover_redirects_and_private_hosts(self):
        """
        Permit Internet Archive cover redirects while rejecting private endpoints.

        Args:
            No parameters; checks supported download destinations.

        Returns:
            No value; verifies source host and HTTPS restrictions.
        """
        self.assertTrue(CoverStorage.allowed_url("https://ia800100.us.archive.org/image.jpg"))
        self.assertFalse(CoverStorage.allowed_url("http://covers.openlibrary.org/image.jpg"))
        self.assertFalse(CoverStorage.allowed_url("https://127.0.0.1/image.jpg"))
        self.assertFalse(CoverStorage.allowed_url("https://archive.org.example.net/image.jpg"))

    def test_selected_original_and_variants_are_preserved(self):
        """
        Preserve the original bytes and generate display sizes without upscaling.

        Args:
            No parameters; creates an in-memory image and temporary directory.

        Returns:
            No value; asserts stored originals and card/detail dimensions.
        """
        image = Image.new("RGB", (800, 1200), color="blue")
        incoming = io.BytesIO()
        image.save(incoming, "JPEG")
        with tempfile.TemporaryDirectory() as folder, override_settings(DATA_DIR=Path(folder)):
            with patch("library.services.cover_storage.build_opener") as opener:
                response = opener.return_value.open.return_value.__enter__.return_value
                response.read.return_value = incoming.getvalue()
                stored = CoverStorage().preserve("https://m.media-amazon.com/images/I/example.jpg")
            covers = Path(folder) / "covers"
            self.assertEqual((covers / stored.original).read_bytes(), incoming.getvalue())
            with Image.open(covers / f"{stored.digest}.card.webp") as card:
                self.assertEqual(card.size, (360, 540))
            with Image.open(covers / f"{stored.digest}.detail.webp") as detail:
                self.assertEqual(detail.size, (800, 1200))

    def test_backup_restore_round_trip_and_corruption_rejection(self):
        """
        Restore a checked database and reject corruption before replacing it.

        Args:
            No parameters; creates a disposable SQLite catalogue and image asset.

        Returns:
            No value; asserts recovered data, image contents, and failure safety.
        """
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            database = root / "library.sqlite3"
            with sqlite3.connect(database) as connection:
                connection.execute("CREATE TABLE library_book (title TEXT)")
                connection.execute("CREATE TABLE library_readingrecord (id INTEGER)")
                connection.execute("CREATE TABLE auth_user (id INTEGER)")
                connection.execute("INSERT INTO library_book VALUES ('Original')")
            covers = root / "covers"
            covers.mkdir()
            filename = hashlib.sha256(b"selected image").hexdigest() + ".card.webp"
            (covers / filename).write_bytes(b"selected image")
            with warnings.catch_warnings(action="ignore", category=UserWarning), override_settings(DATA_DIR=root, LIBRARY_BACKUP_DIR=root / "backups", DATABASES={"default": {"NAME": str(database)}}):
                service = LibraryBackups()
                archive = service.create()
                self.assertEqual(archive.files, 2)
                with sqlite3.connect(database) as connection:
                    connection.execute("UPDATE library_book SET title='Changed'")
                with patch("library.services.backups.connections.close_all"):
                    service.restore(archive.path)
                with sqlite3.connect(database) as connection:
                    self.assertEqual(connection.execute("SELECT title FROM library_book").fetchone()[0], "Original")
                corrupted = root / "corrupt.zip"
                with zipfile.ZipFile(archive.path) as original, zipfile.ZipFile(corrupted, "w") as altered:
                    for name in original.namelist():
                        altered.writestr(name, b"damaged" if name == "library.sqlite3" else original.read(name))
                with self.assertRaises(ValueError):
                    service.restore(corrupted)
                with sqlite3.connect(database) as connection:
                    self.assertEqual(connection.execute("SELECT title FROM library_book").fetchone()[0], "Original")
