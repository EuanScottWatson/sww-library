"""
Collect book details and reading updates from the household.
"""

from typing import Any

from django import forms
from django.utils import timezone
from django.db import transaction

from .author_registry import AuthorRegistry
from .models import Book, ReadingRecord
from .services.catalogue import CatalogueMetadata
from .openlibrary import isbn13


class BookDetailsForm(forms.Form):
    """
    Let a reader correct the shared catalogue details for a book.

    Args:
        Form data and an optional existing catalogue book.

    Returns:
        Validated book metadata and newline-separated author names.
    """

    title = forms.CharField(max_length=255)
    subtitle = forms.CharField(max_length=255, required=False)
    author_names = forms.CharField(
        label="Authors",
        help_text="Enter one author per line.",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
    )
    isbn13 = forms.CharField(label="ISBN-13", required=False, max_length=32)
    asin = forms.CharField(required=False, max_length=10)
    publisher = forms.CharField(required=False, max_length=120)
    published_year = forms.IntegerField(
        label="First published year",
        required=False,
        min_value=1,
        max_value=9999,
        help_text="Use the book's original publication year, not this edition's year.",
    )
    page_count_override = forms.IntegerField(
        label="Custom page count",
        required=False,
        min_value=1,
        max_value=1_000_000,
        help_text="Leave blank to use the page count from your original list.",
    )
    cover_url = forms.CharField(label="Cover image URL", required=False, max_length=2_000,
                                widget=forms.Textarea(attrs={"rows": 2}))
    synopsis = forms.CharField(label="Description", required=False,
                               widget=forms.Textarea(attrs={"rows": 8}))

    locked_fields = forms.MultipleChoiceField(label="Protect fields from metadata changes", choices=tuple(CatalogueMetadata.FIELDS.items()), required=False, widget=forms.CheckboxSelectMultiple)

    def __init__(self, *args: Any, instance: Book, **kwargs: Any):
        """
        Prefill authors from the selected book's linked author records.

        Args:
            args: Positional arguments accepted by the form.
            instance: Catalogue book whose details are being edited.
            kwargs: Named arguments accepted by the form.

        Returns:
            An initialized catalogue editing form.
        """
        self.instance = instance
        initial = {
            "title": instance.title,
            "subtitle": instance.subtitle,
            "author_names": "\n".join(instance.authors.order_by("name").values_list("name", flat=True)),
            "isbn13": instance.isbn13,
            "asin": instance.asin,
            "publisher": instance.publisher,
            "published_year": instance.published_year,
            "page_count_override": instance.page_count_override,
            "cover_url": instance.cover_url,
            "synopsis": instance.synopsis,
            "locked_fields": [name for name in CatalogueMetadata.FIELDS if CatalogueMetadata.is_locked(instance, name)],
        }
        initial.update(kwargs.pop("initial", {}))
        super().__init__(*args, initial=initial, **kwargs)

    def clean_isbn13(self) -> str | None:
        """
        Validate and normalize the book's paperback ISBN.

        Args:
            No parameters; the ISBN comes from the submitted form.

        Returns:
            A valid ISBN-13 or None when no ISBN is entered.
        """
        value = self.cleaned_data["isbn13"].strip()
        if not value:
            return None
        normalized = isbn13(value)
        if normalized is None:
            raise forms.ValidationError("Enter a valid ISBN-10 or ISBN-13.")
        if Book.objects.filter(isbn13=normalized).exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError("That ISBN is already assigned to another catalogue book.")
        return normalized

    def clean_author_names(self) -> list[str]:
        """
        Keep non-empty, distinct author names in the entered order.

        Args:
            No parameters; names come from the submitted author field.

        Returns:
            Author names to attach to the catalogue book.
        """
        names = self.cleaned_data["author_names"].splitlines()
        return list(dict.fromkeys(name.strip() for name in names if name.strip()))

    @transaction.atomic
    def save(self) -> Book:
        """
        Save corrected catalogue fields and replace the linked author list.

        Args:
            No parameters; values come from the validated form fields.

        Returns:
            The updated catalogue book.
        """
        book = self.instance
        for field in ("title", "subtitle", "isbn13", "asin", "publisher", "published_year",
                      "page_count_override", "cover_url", "synopsis"):
            value = self.cleaned_data[field]
            setattr(book, field, value.strip() if isinstance(value, str) else value)
        book.isbn13 = book.isbn13 or None
        protected = set(self.cleaned_data["locked_fields"])
        for name in CatalogueMetadata.FIELDS:
            state = dict(book.metadata_state.get(name, {}))
            state["locked"] = name in protected
            book.metadata_state[name] = state
        changed_fields = [name for name in self.changed_data if name in CatalogueMetadata.FIELDS]
        CatalogueMetadata.mark(book, changed_fields, "Manual edit", locked=True)
        if "page_count_override" in self.changed_data:
            CatalogueMetadata.mark(book, ["page_count_override"], "Manual page correction", locked=True)
        book.cover_locked = book.metadata_state.get("cover_url", {}).get("locked", False)
        book.edition_locked = book.metadata_state.get("isbn13", {}).get("locked", False)
        if "cover_url" in self.changed_data:
            book.cover_locked = bool(book.cover_url)
        if "isbn13" in self.changed_data:
            book.edition_locked = True
            book.openlibrary_work_id = ""
            book.openlibrary_edition_id = ""
        book.save()
        authors = AuthorRegistry()
        book.authors.set(authors.get_or_create(name)
                         for name in self.cleaned_data["author_names"])
        return book


