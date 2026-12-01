"""Server-side game lookup via IGDB or Steam's public PC storefront."""

import hashlib
import json
import os
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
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


class _SteamSearchRows(HTMLParser):
    """Read only app IDs, visible title/date and the capsule from result rows."""

    def __init__(self):
        super().__init__()
        self.cards = []
        self.row = None
        self.field = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "a" and "search_result_row" in classes:
            app = attrs.get("data-ds-appid") or ""
            if re.fullmatch(r"[1-9][0-9]{0,9}", app):
                self.row = {"title": "", "release": "", "cover": "", "platform": "ПК",
                            "source_id": "steam:" + app}
            return
        if self.row is None:
            return
        if tag == "span" and "title" in classes:
            self.field = "title"
        elif tag == "div" and "search_released" in classes:
            self.field = "release"
        elif tag == "img" and not self.row["cover"]:
            path = urlsplit(attrs.get("src") or "").path
            app = self.row["source_id"].split(":")[1]
            pattern = rf"/store_item_assets/steam/apps/{app}/(?:[A-Za-z0-9_-]+/)?[A-Za-z0-9_-]+\.jpg"
            if re.fullmatch(pattern, path):
                self.row["cover"] = "https://shared.fastly.steamstatic.com" + path

    def handle_data(self, text):
        if self.row and self.field:
            self.row[self.field] += text

    def handle_endtag(self, tag):
        if self.row is None:
            return
        if (tag, self.field) in (("span", "title"), ("div", "release")):
            self.row[self.field] = " ".join(self.row[self.field].split())
            self.field = None
        if tag == "a":
            if self.row["title"]:
                self.cards.append(self.row)
            self.row = self.field = None


_short_months = "jan feb mar apr may jun jul aug sep oct nov dec".split()


def _steam_date(label):
    # Steam's display string is the precision the publisher chose to disclose.
    full = re.fullmatch(r"([a-zA-Z]+) (\d{1,2}), (\d{4})", label)
    if full and full[1][:3].lower() in _short_months:
        month = _short_months.index(full[1][:3].lower()) + 1
        day = datetime(int(full[3]), month, int(full[2])).date()
        return day, day.strftime("%d.%m.%Y")
    month_year = re.fullmatch(r"([a-zA-Z]+) (\d{4})", label)
    if month_year and month_year[1][:3].lower() in _short_months:
        month = _short_months.index(month_year[1][:3].lower())
        return None, f"{_months[month]} {month_year[2]}"
    quarter = re.fullmatch(r"Q([1-4]) (\d{4})", label)
    if quarter:
        return None, f"{quarter[1]} квартал {quarter[2]}"
    if label.casefold() in {"coming soon", "to be announced", "tba"}:
        return None, ""
    return None, label


def _steam(phrase):
    params = {"infinite": 1, "start": 0, "count": 24, "category1": 998, "os": "win",
              "l": "english", "cc": "US"}
    if phrase:
        params["term"] = phrase
    else:
        params["filter"] = "popularcomingsoon"
    url = "https://store.steampowered.com/search/results/?" + urlencode(params)
    payload = _read(Request(url, headers={"Accept": "application/json"}))
    if not payload.get("success"):
        raise CatalogUnavailable("Магазин Steam временно недоступен")
    parser = _SteamSearchRows()
    parser.feed(payload["results_html"])
    parser.close()
    if not parser.cards and int(payload.get("total_count", 0)) > 0:
        raise CatalogUnavailable("Не удалось прочитать результаты Steam")
    today = datetime.now(timezone.utc).date()
    results = []
    for card in parser.cards:
        day, card["release"] = _steam_date(card["release"])
        if phrase or day is None or day >= today:
            results.append((day, card))
    if not phrase:
        results.sort(key=lambda result: (result[0] is None, result[0]))
    return [card for _, card in results]


_upstream_errors = (CatalogUnavailable, HTTPError, URLError, HTTPException, OSError,
                    ValueError, TypeError, KeyError, AttributeError, OverflowError)


def lookup(query=""):
    """Search for a game or list upcoming releases, one card per platform."""
    phrase = " ".join(query.split())[:120]
    digest = hashlib.sha256(phrase.casefold().encode()).hexdigest()
    igdb = bool(os.environ.get("IGDB_CLIENT_ID") and os.environ.get("IGDB_CLIENT_SECRET"))
    for backend in (("igdb", "steam") if igdb else ("steam",)):
        key = f"catalog:{backend}:v2:{digest}"
        cards = cache.get(key)
        if cards is not None:
            return cards
        if backend == "igdb" and cache.get("catalog:igdb:backoff"):
            continue
        try:
            if backend == "igdb":
                cards = _search(phrase) if phrase else _upcoming()
            else:
                cards = _steam(phrase)
        except _upstream_errors as exc:
            if backend == "igdb":
                cache.set("catalog:igdb:backoff", True, 60)
                continue
            raise CatalogUnavailable("Каталог временно недоступен") from exc
        cache.set(key, cards, 900 if phrase else 3600)
        return cards
