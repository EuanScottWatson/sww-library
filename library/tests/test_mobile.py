"""
Verify the iPhone catalogue endpoints respect household access and profiles.
"""

from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse

from library.models import Author, Book, ReadingRecord, Shelf


@override_settings(REQUIRE_LOGIN=True)
class MobileCatalogueTests(TestCase):
    """
    Exercise authenticated browsing against a small household catalogue.
    """

    def setUp(self):
        """
        Create readers, catalogue entries, and personal memberships.
        """
        self.reader = User.objects.create_user(username="reader", password="test-password")
        self.other = User.objects.create_user(username="other", password="test-password")
        author = Author.objects.create(name="A Writer")
        self.book = Book.objects.create(title="One book", isbn13="9780000000001")
        self.book.authors.add(author)
        ReadingRecord.objects.create(user=self.reader, book=self.book)
        self.shelf_book = Book.objects.create(title="Shelf book")
        shelf = Shelf.objects.create(user=self.reader, name="Shelf")
        shelf.books.add(self.shelf_book)
        self.other_book = Book.objects.create(title="Other book")
        ReadingRecord.objects.create(user=self.other, book=self.other_book)

    def test_endpoints_require_sign_in(self):
        """
        Return JSON authentication errors instead of redirects.
        """
        for name in ("mobile_catalogue", "mobile_authors"):
            response = self.client.get(reverse(name))
            self.assertEqual(response.status_code, 401)
            self.assertIn("error", response.json())

    def test_catalogue_respects_selected_profile(self):
        """
        Include personal reads and shelf books only for the chosen reader.
        """
        self.client.force_login(self.reader)
        response = self.client.get(reverse("mobile_catalogue"))
        self.assertEqual({book["id"] for book in response.json()["books"]}, {self.book.id, self.shelf_book.id})
        self.assertEqual(response.json()["profile"], self.reader.id)
        response = self.client.get(reverse("mobile_catalogue"), {"user": self.other.id})
        self.assertEqual([book["id"] for book in response.json()["books"]], [self.other_book.id])

    def test_author_directory_excludes_authors_without_books(self):
        """
        Return only shared catalogue authors and their distinct book counts.
        """
        Author.objects.create(name="No books")
        self.client.force_login(self.reader)
        response = self.client.get(reverse("mobile_authors"))
        self.assertEqual(response.json()["authors"][0]["name"], "A Writer")
        self.assertEqual(response.json()["authors"][0]["book_count"], 1)
        self.assertEqual(len(response.json()["authors"]), 1)

    def test_isbn_lookup_create_and_complete_reading(self):
        """
        Preserve provider fields, reading transitions and statistics through the website.
        """
        from unittest.mock import patch

        from library.metadata import BookMetadata

        metadata = BookMetadata(
            "9780140328721", "A New Book", "A New Author", 240, 1988, "Publisher", "", "Description", "", ""
        )
        self.client.force_login(self.reader)
        with patch("library.discovery_views.lookup_isbn_metadata", return_value=metadata):
            result = self.client.get(reverse("discover_books"), {"source": "metadata", "isbn": metadata.isbn13}).json()
        self.assertEqual(result["fields"]["title"], "A New Book")
        self.assertTrue(result["token"])
        response = self.client.post(
            reverse("book_create"),
            {
                **result["fields"],
                "lookup_token": result["token"],
                "status": ReadingRecord.Status.WANT,
            },
        )
        self.assertEqual(response.status_code, 302)
        book = Book.objects.get(isbn13=metadata.isbn13)
        self.assertEqual(book.effective_page_count, 240)
        record = ReadingRecord.objects.get(user=self.reader, book=book)
        response = self.client.post(
            reverse("reading_edit", args=[record.pk]),
            {
                "status": ReadingRecord.Status.READ,
                "started_on": "",
                "finished_on": "",
                "current_page": "",
                "rating": "",
                "notes": "",
            },
        )
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.status, ReadingRecord.Status.READ)
        self.assertEqual(record.current_page, 240)
        self.assertContains(self.client.get(reverse("stats")), "240 pages")

    def test_shelves_and_catalogue_details_use_signed_in_reader(self):
        """
        Keep shelf edits private while allowing shared catalogue corrections.
        """
        self.client.force_login(self.reader)
        other_shelf = Shelf.objects.create(user=self.other, name="Other reader shelf")
        response = self.client.post(
            reverse("book_shelves", args=[self.book.pk]),
            {"new_shelf": "Favourites", "shelves": [other_shelf.pk]},
            QUERY_STRING=f"user={self.other.pk}",
        )
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Shelf.objects.get(user=self.reader, name="Favourites").books.filter(pk=self.book.pk).exists())
        self.assertFalse(other_shelf.books.filter(pk=self.book.pk).exists())
        response = self.client.post(reverse("book_pages", args=[self.book.pk]), {"page_count": "321"})
        self.assertEqual(response.status_code, 302)
        self.book.refresh_from_db()
        self.assertEqual(self.book.effective_page_count, 321)
        self.assertContains(self.client.get(reverse("book_detail", args=[self.book.pk])), "321")
        self.assertContains(self.client.get(reverse("author_detail", args=[self.book.authors.first().pk])), "A Writer")

    def test_csrf_and_other_readers_reading_records_are_protected(self):
        """
        Reject unprotected writes and attempts to edit another reader's record.
        """
        from django.test import Client

        self.client.force_login(self.reader)
        other_record = ReadingRecord.objects.get(user=self.other, book=self.other_book)
        self.assertEqual(self.client.get(reverse("reading_edit", args=[other_record.pk])).status_code, 404)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.reader)
        response = csrf_client.post(reverse("book_pages", args=[self.book.pk]), {"page_count": "321"})
        self.assertEqual(response.status_code, 403)
        self.book.refresh_from_db()
        self.assertIsNone(self.book.page_count_override)

    def test_book_detail_tools_and_manual_cover_selection(self):
        """
        Keep book editing, metadata review and cover selection available to the app.
        """
        self.client.force_login(self.reader)
        for route in ("book_detail", "book_edit", "metadata_review", "book_identify", "reading_add"):
            self.assertEqual(self.client.get(reverse(route, args=[self.book.pk])).status_code, 200)
        cover = "https://covers.openlibrary.org/b/id/1234-L.jpg"
        response = self.client.post(
            reverse("book_identify", args=[self.book.pk]),
            {
                "provider": "cover_selection",
                "cover_url": cover,
            },
        )
        self.assertEqual(response.status_code, 302)
        self.book.refresh_from_db()
        self.assertEqual(self.book.cover_url, cover)
        self.assertTrue(self.book.cover_locked)
        self.assertEqual(self.book.isbn13, "9780000000001")
