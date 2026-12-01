"""Server-side adapter for the Twitch app token and IGDB v4 API."""

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from django.core.cache import cache


class CatalogUnavailable(Exception):
    """The catalog cannot currently serve the request."""


class _NoRedirect(HTTPRedirectHandler):
    # Neither upstream endpoint requires redirects. Keep credentials on its origin.
    def redirect_request(self, *args):
        return None


_http = build_opener(_NoRedirect)
_months = (
    "Январь", "Февраль", "Март", "Апрель", "Май", "Июнь",
    "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь",
)
_release_fields = ("date", "date_format.format", "human", "y", "m")


def _read(request):
    with _http.open(request, timeout=5) as response:
        body = response.read(1_000_001)
    if len(body) > 1_000_000:
        raise CatalogUnavailable("Слишком большой ответ каталога")
    return json.loads(body)


def _fetch(endpoint, statement):
    client = os.environ.get("IGDB_CLIENT_ID", "").strip()
    secret = os.environ.get("IGDB_CLIENT_SECRET", "").strip()
    if not client or not secret:
        raise CatalogUnavailable("Каталог пока не подключён")
    token_key = "igdb:token:" + hashlib.sha256(client.encode()).hexdigest()
    for attempt in range(2):
        token = cache.get(token_key)
        if not token:
            grant = urlencode(dict(client_id=client, client_secret=secret,
                                   grant_type="client_credentials")).encode()
            payload = _read(Request("https://id.twitch.tv/oauth2/token", data=grant))
            token = payload["access_token"]
            cache.set(token_key, token, max(1, int(payload["expires_in"]) - 120))
        request = Request(
            "https://api.igdb.com/v4/" + endpoint,
            data=statement.encode("utf-8"),
            headers={"Authorization": "Bearer " + token, "Client-ID": client,
                     "Accept": "application/json", "Content-Type": "text/plain"},
        )
        try:
            return _read(request)
        except HTTPError as exc:
            if attempt or exc.code != 401:
                raise
            cache.delete(token_key)


def _release_text(row):
    # IGDB can put an end-of-period Unix timestamp on an approximate release.
    # Only use a timestamp as a day when IGDB explicitly reports day precision.
    date_format = (row.get("date_format") or {}).get("format", "").upper()
    precision = re.sub(r"[^A-Z0-9]", "", date_format)
    human = (row.get("human") or "").strip()
    if precision == "TBD" or human.upper() == "TBD":
        return ""
    date = datetime.fromtimestamp(row["date"], timezone.utc) if "date" in row else None
    year = row.get("y") or (date.year if date else None)
    month = row.get("m") or (date.month if date else None)
    if date and precision in {"YYYYMMMMDD", "YYYYMMDD"}:
        return date.strftime("%d.%m.%Y")
    if year and precision in {"YYYYMMMM", "YYYYMM"} and month and 1 <= month <= 12:
        return f"{_months[month - 1]} {year}"
    if year and precision == "YYYY":
        return str(year)
    quarter = re.search(r"Q([1-4])", precision) or re.search(r"\bQ([1-4])\b", human)
    if year and quarter:
        return f"{quarter[1]} квартал {year}"
    # Unknown formats retain the precision of the provider's display text.
    return human


def _card(game, platform, release):
    image = (game.get("cover") or {}).get("image_id") or ""
    cover = ""
    if re.fullmatch(r"[a-zA-Z0-9_]{1,64}", image):
        cover = "https://images.igdb.com/igdb/image/upload/t_cover_big/" + image + ".jpg"
    platform_id = platform.get("id", 0)
    label = platform.get("abbreviation") or platform.get("name") or "Не указана"
    if platform_id == 6:
        label = "ПК"
    return {"title": game["name"], "platform": label, "release": _release_text(release),
            "cover": cover, "source_id": f"igdb:{game['id']}:{platform_id}"}


def _search(phrase):
    # Keep unicode titles and common punctuation; double quotes, backslashes
    # and APICalypse syntax are never interpolated into the search literal.
    phrase = re.sub(r"[^\w\s.'’:+-]", " ", phrase)
    phrase = " ".join(phrase.split())
    if not phrase:
        return []
    fields = ["name", "cover.image_id", "platforms.name", "platforms.abbreviation",
              "release_dates.platform"]
    fields.extend("release_dates." + field for field in _release_fields)
    games = _fetch("games", f'search "{phrase}"; fields {",".join(fields)}; limit 15;')
    cards = []
    for game in games:
        releases = {}
        for release in sorted(game.get("release_dates", []),
                              key=lambda row: row.get("date", float("inf"))):
            releases.setdefault(release.get("platform"), release)
        for platform in game.get("platforms") or [{}]:
            cards.append(_card(game, platform, releases.get(platform.get("id"), {})))
    return cards


def _upcoming():
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    fields = ["game.name", "game.cover.image_id", "platform.name", "platform.abbreviation"]
    fields.extend(_release_fields)
    releases = _fetch("release_dates", f'fields {",".join(fields)}; '
                      f'where date >= {int(today.timestamp())} & game != null & platform != null; '
                      'sort date asc; limit 100;')
    unique = {}
    for row in releases:
        card = _card(row["game"], row["platform"], row)
        unique.setdefault(card["source_id"], card)
        if len(unique) >= 24:
            break
    return list(unique.values())


def lookup(query=""):
    """Search for a game or list upcoming releases, one card per platform."""
    phrase = " ".join(query.split())[:120]
    key = "igdb:lookup:v1:" + hashlib.sha256(phrase.casefold().encode()).hexdigest()
    cards = cache.get(key)
    if cards is not None:
        return cards
    try:
        cards = _search(phrase) if phrase else _upcoming()
    except (HTTPError, URLError, HTTPException, OSError, ValueError, TypeError,
            KeyError, AttributeError, OverflowError) as exc:
        raise CatalogUnavailable("Каталог временно недоступен") from exc
    cache.set(key, cards, 900 if phrase else 3600)
    return cards
