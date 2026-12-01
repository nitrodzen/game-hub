"""Steam OpenID account linking and read-only Steam Web API access."""
import json
import os
import re
import secrets
from datetime import datetime, timedelta, timezone as utc
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.crypto import constant_time_compare
from django.views.decorators.http import require_GET

from . import artwork, catalog, editions
from .models import Game, SteamAccount, SteamLinkRequest, SteamStats
from .views import api, throttle

OPENID = "https://steamcommunity.com/openid/login"
NAMESPACE = "http://specs.openid.net/auth/2.0"
REQUIRED_SIGNED = {"op_endpoint","claimed_id","identity","return_to","response_nonce","assoc_handle"}


def configured():
    return bool(os.environ.get("GAMEHUB_STEAM_API_KEY"))


def callback_url(state):
    return settings.GAMEHUB_ORIGIN + "/steam/return/?" + urlencode({"state":state})


@api(["POST"])
def start(request):
    throttle(request,"steam-start",12,600,identity=str(request.user.pk))
    if SteamAccount.objects.filter(owner=request.user).exists():
        raise ValidationError("Steam уже подключён.")
    state = secrets.token_urlsafe(32)
    SteamLinkRequest.objects.update_or_create(owner=request.user,defaults={
        "state":state, "expires":timezone.now()+timedelta(minutes=15)})
    request.session["steam_state"] = state
    select = NAMESPACE + "/identifier_select"
    return {"url":OPENID+"?"+urlencode({"openid.ns":NAMESPACE,"openid.mode":"checkid_setup",
        "openid.return_to":callback_url(state),"openid.realm":settings.GAMEHUB_ORIGIN+"/",
        "openid.claimed_id":select,"openid.identity":select})}