class BookCreateForm(forms.Form):
    """
    Collect a new book without changing source page counts later.

    Args:
        Form data containing title, author, and optional edition details.

    Returns:
        Validated details for a new catalogue book.
    """

    lookup_token = forms.CharField(required=False, widget=forms.HiddenInput)
    title = forms.CharField(max_length=255, required=False)
    subtitle = forms.CharField(max_length=255, required=False)
    author = forms.CharField(max_length=200, required=False)
    isbn = forms.CharField(label="Paperback ISBN", required=False, max_length=32)
    page_count = forms.IntegerField(label="Recorded pages", required=False,
                                    min_value=1, max_value=1_000_000)
    published_year = forms.IntegerField(label="First published year", required=False,
                                        min_value=1, max_value=9999,
                                        help_text="Use the book's original publication year, not this edition's year.")
    publisher = forms.CharField(required=False, max_length=120)
    synopsis = forms.CharField(label="Description", required=False,
                               widget=forms.Textarea(attrs={"rows": 6}))
    cover_url = forms.CharField(label="Cover image URL", required=False, max_length=2_000, widget=forms.HiddenInput)

    def clean(self) -> dict[str, Any]:
        """
        Require a title and author after any ISBN metadata has been applied.

        Args:
            No parameters; validation uses submitted and filled form values.

        Returns:
            Cleaned book details or field errors for missing names.
        """
        cleaned = super().clean()
        if not cleaned.get("title", "").strip():
            self.add_error("title", "Enter a title, or look up an ISBN that supplies one.")
        if not cleaned.get("author", "").strip():
            self.add_error("author", "Enter an author, or look up an ISBN that supplies one.")
        return cleaned

    def clean_isbn(self) -> str:
        """
        Store a valid ISBN in its thirteen digit form.

        Args:
            No parameters; the entered ISBN comes from cleaned form data.

        Returns:
            A valid ISBN-13 or an empty string when omitted.
        """
        raw = self.cleaned_data["isbn"].strip()
        if not raw:
            return ""
        result = isbn13(raw)
        if result is None:
            raise forms.ValidationError("Enter a valid ISBN-10 or ISBN-13.")
        return result


class ReadingRecordForm(forms.ModelForm):
    """
    Edit one person's reading status, progress, dates, and rating.

    Args:
        Form data, an optional existing reading record, and its total pages.

    Returns:
        A validated reading record for one household profile.
    """

    rating = forms.IntegerField(min_value=1, max_value=10, required=False,
                                widget=forms.HiddenInput)
    started_on = forms.DateField(
        required=False,
        input_formats=["%d/%m/%Y"],
        widget=forms.DateInput(
            format="%d/%m/%Y",
            attrs={
                "type": "text",
                "inputmode": "numeric",
                "placeholder": "dd/mm/yyyy",
                "pattern": "[0-9]{2}/[0-9]{2}/[0-9]{4}",
                "maxlength": "10",
                "autocomplete": "off",
            },
        ),
    )
    finished_on = forms.DateField(
        required=False,
        input_formats=["%d/%m/%Y"],
        widget=forms.DateInput(
            format="%d/%m/%Y",
            attrs={
                "type": "text",
                "inputmode": "numeric",
                "placeholder": "dd/mm/yyyy",
                "pattern": "[0-9]{2}/[0-9]{2}/[0-9]{4}",
                "maxlength": "10",
                "autocomplete": "off",
            },
        ),
    )

    def __init__(self, *args: Any, total_pages: int | None = None, **kwargs: Any):
        """
        Prepare a reading form with the book's recorded total page count.

        Args:
            args: Positional arguments accepted by Django's model form.
            total_pages: Book page count used when a reading becomes complete.
            kwargs: Named arguments accepted by Django's model form.

        Returns:
            An initialized form that can fill completed reading progress.
        """
        super().__init__(*args, **kwargs)
        self.total_pages = total_pages if total_pages is not None else (
            self.instance.book.effective_page_count if self.instance.book_id else None
        )

    class Meta:
        """
        Configure the reading fields shown on the form.

        Args:
            No parameters.

        Returns:
            Model fields and widgets used by the form.
        """

        model = ReadingRecord
        fields = ("user", "status", "current_page", "started_on", "finished_on", "rating", "notes")
        labels = {"user": "Reader", "current_page": "Current page", "started_on": "Started",
                  "finished_on": "Finished", "rating": "Rating", "notes": "Notes"}
        widgets = {"notes": forms.Textarea(attrs={"rows": 4})}

    def clean(self) -> dict[str, Any]:
        """
        Fill dates and pages for new statuses and limit ratings to finished reads.

        Args:
            No parameters; validation uses the submitted form fields.

        Returns:
            Reading fields with status defaults, eligible ratings, and valid dates.
        """
        cleaned = super().clean()
        status = cleaned.get("status")
        started = cleaned.get("started_on")
        finished = cleaned.get("finished_on")
        if status not in (ReadingRecord.Status.READ, ReadingRecord.Status.DNF):
            cleaned["rating"] = None
        if self.instance._state.adding and status == ReadingRecord.Status.READING and not started:
            started = timezone.localdate()
            cleaned["started_on"] = started
        if status == ReadingRecord.Status.READ:
            transitioning = self.instance._state.adding or self.instance.status != ReadingRecord.Status.READ
            if not finished or (
                transitioning and self.instance.pk and finished == self.instance.finished_on
            ):
                finished = timezone.localdate()
                cleaned["finished_on"] = finished
            if transitioning and not started:
                started = finished
                cleaned["started_on"] = started
            if transitioning and self.total_pages is not None and (
                cleaned.get("current_page") is None or cleaned.get("current_page") == self.instance.current_page
            ):
                cleaned["current_page"] = self.total_pages
        if started and finished and finished < started:
            self.add_error("finished_on", "Finish date must be on or after the start date.")
        return cleaned
