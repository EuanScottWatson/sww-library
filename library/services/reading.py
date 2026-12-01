"""
Define consistent page credit, progress, and rating rules across the application.

Completed sessions count independently, including rereads. Their page credit
uses the authoritative effective book length; unfinished sessions use recorded
progress. Ratings for book averages use the latest eligible rating per book.
"""

from collections.abc import Iterable

from library.models import ReadingRecord


class ReadingMetrics:
    """
    Calculate reading values without changing books or reading records.

    Args:
        No construction parameters; methods accept reading records.

    Returns:
        Shared calculations used by dashboards, history, and author summaries.
    """

    @staticmethod
    def pages(record: ReadingRecord) -> int:
        """
        Credit one session using its status and authoritative book length.

        Args:
            record: Reading session with its related book loaded.

        Returns:
            Book length for completed reads, or recorded progress otherwise.
        """
        if record.status == ReadingRecord.Status.READ:
            total = record.book.effective_page_count
            return total if total is not None else (record.current_page or 0)
        return record.current_page or 0

    @staticmethod
    def progress(record: ReadingRecord) -> int | None:
        """
        Calculate the displayed completion percentage for a session.

        Args:
            record: Reading session with its related book loaded.

        Returns:
            Completion percentage, or None when the total is unknown.
        """
        return ReadingMetrics.progress_values(record.status, record.current_page, record.book.effective_page_count)

    @staticmethod
    def progress_values(status: str, current_page: int | None, total_pages: int | None) -> int | None:
        """
        Calculate completion from values used by annotated catalogue queries.

        Args:
            status: Reading status for the selected reader.
            current_page: Last recorded progress, when present.
            total_pages: Authoritative effective book length, when known.

        Returns:
            Completion percentage, or None for unknown unfinished book lengths.
        """
        if status == ReadingRecord.Status.READ:
            return 100
        if status == ReadingRecord.Status.WANT:
            return 0
        return min(100, round((current_page or 0) * 100 / total_pages)) if total_pages else None

    @staticmethod
    def latest_ratings(records: Iterable[ReadingRecord]) -> dict[int, int]:
        """
        Select the latest eligible rating for each distinct book.

        Args:
            records: Sessions for one reader; their input order is irrelevant.

        Returns:
            Book identifiers mapped to ratings out of ten.
        """
        ordered = sorted(records, key=lambda record: (
            record.finished_on.isoformat() if record.finished_on else "",
            record.pk or 0,
        ), reverse=True)
        ratings: dict[int, int] = {}
        for record in ordered:
            if record.status in (ReadingRecord.Status.READ, ReadingRecord.Status.DNF) and record.rating:
                ratings.setdefault(record.book_id, record.rating)
        return ratings

    @staticmethod
    def average(records: Iterable[ReadingRecord]) -> float | None:
        """
        Calculate an average over distinct books using their latest ratings.

        Args:
            records: Eligible sessions for the chosen reader and scope.

        Returns:
            Mean rating rounded to one decimal, or None when no rating exists.
        """
        ratings = ReadingMetrics.latest_ratings(records).values()
        return ReadingMetrics.average_values(ratings)

    @staticmethod
    def average_values(ratings: Iterable[int]) -> float | None:
        """
        Calculate a rounded average for already deduplicated book ratings.

        Args:
            ratings: One eligible rating per distinct book in the chosen scope.

        Returns:
            Mean out of ten rounded to one decimal, or None without ratings.
        """
        values = list(ratings)
        return round(sum(values) / len(values), 1) if values else None
