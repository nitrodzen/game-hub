"""Cross-platform metadata for titles that a PC storefront cannot describe."""
import hashlib
import re
from urllib.parse import urlencode
from urllib.request import Request

from django.core.cache import cache

from . import catalog

WIKI = "https://www.wikidata.org/w/api.php?"
GTA_COVER = "https://www.rockstargames.com/VI/_next/static/media/Official_Cover_Art_landscape.12.uu2irr.2_a.jpg?akim=1&imdensity=1&imwidth=1200"
# Publisher-confirmed release, including a correction to conflicting Wikidata claims.
# https://www.rockstargames.com/VI/out-now
GTA = {"title": "Grand Theft Auto VI", "platforms": ["PS5", "Xbox Series X|S"],
       "releases": {"PS5": "19.11.2026", "Xbox Series X|S": "19.11.2026"},
       "first_release": "19.11.2026", "source": "Rockstar Games", "qid": "Q23648408"}
NAMES = {"Q1406":"ПК", "Q63184502":"PS5", "Q98973368":"Xbox Series X|S",
         "Q5014725":"PS4", "Q10683":"PS3", "Q48263":"Xbox 360", "Q13361286":"Xbox One",
         "Q19610114":"Switch", "Q122761124":"Switch 2", "Q14116":"macOS", "Q388":"Linux"}
COMPATIBLE = {"PS5 Pro":"PS5", "ПК / VR":"ПК", "Xbox Series":"Xbox Series X|S"}


def norm(title):
    return re.sub(r"[^\w]+", " ", title.casefold()).strip()


def wiki(**params):
    request = Request(WIKI + urlencode(dict(format="json", **params)),
                      headers={"User-Agent":"GameHub/1.0 (https://games.ggwp.moscow/)"})
    return catalog._read(request)


def candidates(title):
    key = "wiki-search:" + hashlib.sha256(title.casefold().encode()).hexdigest()
    rows = cache.get(key)
    if rows is None:
        data = wiki(action="wbsearchentities", search=title, language="ru" if re.search("[А-Яа-яЁё]", title) else "en",
                    uselang="en", limit=8)
        rows = [r for r in data["search"] if re.search(r"\b(video game|computer game)\b", r.get("description",""), re.I)
                and not re.search(r"\b(series|franchise|character|soundtrack)\b", r.get("description",""), re.I)]
        cache.set(key, rows, 21600)
    return rows


def is_gta(title):
    return norm(title) in {"gta 6","gta vi","grand theft auto 6","grand theft auto vi"}


def catalog_cards(title):
    if is_gta(title):
        return [{"title": GTA["title"], "source_id":"wiki:Q23648408", "platform":"PS5",
                 "release":"19.11.2026", "cover":GTA_COVER, "catalog_info":GTA}]
    return [{"title":r["label"], "platform":"", "cover":"", "release":"", "source_id":"wiki:"+r["id"]}
            for r in candidates(title)]


def values(claims, prop):
    return [s for s in claims.get(prop,[]) if s.get("rank") != "deprecated" and "datavalue" in s["mainsnak"]]


def value(snak):
    return snak["datavalue"]["value"]


def release_label(raw):
    stamp = raw["time"].lstrip("+").split("T")[0]
    year, month, day = stamp.split("-")
    if raw["precision"] >= 11:
        return f"{day}.{month}.{year}"
    if raw["precision"] == 10 and 1 <= int(month) <= 12:
        return f"{catalog._months[int(month)-1]} {year}"
    return year if raw["precision"] >= 9 else ""


def steam_item(app_id, title):
    key = "steam-item:" + app_id
    rows = cache.get(key)
    if rows is None:
        rows = wiki(action="query", list="search", srsearch="haswbstatement:P1733="+app_id,
                    srnamespace=0, srlimit=5, srprop="")["query"]["search"]
        cache.set(key, rows, 86400)
    ids = [r["title"] for r in rows if re.fullmatch(r"Q[1-9]\d*",r["title"])]
    if len(ids) == 1:
        return ids[0]
    if ids:
        items = wiki(action="wbgetentities", ids="|".join(ids), props="labels", languages="en")["entities"]
        exact = [i for i in ids if norm(items[i].get("labels",{}).get("en",{}).get("value","")) == norm(title)]
        if len(exact) == 1:
            return exact[0]
    return None


def metadata(title, source=""):
    if is_gta(title) or source=="wiki:Q23648408":
        return GTA
    qid = None
    if re.fullmatch(r"steam:[1-9]\d{0,9}",source):
        qid = steam_item(source.partition(":")[2],title)
    if re.fullmatch(r"wiki:Q[1-9]\d{0,12}", source):
        qid = source.partition(":")[2]
    if not qid:
        matches = [r for r in candidates(title) if norm(title) in
                   {norm(r["label"]), norm(r.get("match",{}).get("text",""))}]
        if len(matches) != 1:
            return {}
        qid = matches[0]["id"]
    key = "wiki-editions:v2:" + qid
    cached = cache.get(key)
    if cached is not None:
        return cached
    entity = wiki(action="wbgetentities", ids=qid, props="claims|labels", languages="en")["entities"][qid]
    claims = entity.get("claims",{})
    kinds = {value(s["mainsnak"])["id"] for s in values(claims,"P31")}
    if not kinds.intersection({"Q7889", "Q60997816"}):
        return {}
    ids = list(dict.fromkeys(value(s["mainsnak"])["id"] for s in values(claims,"P400")))[:50]
    names = NAMES.copy()
    missing = [i for i in ids if i not in names]
    if missing:
        entities = wiki(action="wbgetentities", ids="|".join(missing), props="labels", languages="en")["entities"]
        names.update({i:e["labels"]["en"]["value"] for i,e in entities.items() if "en" in e.get("labels",{})})
    editions = {}
    dates = []
    for row in values(claims,"P577"):
        raw = value(row["mainsnak"])
        label = release_label(raw)
        if not label:
            continue
        entry = (raw["time"], label)
        dates.append(entry)
        for qualifier in row.get("qualifiers",{}).get("P400",[]):
            platform = names.get(qualifier.get("datavalue",{}).get("value",{}).get("id"))
            if platform:
                editions[platform] = min(entry, editions.get(platform,entry))
    info = {"platforms":[names[i] for i in ids if i in names], "releases":{p:v[1] for p,v in editions.items()},
            "first_release":min(dates)[1] if dates else "", "source":"Wikidata", "qid":qid}
    app_ids = {value(s["mainsnak"]) for s in values(claims,"P1733")}
    if len(app_ids) == 1:
        app_id = app_ids.pop()
        if isinstance(app_id, str) and re.fullmatch(r"[1-9]\d{0,9}", app_id):
            info["cover"] = f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{app_id}/header.jpg"
    if qid == "Q4267401":
        # https://www.thewitcher.com/us/en/news/46916/the-witcher-3-wild-hunt-next-gen-update-global-release-timings
        info["releases"].update({"PS5":"14.12.2022", "Xbox Series X|S":"14.12.2022"})
        info["source"] = "Wikidata / CD PROJEKT RED"
    cache.set(key, info, 86400)
    return info


def date_for(info, platform):
    return info.get("releases",{}).get(COMPATIBLE.get(platform,platform),"") or (
        "Первый релиз · " + info["first_release"] if info.get("first_release") else "")
