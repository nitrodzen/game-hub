"""Owner-only library snapshots from linked gaming accounts."""
import base64
import hashlib
import hmac
import json
import re
from collections import defaultdict
from datetime import timedelta
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Q
from django.utils import timezone

from . import catalog, editions, planner, psray
from .models import Game, PlatformLibrary
from .steam_shelf import PC_LABELS


def cipher():
    key = hmac.digest(settings.SECRET_KEY.encode(), b"game-hub/platform-credentials/v1", hashlib.sha256)
    return Fernet(base64.urlsafe_b64encode(key))


def xbox_api(path, key=None, payload=None):
    headers = {"Accept":"application/json", "Accept-Language":"en-US"}
    if key:
        headers["X-Authorization"] = key
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    try:
        with catalog._http.open(Request("https://api.xbl.io/" + path, data=body, headers=headers), timeout=7) as res:
            raw = res.read(8_000_001)
        if len(raw) > 8_000_000:
            raise ValueError()
        data = json.loads(raw)
        if not isinstance(data, dict) or data.get("code", 200) != 200:
            raise ValueError()
        result = data.get("content", data)
        if not isinstance(result, dict):
            raise ValueError()
        return result
    except HTTPError as exc:
        message = {429:"Достигнут лимит Xbox. Повтори позже.", 401:"Xbox отклонил авторизацию.",
                   403:"Xbox ограничил доступ к игровым данным."}.get(exc.code)
        raise ValidationError(message or "Xbox временно не отдал данные.") from None
    except (HTTPException, OSError, URLError, ValueError):
        raise ValidationError("Xbox временно не отдал данные.") from None


def number(value):
    if isinstance(value, bool) or not re.fullmatch(r"[0-9]{1,10}", str(value)):
        return None
    return int(value)


XBOX_DEVICES = {"xbox360":"xbox 360", "xboxone":"xbox one", "xboxseries":"xbox series",
                "xboxseriesxs":"xbox series", "scarlett":"xbox series", "seriesxs":"xbox series",
                "win32":"pc", "windows":"pc", "windowsonecore":"pc", "pc":"pc"}


def xbox_games(account):
    try:
        key = cipher().decrypt(account.credential.encode()).decode()
    except InvalidToken:
        raise ValidationError("Подключи профиль Xbox заново.") from None
    games, time_ids, tokens = {}, {}, set()
    path = "v2/titles/" + account.external_id
    url = path
    while True:
        page = xbox_api(url, key)
        if not isinstance(page.get("titles"), list):
            raise ValidationError("Xbox не открыл историю игр.")
        for row in page["titles"]:
            if not isinstance(row, dict):
                raise ValidationError("Xbox вернул неполную историю игр.")
            title_id = str(row.get("titleId", ""))
            if not title_id.isdigit() or not row.get("name") or row.get("type", "Game") != "Game":
                continue
            if (row.get("titleHistory") or {}).get("visible") is False:
                continue
            devices = {XBOX_DEVICES.get(str(d).casefold()) for d in row.get("devices") or []} - {None}
            if not devices:
                continue
            progress = row.get("achievement") or {}
            games[title_id] = {"id":title_id, "name":str(row["name"])[:220], "platforms":sorted(devices),
                               "minutes":None, "total":number(progress.get("totalAchievements")),
                               "unlocked":number(progress.get("currentAchievements"))}
            time_ids[title_id] = str(row.get("modernTitleId") or title_id)
        token = (page.get("pagingInfo") or {}).get("continuationToken") or page.get("continuationToken")
        if not token:
            break
        if not isinstance(token,str) or len(token)>2048 or token in tokens or len(tokens) >= 50:
            raise ValidationError("Xbox не вернул полную историю игр.")
        tokens.add(token)
        url = path + "?" + urlencode({"continuationToken":token})
    ids = list(dict.fromkeys(time_ids.values()))
    durations = {}
    for start in range(0, len(ids), 100):
        data = xbox_api("v2/player/stats", key, {"xuids":[account.external_id],
            "stats":[{"name":"MinutesPlayed","titleId":i} for i in ids[start:start+100]]})
        for group in data.get("statlistscollection", []):
            for stat in group.get("stats", []):
                if stat.get("name") == "MinutesPlayed" and str(stat.get("xuid",account.external_id)) == account.external_id:
                    durations[str(stat.get("titleid"))] = number(stat.get("value"))
    for title_id, game in games.items():
        game["minutes"] = durations.get(time_ids[title_id])
    return list(games.values())


def shelf_family(platform):
    label = platform.strip().casefold()
    if label in PC_LABELS:
        return "pc"
    if label.startswith("xbox series"):
        return "xbox series"
    return {"ps5 pro":"ps5","ps4 pro":"ps4","ps vita":"psvita"}.get(label, label)


def shelf_index(owner):
    return snapshot_index(PlatformLibrary.objects.filter(owner=owner).only("provider","games"))


def snapshot_index(accounts):
    entries = defaultdict(dict)
    for account in accounts:
        for game in account.games:
            if all(game.get(k) is None for k in ("minutes","total","unlocked")):
                continue
            for platform in game["platforms"]:
                group = entries[(platform, editions.norm(game["name"]))]
                group[account.provider] = None if account.provider in group else {
                    k:game.get(k) for k in ("minutes","total","unlocked")}
    return entries


def finish_snapshot(account):
    complete = {key for key, sources in snapshot_index([account]).items()
                if any(s and s["total"] and s["total"] == s["unlocked"] for s in sources.values())}
    if complete:
        games = Game.objects.filter(owner_id=account.owner_id).exclude(progress=3)
        ids = [g.pk for g in games.only("title","platform")
               if (shelf_family(g.platform), editions.norm(g.title)) in complete]
        planner.finish_verified(games.filter(pk__in=ids))


@transaction.atomic
def store_snapshot(claimed, account, games, error, now):
    if claimed.update(games=games, updated=now, error=error) and not error:
        account.games = games
        finish_snapshot(account)


def refresh_due():
    now = timezone.now()
    ps_due = PlatformLibrary.objects.filter(provider="psn").filter(
        Q(attempted__isnull=True) | Q(attempted__lt=now-timedelta(minutes=14)))
    for account in ps_due.order_by(F("attempted").asc(nulls_first=True))[:4]:
        if not ps_due.filter(pk=account.pk).update(attempted=now):
            continue
        claimed = PlatformLibrary.objects.filter(pk=account.pk, attempted=now)
        try:
            games, error = psray.sync_shelf(account)
        except ValidationError as exc:
            claimed.update(error=exc.messages[0])
        else:
            store_snapshot(claimed, account, games, error, now)
    due = PlatformLibrary.objects.filter(provider="xbox").filter(
        Q(updated__isnull=True) | Q(updated__lt=now-timedelta(hours=12))).filter(
        Q(attempted__isnull=True) | Q(attempted__lt=now-timedelta(hours=1)))
    for account in due.order_by(F("attempted").asc(nulls_first=True))[:4]:
        if not due.filter(pk=account.pk).update(attempted=now):
            continue
        claimed = PlatformLibrary.objects.filter(pk=account.pk, attempted=now)
        try:
            games = xbox_games(account)
        except ValidationError as exc:
            claimed.update(error=exc.messages[0])
        else:
            store_snapshot(claimed, account, games, "", timezone.now())
