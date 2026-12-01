"""
Route household library pages and reading forms.
"""

from typing import Callable

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.http import HttpRequest, HttpResponse
from django.urls import path
from library import views, author_views, stats_views, mobile_views
from library.discovery_views import discover_books
from library.catalogue_views import book_cover, metadata_review


def protect(view: Callable[..., HttpResponse]) -> Callable[..., HttpResponse]:
    """
    Require household sign-in when the deployment enables account access.

    Args:
        view: Django view to protect.

    Returns:
        The original development view or its sign-in-protected wrapper.
    """
    return login_required(view) if settings.REQUIRE_LOGIN else view

urlpatterns = [
    path("api/mobile/catalogue/", mobile_views.mobile_catalogue, name="mobile_catalogue"),
    path("api/mobile/authors/", mobile_views.mobile_authors, name="mobile_authors"),
    path("admin/", admin.site.urls),
    path("accounts/login/", LoginView.as_view(template_name="registration/login.html"), name="login"),
    path("accounts/logout/", LogoutView.as_view(), name="logout"),
    path("", protect(views.dashboard), name="dashboard"),
    path("stats/", protect(stats_views.stats), name="stats"),
    path("library/", protect(views.book_list), name="book_list"),
    path("authors/", protect(author_views.author_list), name="author_list"),
    path("lookup/", protect(discover_books), name="discover_books"),
    path("books/new/", protect(views.book_create), name="book_create"),
    path("books/<int:book_id>/", protect(views.book_detail), name="book_detail"),
    path("books/<int:book_id>/covers/<str:variant>/", protect(book_cover), name="book_cover"),
    path("books/<int:book_id>/metadata/", protect(metadata_review), name="metadata_review"),
    path("books/<int:book_id>/edit/", protect(views.book_edit), name="book_edit"),
    path("authors/<int:author_id>/", protect(author_views.author_detail), name="author_detail"),
    path("authors/<int:author_id>/refresh-biography/", protect(author_views.refresh_author_biography), name="refresh_author_biography"),
    path("books/<int:book_id>/refresh-metadata/", protect(views.refresh_book_metadata), name="refresh_book_metadata"),
    path("books/<int:book_id>/readings/new/", protect(views.reading_add), name="reading_add"),
    path("readings/<int:record_id>/edit/", protect(views.reading_edit), name="reading_edit"),
    path("books/<int:book_id>/identify/", protect(views.book_identify), name="book_identify"),
    path("books/<int:book_id>/pages/", protect(views.book_pages), name="book_pages"),
    path("books/<int:book_id>/shelves/", protect(views.book_shelves), name="book_shelves"),
]
