"""
Create verified SQLite and cover snapshots and restore them during maintenance.

Backups contain catalogue data and selected image files, never credentials or
provider caches. SQLite's backup API captures a consistent live database.
"""

import hashlib
import json
import os
import re
import sqlite3
import tempfile
import zipfile

from dataclasses import dataclass
from pathlib import Path

from django.conf import settings
from django.utils import timezone
from django.db import connections


@dataclass(frozen=True)
class BackupResult:
    """
    Describe a published or restored application backup.

    Args:
        path: Archive path.
        files: Number of checked files in the archive.
        created_at: ISO timestamp recorded in the manifest.

    Returns:
        Immutable outcome for management commands and worker logs.
    """

    path: Path
    files: int
    created_at: str


class LibraryBackups:
    """
    Manage bounded local backups without copying secrets or transient caches.

    Args:
        No construction parameters; paths come from Django configuration.

    Returns:
        Backup service with independent verification and offline restore support.
    """

    @staticmethod
    def directory() -> Path:
        """
        Resolve the persistent backup destination.

        Args:
            No parameters; settings supply the configured backup directory.

        Returns:
            Backup directory outside the source tree.
        """
        return Path(settings.LIBRARY_BACKUP_DIR)

    @staticmethod
    def checksum(path: Path) -> str:
        """
        Hash one file without loading the complete file into memory.

        Args:
            path: File whose backup integrity is being checked.

        Returns:
            SHA-256 digest of the file contents.
        """
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    def create(self, retain: int = 30) -> BackupResult:
        """
        Publish a consistent database snapshot with all immutable cover assets.

        Args:
            retain: Number of successful archives to retain; zero keeps all.

        Returns:
            Verified archive descriptor, after atomic publication and retention.
        """
        folder = self.directory()
        folder.mkdir(parents=True, exist_ok=True)
        created = timezone.now().isoformat()
        filename = f"library-{timezone.now().strftime('%Y%m%dT%H%M%S%fZ')}.zip"
        source = Path(settings.DATABASES["default"]["NAME"])
        if not source.is_file():
            raise ValueError("The catalogue database does not exist yet.")
        with tempfile.TemporaryDirectory(dir=folder) as temporary:
            working = Path(temporary)
            snapshot = working / "library.sqlite3"
            with sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30) as live:
                with sqlite3.connect(snapshot) as destination:
                    live.backup(destination)
            self.check_database(snapshot)
            files = {"library.sqlite3": snapshot}
            covers = Path(settings.DATA_DIR) / "covers"
            if covers.exists():
                for path in covers.iterdir():
                    if path.is_file() and self.valid_cover_name(path.name):
                        files[f"covers/{path.name}"] = path
            manifest = {"format": 1, "created_at": created, "files": {name: self.checksum(path) for name, path in files.items()}}
            archive = working / filename
            with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
                bundle.writestr("manifest.json", json.dumps(manifest, indent=2))
                for name, path in files.items():
                    bundle.write(path, name)
            self.verify(archive)
            destination = folder / filename
            os.replace(archive, destination)
        if retain > 0:
            backups = sorted(folder.glob("library-*.zip"), reverse=True)
            for old in backups[retain:]:
                old.unlink()
        return BackupResult(destination, len(files), created)

    @staticmethod
    def valid_cover_name(name: str) -> bool:
        """
        Accept only content-addressed cover originals and display variants.

        Args:
            name: Image filename from the local cover directory or archive.

        Returns:
            Whether the filename follows the immutable cover storage format.
        """
        return bool(re.fullmatch(r"[a-f0-9]{64}\.(?:card\.webp|detail\.webp|original\.[a-z0-9]+)", name))

    @staticmethod
    def check_database(path: Path) -> bool:
        """
        Validate SQLite integrity and the presence of the catalogue schema.

        Args:
            path: Snapshot or staged database file.

        Returns:
            True for a usable catalogue snapshot, otherwise raises ValueError.
        """
        with sqlite3.connect(path) as database:
            if database.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("The backup database failed SQLite integrity checks.")
            names = {row[0] for row in database.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if not {"library_book", "library_readingrecord", "auth_user"}.issubset(names):
                raise ValueError("The archive is not a library database.")
        return True

    def unpack_verified(self, archive: Path, destination: Path) -> dict[str, object]:
        """
        Stage an archive after checking paths, declared files, and checksums.

        Args:
            archive: Backup archive to inspect.
            destination: Empty staging directory for verified data.

        Returns:
            Parsed manifest after all checks succeed.
        """
        with zipfile.ZipFile(archive) as bundle:
            if len(bundle.namelist()) != len(set(bundle.namelist())):
                raise ValueError("The archive has duplicate filenames.")
            manifest = json.loads(bundle.read("manifest.json"))
            files = manifest.get("files", {})
            if manifest.get("format") != 1 or "library.sqlite3" not in files or set(bundle.namelist()) != set(files) | {"manifest.json"}:
                raise ValueError("The backup manifest does not describe the archive.")
            for name, expected in files.items():
                if name != "library.sqlite3" and not (name.startswith("covers/") and self.valid_cover_name(name.removeprefix("covers/"))):
                    raise ValueError("The archive contains an invalid file path.")
                target = destination / name
                target.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                with bundle.open(name) as incoming, target.open("wb") as outgoing:
                    for block in iter(lambda: incoming.read(1024 * 1024), b""):
                        outgoing.write(block)
                        digest.update(block)
                if digest.hexdigest() != expected:
                    raise ValueError(f"Backup checksum failed for {name}.")
        self.check_database(destination / "library.sqlite3")
        return manifest

    def verify(self, archive: Path) -> BackupResult:
        """
        Verify a backup without changing the active database or cover files.

        Args:
            archive: Archive selected for integrity verification.

        Returns:
            Descriptor of the completely verified backup.
        """
        with tempfile.TemporaryDirectory() as temporary:
            manifest = self.unpack_verified(archive, Path(temporary))
        return BackupResult(archive, len(manifest["files"]), manifest["created_at"])

    def restore(self, archive: Path) -> BackupResult:
        """
        Restore a verified archive while the web application and worker are stopped.

        Args:
            archive: Backup archive selected by the administrator.

        Returns:
            Restored archive descriptor after preserving a pre-restore backup.
        """
        self.create(retain=0)
        with tempfile.TemporaryDirectory(dir=settings.DATA_DIR) as temporary:
            working = Path(temporary)
            manifest = self.unpack_verified(archive, working)
            target_covers = Path(settings.DATA_DIR) / "covers"
            target_covers.mkdir(parents=True, exist_ok=True)
            if (working / "covers").exists():
                for image in (working / "covers").iterdir():
                    os.replace(image, target_covers / image.name)
            connections.close_all()
            target = Path(settings.DATABASES["default"]["NAME"])
            for suffix in ("-wal", "-shm"):
                Path(str(target) + suffix).unlink(missing_ok=True)
            os.replace(working / "library.sqlite3", target)
        return BackupResult(archive, len(manifest["files"]), manifest["created_at"])
