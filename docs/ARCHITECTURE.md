# Project layout and application rules

This is a shared catalogue with separate reading sessions and shelves per user.
Views handle HTTP and rendering; services own reusable rules; provider modules
handle external data. Keep new provider calls out of ordinary page renders.

| Location | Responsibility |
| --- | --- |
| `library/models.py` | Shared books/authors and personal reading sessions/shelves |
| `library/views.py` | Dashboard, catalogue forms, reading forms, edition/cover selections |
| `library/author_views.py` | Author directory, profile sections, biography refresh |
| `library/stats_views.py` | Statistics presentation and chart/table contexts |
| `library/discovery_views.py` | One independent search source per HTTP request |
| `library/catalogue_views.py` | Reviewable metadata proposals and private local images |
| `library/profiles.py` | Browsing-profile selection and personal-edit ownership |
| `library/services/reading.py` | Page credit, progress and latest book ratings |
| `library/services/timeline.py` | Calendar geometry and inclusive reading intervals |
| `library/services/discovery.py` | Source coordination and independent failures |
| `library/services/catalogue.py` | Per-field provenance, protection, signed previews |
| `library/services/cover_storage.py` | Original preservation and image variants |
| `library/services/backups.py` | Consistent snapshots, integrity checks and offline restore |
| `library/openlibrary.py`, `covers.py`, `cover_sources.py` | Provider APIs and matching |
| `library/metadata.py` | Exact-ISBN metadata with field-level provider attribution |
| `library/goodreads_import.py` | Goodreads reconciliation, sessions and shelves |
| `library/management/commands/` | Imports, audits, maintenance and backup commands |
| `templates/library/partials/` | Reused cover, edition, metadata and author fragments |
| `static/discovery.js` | Progressive requests, cancellation, retries and deduplication |
| `library/tests/test_services.py` | Protection, consistency, discovery and recovery regressions |
| `requirements.in`, `requirements.txt` | Direct dependency ranges and validated deployment pins |
| `data/` | SQLite, immutable covers, disposable provider cache and private backups |

## Discovery

Identify renders immediately. The browser requests publishers/retailers, Google
Books and Open Library independently. Each source shows its own status and Retry
button; cover candidates appear as requests finish. Cover URLs are deduplicated
across sources, and only successfully loaded images become selectable. Edition
selection remains restricted to paperbacks. Cover discovery retains broad title
searches across editions and does not require an exact ISBN image.

The Add book lookup fetches metadata after the form appears, fills editable
fields, and then starts the same independent cover searches. Changes made while
the lookup is running are preserved. Completed form submissions do not repeat
network searches. Signed lookup data supplies provenance for values actually
retained from that lookup; manually changed values are marked as manual.

Gunicorn uses threads so several discovery requests can run while other pages
remain responsive. A source is still a synchronous request internally; provider
responses are shared in the persistent file cache. Cancelling a browser request
does not terminate an already executing provider call on the server. A future
job queue would be appropriate if the household grows or searches become much
larger; it is not required for the current independent-source design.

## Reading metrics

- Each completed session counts as one read, including rereads.
- A completed session credits the effective book length (manual override first),
  falling back to recorded progress only when the book length is unknown.
- Currently reading and did-not-finish sessions credit their recorded progress.
- Completed sessions display 100%; want-to-read displays 0%. Other percentages
  use recorded progress and are capped at 100%.
- Book/author/shelf averages use the latest eligible rating per distinct book;
  rereading a favourite does not multiply its weight in an average.
- Monthly/yearly charts use completion dates. Undated completed sessions remain
  in all-time totals but cannot be assigned to a calendar year.
- Longest-book cards contain distinct books. Timeline/history rows retain each
  reading session. The table and timeline can show household activity; selected
  reader statistics remain scoped to that reader.
- Historical cumulative lines continue through December. The current year's
  line stops at the current month. Each begins at its first month with data.

## Metadata and selected covers

`metadata_state` records the source and protection status of individual fields.
Historical values are labelled honestly as having an unknown historical source;
existing populated values are protected when the feature is introduced. Manual
corrections protect the affected field. The edit form can unlock individual
fields. Recorded page counts are always authoritative and are never applied
from refresh proposals.

Refresh is a preview, not an automatic update. Signed proposals bind provider
values to the exact book snapshot and expire after one hour. Applying a stale
proposal is rejected, and protected fields cannot be changed through tampering.
A proposal cannot delete a field by applying an empty provider value. An
explicit metadata save and author changes occur in the same transaction.

`cover_url` remains the selected source. `cover_storage` holds its preserved
content hash and dimensions. A separate maintenance process downloads that
specific image, retaining the original bytes and making WebP card/detail copies.
It never chooses a substitute. Display copies are bounded to 360 × 540 and
1,000 × 1,500 pixels without upscaling. The original is retained at its original
resolution. Files are published atomically and are immutable by content hash.

Until preservation succeeds the selected remote URL remains usable. Failed
images are retried after an hour. Changing a cover immediately stops use of the
previous local image; a download completing after a new choice cannot overwrite
that choice. Private image routes expose only the current cover variants, never
the data directory or API keys.

## Documentation and remaining cleanup

New Python modules/classes/functions use multiline docstrings, parameter and
return descriptions, type hints and no `-> None` annotations. Django migration
history is retained unchanged except for the new migration. Provider files and
older import commands still contain some long functions; extract these gradually
around actual changes rather than reshuffling the entire project at once.

Dependencies are pinned to the validated Docker environment in `requirements.txt`;
`requirements.in` records the intended direct dependency ranges. Update the pins
deliberately and run the regression checks before rebuilding.

The remaining `views.py` primarily contains catalogue and reading forms. Its
next natural split is dashboard versus book mutations. Match confidence logic
is still spread between Open Library and Google clients; keep provider-specific
rules there, and use services for decisions that affect saved catalogue data.
The shared template context dictionaries are presentation data, not alternate
book models.
