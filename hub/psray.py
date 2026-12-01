"""Use PSRay's documented public read-only API for games on this shelf."""
import gzip
import io
import hashlib
import json
import re
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request

from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.utils import timezone

from . import catalog, editions
from .models import Game


PLATFORMS = {"ps5":"PS5", "ps5 pro":"PS5", "ps4":"PS4", "ps4 pro":"PS4",
             "ps3":"PS3", "ps vita":"PSVITA", "psvita":"PSVITA"}


class ProfileUnavailable(ValidationError):
    pass


def get(path, **params):
    url = "https://api.psray.net/" + path + "?" + urlencode(params)
    req = Request(url, headers={"Accept":"application/json","Accept-Encoding":"gzip","User-Agent":"GameHub/1.0 (https://games.ggwp.moscow/)"})
    try:
        with catalog._http.open(req, timeout=6) as response:
            raw = response.read(5_000_001)
            if response.headers.get("Content-Encoding")=="gzip" and len(raw)<=5_000_000:
                with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
                    raw = stream.read(5_000_001)
        if len(raw) > 5_000_000:
            raise ValueError()
        result = json.loads(raw)
        if not isinstance(result,dict) or "data" not in result:
            raise ValueError()
        return result
    except HTTPError as exc:
        if exc.code in (404,410) and path.startswith("profile/"):
            raise ProfileUnavailable("PSRay не нашёл открытый профиль. Проверь ник и обнови профиль на psray.net.") from None
        raise ValidationError("PSRay временно не отдал данные. Попробуй позже.") from None
    except (HTTPException,OSError,URLError,ValueError,EOFError):
        raise ValidationError("PSRay временно не отдал данные. Попробуй позже.") from None


def profile(handle):
    if not isinstance(handle,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{2,32}",handle):
        raise ValidationError("Введи PSN Online ID.")
    row = get("profile/"+quote(handle,safe=""),lang="en")["data"]
    if not isinstance(row,dict) or str(row.get("psnid","")).casefold()!=handle.casefold():
        raise ValidationError("PSRay вернул другой профиль.")
    return row


def lookup(title, platform):
    key = "psray-set:" + hashlib.sha256((title+"|"+platform).encode()).hexdigest()
    cached = cache.get(key)
    if cached is not None:
        return cached
    lang = "ru" if re.search("[А-Яа-яЁё]",title) else "en"
    page = get("trophies",q=title,lang=lang,**{"platform[]":platform,"per_page":100})
    candidates = [r for r in page["data"] if platform in r.get("platform",[]) and
                  editions.norm(title) in {editions.norm(r.get("name") or ""),editions.norm(r.get("localized_name") or "")}]
    result = candidates[0]["id"] if len(candidates)==1 and page.get("meta",{}).get("total_pages",1)<=1 else 0
    cache.set(key,result,86400)
    return result


def trophy_stats(handle, set_id):
    data = get("trophies/"+str(set_id),psnid=handle,lang="en")["data"]
    progress = data.get("viewer_progress") or {}
    if str(progress.get("psnid","")).casefold()!=handle.casefold():
        return {}
    counts = data["trophy_set"]["defined_trophies"]
    kinds = ("bronze","silver","gold","platinum")
    values = [counts.get(k) for k in kinds]
    earned = [progress.get("earned_"+k) for k in kinds]
    if not all(type(v) is int and v>=0 for v in values+earned) or sum(earned)>sum(values):
        return {}
    return {"total":sum(values), "unlocked":sum(earned), "minutes":None}


def sync_shelf(account):
    now = int(timezone.now().timestamp())
    shelf = {(title,PLATFORMS[platform.lower()]) for title, platform in
             Game.objects.filter(owner_id=account.owner_id).values_list("title","platform") if platform.lower() in PLATFORMS}
    previous = {(r["name"],r["platforms"][0].upper()):r for r in account.games}
    wanted = {k:previous[k] for k in shelf if k in previous}
    due = sorted((k for k in shelf if now-previous.get(k,{}).get("checked",0)>=86400),
                 key=lambda k:(previous.get(k,{}).get("checked",0),k))
    if due or not account.updated or now-account.updated.timestamp()>=86400:
        try:
            owner = profile(account.handle)
        except ProfileUnavailable as exc:
            return [], exc.messages[0]
        if owner.get("is_profile_public") is not True or str(owner.get("account_id"))!=account.external_id:
            return [], "PSRay закрыл доступ к профилю или его владелец изменился."
    for title, platform in due[:6]:
        set_id = lookup(title,platform)
        stats = trophy_stats(account.handle,set_id) if set_id else {}
        wanted[title,platform] = {"name":title,"platforms":[platform.lower()],"checked":now,**stats}
    return list(wanted.values()), ""
