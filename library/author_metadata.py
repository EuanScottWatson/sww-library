"""
Find exact-name author biographies in Wikipedia through Wikimedia's API.
"""

import calendar
import json
import re

from dataclasses import dataclass
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from .openlibrary import normalise


@dataclass(frozen=True)
class AuthorBiography:
    """
    Hold an exact Wikipedia match for one catalogue author.

    Args:
        name: Name returned by the Wikipedia summary endpoint.
        text: Short biography extract from the matched article.
        url: Canonical article URL used as an attribution link.
        photo_url: Thumbnail URL for the article's representative image.
        birth_date: Birth date sourced from the linked Wikidata record, if known.
        death_date: Death date sourced from the linked Wikidata record, if known.
        wikidata_photo_url: Portrait sourced from the linked Wikidata record, if known.

    Returns:
        An immutable author biography with its source reference.
    """

    name: str
    text: str
    url: str
    photo_url: str
    birth_date: str
    death_date: str
    wikidata_photo_url: str


@dataclass(frozen=True)
class WikipediaAuthorLookup:
    """
    Search public Wikipedia article titles for exact author names.

    Args:
        user_agent: Identifying HTTP user agent for Wikimedia requests.

    Returns:
        An author lookup service with no credentials or local state.
    """

    user_agent: str = "SWW-Library/0.3 (personal book metadata lookup)"

    def request_json(self, url: str) -> dict[str, Any]:
        """
        Fetch one Wikimedia JSON resource.

        Args:
            url: Complete Wikimedia API URL.

        Returns:
            Decoded JSON response.
        """
        request = Request(url, headers={"User-Agent": self.user_agent})
        try:
            with urlopen(request, timeout=15) as response:
                return json.load(response)
        except HTTPError as exc:
            raise OSError(f"Wikimedia returned HTTP {exc.code}.") from exc
        except URLError as exc:
            raise OSError("Wikimedia could not be reached.") from exc

    def find_biography(self, author_name: str) -> AuthorBiography | None:
        """
        Return a short biography from an exactly matching article title.

        Args:
            author_name: Catalogue author name to search.

        Returns:
            Exact-name article biography, or None when the match is missing or ambiguous.
        """
        article_url = "https://en.wikipedia.org/w/api.php?" + urlencode({
            "action": "query", "prop": "extracts|pageprops|info|pageimages", "exintro": 1,
            "explaintext": 1, "titles": author_name, "redirects": 1,
            "inprop": "url", "piprop": "thumbnail", "pithumbsize": 700,
            "pilicense": "free", "format": "json",
        })
        response = self.request_json(article_url)
        pages = response.get("query", {}).get("pages", {})
        page = next(iter(pages.values()), {})
        if page.get("missing") or normalise(page.get("title")) != normalise(author_name):
            return None
        if "disambiguation" in page.get("pageprops", {}):
            return None
        text = page.get("extract", "").strip()
        link = page.get("fullurl", "")
        photo_url = page.get("thumbnail", {}).get("source", "")
        entity_id = page.get("pageprops", {}).get("wikibase_item", "")
        birth_date, death_date, wikidata_photo_url = self.find_life_data(entity_id) if entity_id else ("", "", "")
        if not link or not (text or photo_url or wikidata_photo_url):
            return None
        return AuthorBiography(
            page.get("title", author_name), text, link, photo_url, birth_date, death_date, wikidata_photo_url,
        )

    def find_life_data(self, entity_id: str) -> tuple[str, str, str]:
        """
        Read an author's life dates and portrait reference from Wikidata.

        Args:
            entity_id: Wikidata entity identifier linked from the exact Wikipedia page.

        Returns:
            Birth date, death date, and portrait URL, empty when data is absent.
        """
        if not re.fullmatch(r"Q\d+", entity_id):
            return "", "", ""
        entity_url = f"https://www.wikidata.org/wiki/Special:EntityData/{entity_id}.json"
        response = self.request_json(entity_url)
        claims = response.get("entities", {}).get(entity_id, {}).get("claims", {})
        photo_claims = claims.get("P18", [])
        photo_statement = next((item for item in photo_claims if item.get("rank") == "preferred"), None)
        if photo_statement is None and photo_claims:
            photo_statement = photo_claims[0]
        photo_name = photo_statement.get("mainsnak", {}).get("datavalue", {}).get("value", "") if photo_statement else ""
        photo_url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(photo_name)}?width=700" if photo_name else ""
        return (
            self._format_wikidata_date(claims.get("P569")),
            self._format_wikidata_date(claims.get("P570")),
            photo_url,
        )

    @staticmethod
    def _format_wikidata_date(claims: list[dict[str, Any]] | None) -> str:
        """
        Format the preferred Wikidata time value as a readable date.

        Args:
            claims: Wikidata statement list for a date property.

        Returns:
            A day-month-year, month-year, or year string; empty when no date is available.
        """
        if not claims:
            return ""
        statement = next((item for item in claims if item.get("rank") == "preferred"), claims[0])
        time_value = statement.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("time", "")
        match = re.fullmatch(r"[+-](\d{4,})-(\d{2})-(\d{2})T.*", time_value)
        if not match:
            return ""
        year, month, day = map(int, match.groups())
        if year <= 0:
            return ""
        precision = statement.get("mainsnak", {}).get("datavalue", {}).get("value", {}).get("precision", 9)
        if precision >= 11:
            return f"{day} {calendar.month_name[month]} {year}"
        if precision == 10:
            return f"{calendar.month_name[month]} {year}"
        return f"{year}"