def verified_id(params, state):
    get = lambda k: params.get("openid."+k,"")
    identity = re.fullmatch(r"https://steamcommunity\.com/openid/id/([0-9]{17})",get("claimed_id"))
    if (get("mode") != "id_res" or get("ns") != NAMESPACE or get("op_endpoint") != OPENID
            or get("return_to") != callback_url(state) or not identity or get("identity") != identity[0]
            or not REQUIRED_SIGNED.issubset(get("signed").split(","))):
        return None
    try:
        issued = datetime.strptime(get("response_nonce")[:20],"%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=utc.utc)
    except ValueError:
        return None
    if not -60 <= (timezone.now()-issued).total_seconds() <= 900:
        return None
    assertion = {k:v for k,v in params.items() if k.startswith("openid.")}
    assertion["openid.mode"] = "check_authentication"
    with catalog._http.open(Request(OPENID,data=urlencode(assertion).encode()),timeout=7) as res:
        valid = b"is_valid:true" in res.read(4096).splitlines()
    return identity[1] if valid else None


@require_GET
def callback(request):
    if not request.user.is_authenticated:
        return redirect("/#steam-login")
    state = request.GET.get("state","")
    pending = SteamLinkRequest.objects.filter(owner=request.user,state=state,expires__gt=timezone.now())
    if not state or not constant_time_compare(request.session.get("steam_state",""),state) or not pending.exists():
        return redirect("/#steam-expired")
    if request.GET.get("openid.mode") == "cancel":
        pending.delete()
        return redirect("/#steam-cancel")
    try:
        steam_id = verified_id(request.GET,state)
    except (OSError,URLError,HTTPException):
        return redirect("/#steam-unavailable")
    if not steam_id:
        return redirect("/#steam-expired")
    try:
        with transaction.atomic():
            if not pending.delete()[0]:
                return redirect("/#steam-expired")
            SteamAccount.objects.create(owner=request.user,steam_id=steam_id)
    except IntegrityError:
        return redirect("/#steam-conflict")
    request.session.pop("steam_state",None)
    return redirect("/#steam-linked")


def web_api(method, **params):
    key = os.environ.get("GAMEHUB_STEAM_API_KEY")
    if not key:
        raise ValidationError("Для синхронизации нужен ключ Steam на сервере.")
    req = Request("https://api.steampowered.com/"+method+"/v1/?"+urlencode(params),
                  headers={"x-webapi-key":key,"Accept":"application/json"})
    try:
        with catalog._http.open(req,timeout=7) as res:
            raw=res.read(12_000_001)
        if len(raw)>12_000_000:
            raise ValidationError("Библиотека превышает размер ответа Steam.")
        return json.loads(raw)
    except HTTPError as exc:
        if exc.code==429:
            raise ValidationError("Steam ограничил частоту запросов. Попробуй позже.") from None
        if exc.code in (401,403):
            raise ValidationError("Steam отказал в доступе. Проверь доступность игровых данных и ключ портала.") from None
        raise ValidationError("Steam сейчас не отдал данные.") from None
    except (OSError,URLError,HTTPException,ValueError):
        raise ValidationError("Steam временно недоступен. Попробуй позже.") from None


def refresh_library(account):
    now=timezone.now()
    claimed=SteamAccount.objects.filter(pk=account.pk).filter(Q(attempted__isnull=True)|
        Q(attempted__lt=now-timedelta(seconds=60))).update(attempted=now)
    if not claimed:
        raise ValidationError("Библиотека уже обновлялась. Попробуй через минуту.")
    try:
        data=web_api("IPlayerService/GetOwnedGames",steamid=account.steam_id,
                     include_appinfo=1,include_played_free_games=1).get("response",{})
        if "game_count" not in data:
            raise ValidationError("Steam не открыл библиотеку. Проверь видимость «Доступ к игровой информации» в настройках приватности Steam.")
        games=[{"id":g["appid"],"name":g["name"],"minutes":g.get("playtime_forever")}
               for g in data.get("games",[]) if g.get("appid") and g.get("name")]
        games.sort(key=lambda g:g["name"].casefold())
    except ValidationError as exc:
        SteamAccount.objects.filter(pk=account.pk,attempted=now).update(sync_error=exc.messages[0])
        raise
    by_id={g["id"]:g for g in games}
    with transaction.atomic():
        if not SteamAccount.objects.filter(pk=account.pk,attempted=now).update(library=games,updated=now,sync_error=""):
            return
        stats=list(SteamStats.objects.filter(account=account))
        for row in stats:
            row.minutes=by_id.get(row.app_id,{}).get("minutes")
        SteamStats.objects.bulk_update(stats,["minutes"])


def refresh_stats(stats):
    now=timezone.now()
    if not SteamStats.objects.filter(pk=stats.pk).filter(Q(checked__isnull=True)|
            Q(checked__lt=now-timedelta(minutes=2))).update(checked=now):
        return
    data=web_api("ISteamUserStats/GetPlayerAchievements",steamid=stats.account.steam_id,appid=stats.app_id)
    player=data.get("playerstats",{})
    if player.get("success") and isinstance(player.get("achievements"),list):
        items=player["achievements"]
        SteamStats.objects.filter(pk=stats.pk,checked=now).update(total=len(items),unlocked=sum(a.get("achieved")==1 for a in items))


def connection(request):
    try:
        return SteamAccount.objects.get(owner=request.user)
    except SteamAccount.DoesNotExist:
        raise ValidationError("Сначала подключи Steam.") from None


PC_LABELS = {"пк","pc","пк / vr","steam deck","linux","macos","windows"}


def steam_app(game):
    match=re.fullmatch(r"steam:([1-9]\d*)",game.source_id) or re.match(
        r"https://shared\.fastly\.steamstatic\.com/store_item_assets/steam/apps/([1-9]\d*)/",game.cover)
    return int(match[1]) if match else None


def matches(account):
    result,unidentified={},{}
    for_title={}
    for game in Game.objects.filter(owner=account.owner,steamstats__isnull=True).only("id","platform","source_id","cover","title"):
        if game.platform.casefold() not in PC_LABELS:
            continue
        app_id=steam_app(game)
        if app_id:
            result.setdefault(app_id,game)
        else:
            title=editions.norm(game.title)
            unidentified[title]=None if title in unidentified else game
    for item in account.library:
        title=editions.norm(item["name"])
        for_title[title]=None if title in for_title else item["id"]
    for title,game in unidentified.items():
        if game and for_title.get(title):
            result.setdefault(for_title[title],game)
    return result


@api(["GET"])
def library(request):
    account=SteamAccount.objects.filter(owner=request.user).first()
    if not account:
        return {"connected":False,"configured":configured()}
    term=request.GET.get("q","").casefold()[:220]
    page=max(0,int(request.GET.get("page","0")))
    candidates=matches(account)
    linked=dict(account.steamstats_set.values_list("app_id","game_id"))
    games=[g for g in account.library if term in g["name"].casefold()]
    if request.GET.get("matches")=="1":
        games=[g for g in games if g["id"] in candidates or g["id"] in linked]
    rows=[{**g,"linked":g["id"] in linked,"match":candidates[g["id"]].title if g["id"] in candidates else ""}
          for g in games[page*40:page*40+40]]
    return {"connected":True,"configured":configured(),"steam_id":account.steam_id,"updated":account.updated,
            "error":account.sync_error,"count":len(account.library),"found":len(games),"games":rows}


@api(["POST"])
def sync(request):
    account=connection(request)
    refresh_library(account)
    return {}


@api(["POST"])
def select_game(request):
    app_id=request.fields.get("app_id")
    if type(app_id) is not int:
        raise ValidationError("Выбери игру из библиотеки.")
    with transaction.atomic():
        account=connection(request)
        item=next((g for g in account.library if g["id"]==app_id),None)
        if not item:
            raise Http404
        stats=SteamStats.objects.filter(account=account,app_id=app_id).first()
        if not stats:
            game=matches(account).get(app_id)
            if not game:
                if Game.objects.filter(owner=request.user).count()>=2000:
                    raise ValidationError("Достигнут предел коллекции.")
                game=Game.objects.create(owner=request.user,title=item["name"][:220],platform="ПК",
                    source_id=f"steam:{app_id}",cover=f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{app_id}/header.jpg")
                transaction.on_commit(lambda: artwork.prepare_thumbnail(game.pk,game.cover))
            stats=SteamStats.objects.create(account=account,game=game,app_id=app_id,minutes=item["minutes"])
    warning=""
    try:
        refresh_stats(stats)
    except ValidationError as exc:
        warning=exc.messages[0]
    return {"game_id":stats.game_id,"warning":warning}


@api(["POST"])
def unlink(request):
    with transaction.atomic():
        SteamAccount.objects.filter(owner=request.user).delete()
        SteamLinkRequest.objects.filter(owner=request.user).delete()
    request.session.pop("steam_state",None)
    return {}
