# Backup and recovery

The maintenance container creates a verified snapshot once per local calendar
day. It also stores selected covers outside web requests. Both services share
the persistent `data/` directory. Backups are stored in `data/backups/`; the
latest 30 successful archives are retained by default. Change
`LIBRARY_BACKUP_RETAIN` in `.env` to adjust this, or use 0 to keep all archives.

Each archive contains a consistent SQLite snapshot, all preserved cover files,
and a SHA-256 manifest. Credentials, API keys and provider caches are excluded.
SQLite integrity, file paths and every checksum are verified before an archive
is published. Retention happens only after a new backup succeeds.

Create an extra live snapshot:

```bash
docker compose exec library python manage.py backup_library
```

Verify an archive without changing the running app:

```bash
docker compose exec library python manage.py backup_library --verify /app/data/backups/ARCHIVE.zip
```

Local development uses the same commands with `.venv/bin/python manage.py`.
The maintenance loop can run separately with
`.venv/bin/python manage.py library_maintenance`.

## Restore

Restore is a maintenance operation. Stop both containers before replacing the
database so neither a browser save nor a maintenance task can write during the
restore. The `--services-stopped` flag is an operator assertion; the command
cannot independently detect every possible local development server.

```bash
docker compose stop library maintenance
docker compose run --rm --no-deps --entrypoint python library manage.py restore_library /app/data/backups/ARCHIVE.zip --apply --services-stopped
docker compose up -d
```

Without `--apply`, `restore_library` only verifies the archive. Applying a
restore first makes an extra backup of the current catalogue, stages and checks
the selected archive, restores its cover assets, and then atomically replaces
the stopped SQLite database. The normal application startup applies any newer
migrations after restoring an older schema. Restoring newer backups into older
application code is not supported.

The original verified Hard Case Crime image is bundled with the application;
its preserved copy is also included once maintenance processes it. Covers
selected remotely but not successfully downloaded cannot be included as files
until the provider becomes available.

These backups are on the same disk as the application. Copy `data/backups/` to
another device or your homelab backup destination to recover from disk failure.
Do not expose that directory through a web server: it contains personal reading
history and account password hashes.
