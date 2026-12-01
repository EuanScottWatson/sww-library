"""
Preserve selected cover originals and create bounded display variants locally.

The source URL remains catalogue metadata. Immutable files use content hashes,
so backups and readers can safely access them during new cover downloads.
"""

import hashlib
import io
import os
import time
import tempfile

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.conf import settings
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError

from library.models import Book


class CoverRedirectHandler(HTTPRedirectHandler):
    """
    Keep cover download redirects on the same approved public image providers.

    Args:
        No construction parameters.

    Returns:
        A redirect handler that rejects unexpected download destinations.
    """

    def redirect_request(self, request: Request, response: object, code: int, message: str, headers: object, new_url: str) -> Request | None:
        """
        Validate a redirected image destination before following it.

        Args:
            request: Original image request.
            response: Provider response stream.
            code: HTTP redirect status.
            message: HTTP status message.
            headers: Response headers.
            new_url: Redirect destination.

        Returns:
            Approved redirected request, or raises ValueError for other hosts.
        """
        if not CoverStorage.allowed_url(new_url):
            raise ValueError(f"The cover provider redirected to unsupported host {urlsplit(new_url).hostname}.")
        return super().redirect_request(request, response, code, message, headers, new_url)


@dataclass(frozen=True)
class StoredCover:
    """
    Describe preserved image files and their source resolution.

    Args:
        source: Selected provider URL.
        digest: Content hash used as the immutable file prefix.
        width: Original image width.
        height: Original image height.
        original: Filename of the preserved original.

    Returns:
        Metadata for rendering local variants without further downloads.
    """

    source: str
    digest: str
    width: int
    height: int
    original: str


class CoverStorage:
    """
    Store selected covers independently of interactive page requests.

    Args:
        No construction parameters; paths come from Django settings.

    Returns:
        Storage service shared by the worker and manual preservation command.
    """

    HOSTS = {"covers.openlibrary.org", "books.google.com", "m.media-amazon.com", "images-na.ssl-images-amazon.com", "images-eu.ssl-images-amazon.com", "pictures.abebooks.com", "dam.bibliolive.com", "ik.imagekit.io", "i.harperapps.com", "irishresistancebooks.com"}
    MAX_BYTES = 12_000_000

    @staticmethod
    def allowed_url(url: str) -> bool:
        """
        Restrict background downloads to established public cover hosts.

        Args:
            url: Selected image URL.

        Returns:
            Whether the URL uses HTTPS and an approved host without credentials.
        """
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        approved = host in CoverStorage.HOSTS or host == "archive.org" or host.endswith(".archive.org")
        return parsed.scheme == "https" and approved and parsed.port in (None, 443) and not parsed.username and not parsed.password

    @staticmethod
    def directory() -> Path:
        """
        Locate the private directory holding originals and generated variants.

        Args:
            No parameters; the path is configured by Django.

        Returns:
            Directory path inside persistent application data.
        """
        return Path(settings.DATA_DIR) / "covers"

    def preserve(self, source: str) -> StoredCover:
        """
        Download and decode one selected cover, retaining its exact original.

        Args:
            source: Selected provider URL or the verified bundled cover path.

        Returns:
            Stored cover descriptor; raises on unavailable or invalid images.
        """
        if source == "/static/covers/9781783291182-hard-case-crime.jpg":
            data = (settings.BASE_DIR / "static/covers/9781783291182-hard-case-crime.jpg").read_bytes()
        else:
            if not self.allowed_url(source):
                raise ValueError("This image host is not supported for local preservation.")
            opener = build_opener(CoverRedirectHandler())
            with opener.open(Request(source, headers={"User-Agent": "SWW-Library/0.4"}), timeout=15) as response:
                data = response.read(self.MAX_BYTES + 1)
        if len(data) > self.MAX_BYTES:
            raise ValueError("The cover image exceeds the download size limit.")
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 30_000_000 or image.width < 2 or image.height < 2:
                raise ValueError("The provider returned an invalid cover size.")
            image.load()
            original_format = image.format or "jpeg"
            image = ImageOps.exif_transpose(image).convert("RGB")
            digest = hashlib.sha256(data).hexdigest()
            original = f"{digest}.original.{original_format.lower()}"
            folder = self.directory()
            folder.mkdir(parents=True, exist_ok=True)
            self.write_atomic(folder / original, data)
            for variant, size in (("card", (360, 540)), ("detail", (1000, 1500))):
                display = image.copy()
                display.thumbnail(size, Image.Resampling.LANCZOS)
                buffer = io.BytesIO()
                display.save(buffer, format="WEBP", quality=90, method=4)
                self.write_atomic(folder / f"{digest}.{variant}.webp", buffer.getvalue())
            return StoredCover(source, digest, image.width, image.height, original)

    @staticmethod
    def write_atomic(path: Path, data: bytes) -> Path:
        """
        Publish an immutable image without exposing a partially written file.

        Args:
            path: Final file path.
            data: Complete image bytes.

        Returns:
            Final path after an atomic replacement.
        """
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
            temporary.write(data)
            temporary_name = temporary.name
        try:
            os.replace(temporary_name, path)
        finally:
            Path(temporary_name).unlink(missing_ok=True)
        return path

    def save_book(self, book: Book) -> bool:
        """
        Preserve a selected cover and attach it only if the selection is unchanged.

        Args:
            book: Catalogue book whose current source needs preservation.

        Returns:
            True when the local cover is ready; False after a recorded failure.
        """
        source = book.cover_url
        try:
            stored = self.preserve(source)
            state = {"source": source, "digest": stored.digest, "original": stored.original, "width": stored.width, "height": stored.height, "saved_at": timezone.now().isoformat()}
            Book.objects.filter(pk=book.pk, cover_url=source).update(cover_storage=state)
            return True
        except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
            state = {"source": source, "error": "Cover preservation failed; the selected URL is still used.", "retry_after": time.time() + 3600}
            Book.objects.filter(pk=book.pk, cover_url=source).update(cover_storage=state)
            return False

    def run_pending(self, limit: int = 10) -> tuple[int, int]:
        """
        Preserve a bounded batch without retrying failing providers continuously.

        Args:
            limit: Maximum number of downloads during this batch.

        Returns:
            Counts of successfully stored and failed covers.
        """
        saved = failed = 0
        for book in Book.objects.exclude(cover_url="").iterator():
            state = book.cover_storage
            if state.get("source") == book.cover_url:
                digest = state.get("digest")
                files_exist = digest and all((self.directory() / f"{digest}.{variant}.webp").is_file() for variant in ("card", "detail"))
                if files_exist or state.get("retry_after", 0) > time.time():
                    continue
            if self.save_book(book):
                saved += 1
            else:
                failed += 1
            if saved + failed >= limit:
                break
        return saved, failed
