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
