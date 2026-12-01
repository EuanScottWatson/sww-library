"""
Build the shared calendar axis and inclusive reading intervals for statistics.
"""

from calendar import month_abbr
from dataclasses import dataclass
from datetime import date

from django.utils import timezone

from library.models import Author, ReadingRecord


@dataclass(frozen=True)
class TimelineMonth:
    """
    Mark one month on the horizontally scrollable reading timeline.

    Args:
        label: Month label shown in the timeline header.
        offset: Pixel distance from the beginning of the date range.
        year_start: Whether this month begins a new calendar year.

    Returns:
        Immutable header marker for the reading timeline.
    """

    label: str
    offset: int
    year_start: bool


@dataclass(frozen=True)
class TimelineRead:
    """
    Place one reading event on the shared date axis.

    Args:
        book_id: Catalogue book identifier for the row link.
        title: Book title shown beside its bar.
        authors: Author profiles shown as links under the title.
        reader: Reading profile name.
        user_id: Reading profile identifier for the book link.
        started_on: Recorded reading start date.
        finished_on: Recorded finish date, or today's date while reading.
        ongoing: Whether this is the currently reading event.
        duration_days: Inclusive number of calendar days in this reading event.
        offset: Pixel distance to the beginning of its bar.
        width: Pixel width representing the reading interval.

    Returns:
        Immutable timeline bar and label for one reading event.
    """

    book_id: int
    title: str
    authors: list[Author]
    reader: str
    user_id: int
    started_on: date
    finished_on: date
    ongoing: bool
    duration_days: int
    offset: int
    width: int


@dataclass(frozen=True)
class ReadingTimeline:
    """
    Hold the shared axis and every read shown in the Gantt-style view.

    Args:
        width: Total width of the scrollable date track in pixels.
        months: Calendar markers along the date axis.
        reads: Reading events sorted from newest to oldest.

    Returns:
        Display-ready timeline data for the statistics page.
    """

    width: int
    months: list[TimelineMonth]
    reads: list[TimelineRead]


def build_reading_timeline(records: list[ReadingRecord]) -> ReadingTimeline:
    """
    Position household reading events using their recorded calendar dates.

    Args:
        records: Completed and ongoing reading records with books and users.

    Returns:
        Shared month axis and one bar per read, including rereads.
    """
    today = timezone.localdate()
    dated = [record for record in records if record.started_on or record.finished_on]
    if not dated:
        return ReadingTimeline(0, [], [])
    earliest = min(record.started_on or record.finished_on for record in dated)
    latest = max(record.finished_on or today for record in dated)
    first_month = date(earliest.year, earliest.month, 1)
    month = first_month
    markers = []
    pixels_per_day = 2
    while month <= latest:
        markers.append(TimelineMonth(
            label=f"{month_abbr[month.month]} '{str(month.year)[2:]}",
            offset=(month - first_month).days * pixels_per_day,
            year_start=month.month == 1,
        ))
        month = date(month.year + (month.month == 12), month.month % 12 + 1, 1)
    width = (month - first_month).days * pixels_per_day
    reads = []
    for record in dated:
        started = record.started_on or record.finished_on
        finished = record.finished_on or today
        if finished < started:
            finished = started
        reads.append(TimelineRead(
            book_id=record.book_id, title=record.book.title,
            authors=list(record.book.authors.all()),
            reader=record.user.first_name or record.user.username, user_id=record.user_id,
            started_on=started, finished_on=finished,
            ongoing=record.status == ReadingRecord.Status.READING,
            duration_days=(finished - started).days + 1,
            offset=(started - first_month).days * pixels_per_day,
            width=max(4, (finished - started).days * pixels_per_day + 2),
        ))
    reads.sort(key=lambda item: (item.started_on, item.finished_on, item.title), reverse=True)
    return ReadingTimeline(width, markers, reads)

