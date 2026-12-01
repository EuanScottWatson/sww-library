"""
Render reading ratings and Open Library descriptions.
"""

import re

from datetime import date, datetime

from django import template
from django.utils.html import format_html, format_html_join


register = template.Library()


@register.filter
def uk_date(value: date | str | None) -> str:
    """
    Render a complete date string using day/month/year order.

    Args:
        value: Python date or ISO date string to format.

    Returns:
        Date as dd/mm/yyyy, or the unchanged partial source value.
    """
    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")
    if isinstance(value, str):
        try:
            return date.fromisoformat(value).strftime("%d/%m/%Y")
        except ValueError:
            for date_format in ("%d %B %Y", "%d %b %Y"):
                try:
                    return datetime.strptime(value, date_format).strftime("%d/%m/%Y")
                except ValueError:
                    continue
            for date_format in ("%B %Y", "%b %Y"):
                try:
                    return datetime.strptime(value, date_format).strftime("%m/%Y")
                except ValueError:
                    continue
            return value
    return ""


@register.filter
def rating_stars(value: int | None) -> str:
    """
    Turn a ten point rating into five full, half, or empty stars.

    Args:
        value: A stored rating out of ten.

    Returns:
        Safe HTML containing an accessible star rating.
    """
    if value is None:
        return ""
    rating = max(0, min(int(value), 10))
    stars = [("full" if index * 2 + 2 <= rating else "half" if index * 2 + 1 == rating else "empty",)
             for index in range(5)]
    icons = format_html_join("", '<span class="star {}">★</span>', stars)
    return format_html('<span class="stars" role="img" aria-label="{} out of 5 stars">{}</span>', rating / 2, icons)


@register.filter
def render_synopsis(value: str) -> str:
    """
    Format description paragraphs and lists while removing catalogue notes.

    Args:
        value: Plain text description supplied by Open Library.

    Returns:
        Escaped HTML with a collapsible section for longer descriptions.
    """
    lines = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks = []
    paragraph = []
    list_items = []

    def flush() -> int:
        """
        Append any pending paragraph or list to the rendered blocks.

        Args:
            No parameters.

        Returns:
            Number of rendered blocks added from pending text.
        """
        before = len(blocks)
        if paragraph:
            blocks.append(format_html("<p>{}</p>", " ".join(paragraph)))
            paragraph.clear()
        if list_items:
            items = format_html_join("", "<li>{}</li>", ((item,) for item in list_items))
            blocks.append(format_html("<ul>{}</ul>", items))
            list_items.clear()
        return len(blocks) - before

    for line in lines:
        line = line.strip()
        if re.fullmatch(r"-{5,}", line) or line.lower() == "contains:":
            break
        if line.lower() in ("--jacket", "—jacket"):
            continue
        if not line:
            flush()
        elif re.match(r"^[-–]\s*\S", line):
            if paragraph:
                blocks.append(format_html("<p>{}</p>", " ".join(paragraph)))
                paragraph.clear()
            list_items.append(re.sub(r"^[-–]\s*", "", line))
        else:
            if list_items:
                flush()
            paragraph.append(line)
    flush()
    if not blocks:
        return ""
    initial = format_html_join("", "{}", ((block,) for block in blocks[:2]))
    if len(blocks) <= 2:
        return initial
    remaining = format_html_join("", "{}", ((block,) for block in blocks[2:]))
    return format_html('{}<details><summary>Show full description</summary>{}</details>', initial, remaining)
