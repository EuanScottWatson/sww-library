# The SWW Library

Household book catalogue and reading tracker. The dashboard and statistics show
completed reading records, including rereads. The catalogue can be filtered by
repeat authors and personal shelves, and displays each profile's latest rating as five
stars. The catalogue opens with the most recently finished books and can be
sorted by title, author, rating, first publication year, or page count. Book
detail pages let readers edit catalogue metadata and choose paperback editions
and covers. Author names link to profiles with biography sources, reader
statistics, and the books read by that author.

Use **Add book** to look up a paperback ISBN and prefill editable details such
as the title, author, page count, first publication year, publisher, and
description when metadata is available. The first publication year comes from
the Open Library work record where available, rather than the selected
paperback's release date. Cover choices come from Open Library, Google Books, ISBN based
retailer images, and supported publisher pages. Choose the image to display
independently of the selected edition. Correct or add missing fields before
saving; a page count you enter yourself wins over the lookup. Edit details on
the book page later, including its description and author list. A book detail page can add another
reading record or edit an existing one. The dashboard shows in-progress books
as cover cards with an **Update reading** button. Saved reading dates and
progress appear in the edit form. The statistics page includes a scrollable
timeline of dated reads and rereads.

To replace edition dates already in the catalogue with original years from a
Goodreads export, preview the updates and then apply them:

```bash
.venv/bin/python manage.py backfill_first_publication_years /path/to/goodreads_library_export.csv
.venv/bin/python manage.py backfill_first_publication_years /path/to/goodreads_library_export.csv --apply
```

Matched books without an original year in the export have that year cleared.
Catalogue books absent from the export are reported and left unchanged.

Development run command:

```bash
.venv/bin/python manage.py runserver 0.0.0.0:3000
```

## Run with Docker

The web container runs Gunicorn with threaded workers, serves static files, and
migrates SQLite on startup. A maintenance container preserves selected covers
and creates daily verified backups. Persistent data stays in the host `data/`
directory.

```bash
cp .env.example .env
```

Set a long random `DJANGO_SECRET_KEY` in `.env`. The Google Books key can stay
in `data/google_books_api_key`, or be set as `GOOGLE_BOOKS_API_KEY` in `.env`.
Then start the service:

```bash
docker compose up -d --build
```

The app is available on port 3000 by default. Set `LIBRARY_PORT` in `.env` if
that port is already used. Create the first administrator
with `docker compose exec library python manage.py createsuperuser`. Sign in at
`/admin/` to create a separate username and password for the second reader, then
share the app address and those credentials. Both accounts can use the shared
household catalogue and select either reader's history. For remote access, put
the service behind a private VPN or a TLS reverse proxy, then update
`DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS` in `.env` to match the
address used by the browser.
Set `DJANGO_SECURE_COOKIES=true` for HTTPS access. Keep it false for direct
local HTTP access.

For Tailscale access, connect this host and each phone or laptop to the same
tailnet. Add the host's Tailscale IP or MagicDNS name to `DJANGO_ALLOWED_HOSTS`,
then open `http://<tailscale-ip>:<library-port>/` on the other device. For a
private HTTPS address, enable Tailscale Serve for the host and run
`tailscale serve --bg http://127.0.0.1:<library-port>`. Add that HTTPS origin
to `DJANGO_CSRF_TRUSTED_ORIGINS`.

The SQLite database is stored in `data/library.sqlite3`. Selected cover originals
and display variants live in `data/covers/`. Daily archives include both. See
[backup and restore instructions](docs/BACKUPS.md).

## Import Goodreads reading history and shelves

The Goodreads CSV supplies book IDs, ISBNs, reading status, ratings, and shelf
membership. Its account export supplies individual reading-session start and
finish dates. Preview the match decisions before applying an updated export:

```bash
.venv/bin/python manage.py import_goodreads /path/to/goodreads_library_export.csv --sessions /path/to/reading_sessions.json --dry-run
.venv/bin/python manage.py import_goodreads /path/to/goodreads_library_export.csv --sessions /path/to/reading_sessions.json
```

Both commands write `data/goodreads-import-report.json`. Existing books retain
their recorded page counts, custom page corrections, and displayed covers. New
books use the CSV page count. Goodreads ISBNs update existing books unless an
edition was selected manually. The import replaces Goodreads reading dates,
using the first day when a session supplies only a month. It adds rereads as
separate records and creates per-reader custom shelves. Shelf
names such as `rebecca` remain shelf names; they are not treated as account
names. The library shelf menu filters the selected reader's books, and each book
page can change that reader's shelf membership.

## Reconcile the original reading export

The original PyMongo export is a Python style list of reading events. Import it
with:

```bash
.venv/bin/python manage.py import_pymongo_books /path/to/book.txt
```

The command searches Open Library using the source title and author, then ranks
paperback editions by title, author, page count, and publication year. An
existing source ISBN is accepted only when its Open Library edition is marked
as paperback. Strong matches add an ISBN, cover, and work identifier. Records without a strong match keep their
source title, author, year, page count, rating, and reading history; they appear
in `data/import-report.json` for review. The command preserves existing reading
records and supports `--dry-run` and `--limit N`.

The source export's page counts are authoritative. Selecting an edition changes
its ISBN, displayed edition cover, and publisher, but does not replace the recorded page count.
The only way to change the displayed page count is to enter a custom count.
Manually chosen covers are locked against later cover upgrade commands and
import reconciliation. Existing nonempty covers are also protected when the
cover lock migration is applied.

