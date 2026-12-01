"""
Find publisher and retailer cover images for known paperback ISBNs.
"""

import re

from dataclasses import dataclass
from html import unescape
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from django.core.cache import cache
from django.utils.html import strip_tags

from .openlibrary import isbn13


@dataclass(frozen=True)
class PublisherCover:
    """
    Hold an official cover image found on a publisher's ISBN page.

    Args:
        url: High-resolution image URL provided by Pan Macmillan.
        title: Book title resolved from the ISBN or caller's metadata.
        isbn: Validated ISBN-13 used to locate the publisher page.

    Returns:
        An immutable publisher cover choice.
    """

    url: str
    title: str
    isbn: str


class HardCaseCrimeCovers:
    """
    Locate locally preserved jackets verified against Hard Case Crime ISBN pages.
    """

    VERIFIED_COVERS = {
        "9781783291182": "/static/covers/9781783291182-hard-case-crime.jpg",
    }

    def find_by_isbn(self, value: str, title: str) -> PublisherCover | None:
        """
        Return the publisher's verified jacket for a matching paperback ISBN.

        Args:
            value: ISBN printed on the paperback, with or without separators.
            title: Book title displayed with the cover choice.

        Returns:
            The verified local publisher cover, or None when none is preserved.
        """
        identifier = isbn13(value)
        url = self.VERIFIED_COVERS.get(identifier or "", "")
        return PublisherCover(url, title, identifier) if url and identifier else None


class AmazonISBNImages:
    """
    Build a retailer cover choice from a paperback's exact ISBN.
    """

    def find_by_isbn(self, value: str, title: str) -> PublisherCover | None:
        """
        Find the Amazon image address associated with an ISBN-10.

        Args:
            value: Paperback ISBN-10 or ISBN-13.
            title: Book title displayed beside the cover choice.

        Returns:
            An ISBN-specific retailer image choice, or None for non-978 ISBNs.
        """
        identifier = isbn13(value)
        if not identifier or not identifier.startswith("978"):
            return None
        core = identifier[3:12]
        remainder = sum((10 - index) * int(digit) for index, digit in enumerate(core)) % 11
        check_digit = "X" if remainder == 1 else str((11 - remainder) % 11)
        isbn_10 = core + check_digit
        url = f"https://images-na.ssl-images-amazon.com/images/P/{isbn_10}.01.L.jpg"
        return PublisherCover(url, title, identifier)


class PanMacmillanCovers:
    """
    Find cover images on Pan Macmillan's public ISBN product pages.
    """

    def find_by_isbn(self, value: str, title: str) -> PublisherCover | None:
        """
        Find the official downloadable cover image for one ISBN.

        Args:
            value: ISBN-10 or ISBN-13 printed on the paperback.
            title: Resolved book title displayed with the image choice.

        Returns:
            The publisher's cover choice, or None when no product image is listed.
        """
        identifier = isbn13(value)
        if identifier is None:
            return None
        cache_key = f"pan-macmillan:cover:{identifier}"
        cached_url = cache.get(cache_key, "uncached")
        if cached_url != "uncached":
            return PublisherCover(cached_url, title, identifier) if cached_url else None

        page_url = f"https://www.panmacmillan.com.au/{identifier}/"
        request = Request(page_url, headers={"User-Agent": "SWW-Library/0.3"})
        try:
            with urlopen(request, timeout=4) as response:
                page = response.read(4_000_001)
        except HTTPError as exc:
            if exc.code in (404, 410):
                cache.set(cache_key, "", timeout=21_600)
            return None
        except (URLError, OSError, ValueError):
            return None
        if len(page) > 4_000_000:
            cache.set(cache_key, "", timeout=21_600)
            return None

        cover_url = self.cover_download_link(page.decode("utf-8", errors="replace"), page_url)
        cache.set(cache_key, cover_url, timeout=86_400)
        return PublisherCover(cover_url, title, identifier) if cover_url else None

    def cover_download_link(self, page: str, page_url: str) -> str:
        """
        Extract and validate the publisher's downloadable cover link.

        Args:
            page: HTML from an official Pan Macmillan ISBN product page.
            page_url: Product page URL used to resolve a relative link.

        Returns:
            The HTTPS image URL, or an empty string when no trusted link exists.
        """
        anchors = re.finditer(r"<a\b([^>]*)>(.*?)</a\s*>", page, re.IGNORECASE | re.DOTALL)
        for anchor in anchors:
            attributes, contents = anchor.groups()
            label = unescape(strip_tags(contents)).casefold()
            if "download cover image" not in label:
                continue
            href = re.search(r"\bhref\s*=\s*(['\"])(.*?)\1", attributes, re.IGNORECASE | re.DOTALL)
            if href is None:
                continue
            image_url = urljoin(page_url, unescape(href.group(2)))
            parsed_url = urlsplit(image_url)
            if parsed_url.scheme == "https" and parsed_url.netloc == "dam.bibliolive.com" and parsed_url.path == "/macmillanaus/getimage.aspx":
                return image_url
        return ""