For a catalogue imported before paperback filtering was added, run:

```bash
.venv/bin/python manage.py reconcile_paperbacks /path/to/book.txt
```

This checks the existing work IDs for paperback editions, restores the source
page counts, and leaves manually chosen editions untouched. The result is in
`data/paperback-reconcile-report.json`.

Use **Identify / change edition** on a book detail page to inspect paperback
ISBN editions across matching work records in one deduplicated list. Cover
search searches matching works and editions separately, so a cover can be chosen
without changing the ISBN or page count. If Open Library has no binding data for an exact ISBN, the edition picker asks
you to confirm that it is your paperback. Editions marked as hardback or digital
are excluded. Metadata suggestions are reviewed separately, field by field. Manually chosen editions are kept
when the importer runs again. The page count can be overridden while choosing
an edition or later on the book detail page; the correction also feeds into
reading statistics. This does not change the reading records.

Personal shelves supply browsing categories. Provider genres are not imported.

`fill_missing_covers` adds images to books without a cover URL. By default it
uses Google Books and requires `GOOGLE_BOOKS_API_KEY` or a key in
`data/google_books_api_key`. It checks the exact ISBN when known, or matches the
title and author. New Google images must be at least 700 × 1,050 pixels. It
changes only cover URLs and writes `data/cover-report.json`.
Use `--limit N` for a smaller pass. Open Library work covers remain available
with `--provider openlibrary`.

To fill blank descriptions, covers, and publisher details from Google
Books, run `python manage.py enrich_missing_metadata`. The command only fills
empty fields and writes a report to `data/metadata-enrichment-report.json`; it
never changes ISBNs, page counts, or reading history. Pass `--limit N` to
process a smaller set.

To fill blank author biographies with exact-title Wikipedia matches, run
`python manage.py enrich_author_bios`. The command saves the article link with
each biography and writes `data/author-bio-report.json`. Wikimedia requests are
spaced out to respect rate limits; `--retry-errors` retries only provider
errors from the previous report.

`python manage.py audit_cover_quality` checks existing Google Books and hosted
cover URLs against the 700 × 1,050 pixel minimum and writes
`data/cover-quality-report.json`. It does not inspect Open Library cover URLs
in bulk and does not alter book records.

`python manage.py upgrade_google_covers` uses that audit report to replace
small Google thumbnails, removing a thumbnail when no larger match is found.
`python manage.py upgrade_openlibrary_covers` checks stored paperback ISBNs
against Google Books and replaces an Open Library cover only when the image
matches that exact ISBN and meets the same size requirement.

## Provider caching and editing ownership

Provider JSON and publisher lookups use a file cache in `data/provider-cache`.
Docker workers share these cached responses, and restarts retain them until
expiry. Set `DJANGO_CACHE_DIR` to override its location. This cache is disposable;
exclude it from database backups and never serve its files as public media.
A first lookup can still be slow when upstream providers are slow.

Profile selection lets household members browse each other's history. Personal
reading edits and shelf changes belong to the signed-in account, regardless of
profile query parameters. Catalogue details remain shared between readers.
Manual changes to cover URLs lock those covers against metadata updates;
changing an ISBN clears stale Open Library identifiers and locks the edition.

## Structure and reading rules

See [the project architecture](docs/ARCHITECTURE.md) for module responsibilities,
discovery behaviour, metadata protection, and statistics definitions. Metadata
suggestions are reviewed field by field on the book's **Review metadata
suggestions** page. **Edit book details** controls protection for each field.
Existing populated catalogue values start protected; page counts remain
reader-authoritative.

Identify and Add book render immediately and use independent source requests.
Use a source's Retry button if it fails. Selected covers are preserved locally
by maintenance, without changing your selected URL or substituting an image.

Run the focused regression checks when changing these shared rules:

```bash
.venv/bin/python manage.py test library.tests
.venv/bin/python manage.py check
.venv/bin/python manage.py makemigrations --check --dry-run
```

## Phone support

Safari uses compact navigation, touch-sized forms and tap-accessible chart details.
For iPhone home-screen setup and access notes, see [Phone support](docs/PHONE_SUPPORT.md).

## iPhone app

The SwiftUI iPhone app is in `ios-native/`. It provides native library and author
browsing; book and author details, statistics, adding books by ISBN, reading
records, shelves, and metadata/cover tools use the existing website within the
app. Sign in with the same household account as the website. The server address
can be changed in the app's settings; the default is the home server on port
3002. Away from home, connect to the private network and configure an address
accepted by Django's host and CSRF settings. HTTP is permitted for the two
preconfigured home and Tailscale addresses; use HTTPS for other addresses.

The GitHub Actions workflow **Build Swift iPhone app** generates the Xcode
project with XcodeGen and builds an unsigned IPA artifact, suitable for the
same sideloading workflow as the other household apps. The artifact is uploaded
before the simulator tests run; check that the complete workflow passed before
using it. Tests use a disposable database and a deterministic ISBN provider.
To build locally on a Mac,
install XcodeGen, run `xcodegen generate --spec ios-native/project.yml`, and open
`ios-native/LibraryNative.xcodeproj`. The running Django service must include
the mobile endpoints before native browsing will work.
