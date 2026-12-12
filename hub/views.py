import json
import re
import secrets
from datetime import date, timedelta
from functools import wraps
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import login, logout
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_safe

from . import artwork, catalog, editions, planner
from .platform_sync import shelf_family, shelf_index
from .steam_shelf import sync_saved_game
from .models import Attempt, CoverThumbnail, Game, PlayPeriod, PlatformPreferences, Recovery, Share

QUEUES = ("В очереди", "Следующая", "Приоритет", "Отложена", "Кандидат")
COVER_HOSTS = {"images.igdb.com", "shared.fastly.steamstatic.com", "www.rockstargames.com"}


def api(methods, public=False):
    def decorate(view):
        @wraps(view)
        def handle(request, *args, **kwargs):
            if request.method not in methods:
                return JsonResponse({"error": "Метод недоступен."}, status=405)
            if not public and not request.user.is_authenticated:
                return JsonResponse({"error": "Войди в аккаунт."}, status=401)
            try:
                request.fields = json.loads(request.body or b"{}") if request.method == "POST" else {}
                if not isinstance(request.fields, dict):
                    raise ValueError()
                return JsonResponse(view(request, *args, **kwargs))
            except (ValueError, UnicodeError, TypeError):
                return JsonResponse({"error": "Проверь формат введённых данных."}, status=400)
            except ValidationError as exc:
                return JsonResponse({"error": " ".join(exc.messages)}, status=400)
            except Http404:
                return JsonResponse({"error": "Запись не найдена."}, status=404)
            except RateLimit:
                return JsonResponse({"error":"Слишком много попыток. Попробуй позже."}, status=429)
        return handle
    return decorate


class RateLimit(Exception):
    pass


def throttle(request, group, limit, seconds, *, identity=None):
    address = request.META.get("HTTP_X_REAL_IP") if settings.PUBLIC else None
    address = address or request.META.get("REMOTE_ADDR", "")
    key = salted_hmac("limit", group + ":" + (address if identity is None else identity)).hexdigest()
    now = timezone.now()
    with transaction.atomic():
        attempt = Attempt.objects.filter(pk=key).first()
        if not attempt or attempt.until <= now:
            Attempt.objects.filter(until__lte=now).delete()
            Attempt.objects.update_or_create(key=key, defaults={"count":1, "until":now + timedelta(seconds=seconds)})
        elif attempt.count >= limit:
            raise RateLimit()
        else:
            attempt.count += 1
            attempt.save(update_fields=["count"])


def string(data, key, limit, required=False, strip=True):
    value = data.get(key, "")
    if not isinstance(value, str) or len(value) > limit or "\x00" in value:
        raise ValidationError("Недопустимое значение поля.")
    value = value.strip() if strip else value
    if required and not value:
        raise ValidationError("Заполни обязательные поля.")
    return value


def new_recovery(user):
    code = secrets.token_urlsafe(24)
    Recovery.objects.update_or_create(owner=user, defaults={"digest":salted_hmac("recovery", code).hexdigest()})
    return code


@api(["POST"], public=True)
def account(request, action):
    if action == "logout":
        logout(request)
        return {}
    if action != "recover":
        from .accounts import email_account
        return email_account(request, action)
    throttle(request, "legacy-recover", 12, 600)
    fields = request.fields
    username = string(fields, "username", 48, True).lower()
    password = string(fields, "password", 256, True, strip=False)
    if len(password) < 10:
        raise ValidationError("Нужно хотя бы 10 символов в пароле.")
    with transaction.atomic():
        supplied = string(fields, "code", 128, True)
        recovery = Recovery.objects.filter(owner__username=username).select_related("owner").first()
        if not recovery or not constant_time_compare(salted_hmac("recovery", supplied).hexdigest(), recovery.digest):
            raise ValidationError("Проверь ник и резервный код.")
        user = recovery.owner
        user.set_password(password)
        user.save(update_fields=["password"])
        code = new_recovery(user)
    login(request, user)
    return {"recovery": code}


def iso(value):
    return value.isoformat() if value else ""


def game_data(game, scope="owner", window=None, service_index=None):
    data = {"id":game.pk, "title":game.title, "platform":game.platform, "cover":game.cover, "deadline":iso(game.deadline)}
    if scope != "calendar":
        data.update(progress=game.progress, release=game.release)
    if scope in ("owner","library"):
        data["queue"] = game.queue
    if scope in ("owner","calendar"):
        data["automatic"] = [iso(window[0]),iso(window[1])] if window else None
        data["periods"] = [[iso(period.start),iso(period.end)] for period in game.periods.all()]
    if scope in ("owner","card"):
        stats = getattr(game,"steamstats",None)
        if stats:
            data["steam"] = {"minutes":stats.minutes,"unlocked":stats.unlocked,"total":stats.total}
        if service_index is not None:
            sources = service_index.get((shelf_family(game.platform), editions.norm(game.title)), {})
            data["services"] = {name:stats for name,stats in sources.items() if stats}
    if scope == "owner":
        data["start_override"] = iso(game.start_override)
        data["catalog_info"] = game.catalog_info
        data["source_id"] = game.source_id
        data["note"] = game.note
    return data


@never_cache
@ensure_csrf_cookie
@require_safe
def shell(request, token=None, username=None, scope="calendar"):
    from .previews import PLATFORM_CODES
    context = {"platform_codes": PLATFORM_CODES}
    revision = None
    if token or username:
        from .previews import named_share
        share = named_share(username, scope) if username else get_object_or_404(Share.objects.select_related("owner"), token=token)
        if share.scope == "calendar":
            from .previews import caption, month_start, snapshot, preview_revision
            month = month_start(request.GET.get("month"))
            from urllib.parse import quote, urlencode
            platforms = request.GET.getlist("p")
            data = snapshot(share,month,platforms)
            _, description = caption(data)
            revision = preview_revision(data)
            origin = settings.GAMEHUB_ORIGIN
            query = "?month=" + month.strftime("%Y-%m") + "&v=" + revision
            if platforms:
                query += "&" + urlencode({"p": platforms}, doseq=True)
            path = "/" + quote(username, safe="") + "/calendar" if username else "/s/" + token + "/"
            context["social"] = {"title":"Игровой календарь · " + share.owner.username,
                                 "description":description, "url":origin+path+query,
                                 "image":origin+path.rstrip("/")+"/preview.png"+query}
    response = render(request, "hub/index.html", context)
    if revision:
        response["X-Calendar-Version"] = revision
    return response


@api(["GET"], public=True)
def state(request, token=None, username=None, scope="calendar"):
    if token or username:
        from .previews import named_share
        share = named_share(username, scope) if username else get_object_or_404(Share.objects.select_related("owner"), token=token)
        games = Game.objects.filter(owner=share.owner)
        service_index = None
        if share.scope == "card":
            games = games.filter(pk=share.game_id).select_related("steamstats")
            service_index = shelf_index(share.owner_id)
        if share.scope == "calendar":
            games = games.filter(models_calendar_filter()).distinct()
        games = list(games.prefetch_related("periods"))
        windows = planner.calendar_ranges(games) if share.scope == "calendar" else {}
        pages = []
        if username:
            pages = list(Share.objects.filter(owner=share.owner, named=True, game__isnull=True,
                         scope__in=("calendar", "library")).values_list("scope", flat=True))
        return {"mode":share.scope, "username":share.owner.username, "pages":pages,
                "games":[game_data(g, share.scope, windows.get(g.pk), service_index) for g in games]}
    if not request.user.is_authenticated:
        return {"mode":"guest"}
    games = list(Game.objects.filter(owner=request.user).select_related("steamstats").prefetch_related("periods"))
    windows = planner.calendar_ranges(games)
    shares = Share.objects.filter(owner=request.user).values("scope","game_id","token","named")
    preferences = PlatformPreferences.objects.filter(owner=request.user).first()
    platforms = preferences.platforms if preferences else sorted({game.platform for game in games})
    index = shelf_index(request.user)
    cards = [game_data(game, window=windows.get(game.pk), service_index=index) for game in games]
    return {"mode":"owner", "platforms": platforms, "username":request.user.username, "email":getattr(getattr(request.user,"verifiedaddress",None),"address",""), "games":cards, "shares":list(shares)}


def models_calendar_filter():
    from django.db.models import Q
    return Q(periods__isnull=False) | Q(deadline__isnull=False) | Q(play_started__isnull=False)


def parse_day(value):
    if not isinstance(value,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValidationError("Проверь дату.")
    return date.fromisoformat(value)


def checked_cover(value):
    if value:
        parts = urlsplit(value)
        if parts.scheme != "https" or parts.netloc not in COVER_HOSTS:
            raise ValidationError("Недоступный источник обложки.")
    return value


@api(["POST"])
def edit_game(request, pk=None):
    fields = request.fields
    info = {}
    new_steam_link = None
    wiki_without_cover = (not pk and not fields.get("cover") and
                          str(fields.get("source_id", "")).startswith("wiki:"))
    if fields.get("metadata") is True or wiki_without_cover:
        title = string(fields, "title", 220, True)
        source = string(fields,"source_id",100)
        try:
            info = editions.metadata(title, source)
        except catalog._upstream_errors:
            pass
    with transaction.atomic():
        if pk:
            game = get_object_or_404(Game, pk=pk, owner=request.user)
        else:
            if Game.objects.filter(owner=request.user).count() >= 2000:
                raise ValidationError("Достигнут предел коллекции.")
            game = Game(owner=request.user)
        identity_before = (game.title, game.platform, game.source_id, game.cover)
        if pk and "title" in fields and fields["title"] != game.title:
            game.catalog_info = {}
            game.source_id = ""
        for key, limit in (("title",220),("platform",90),("note",1200),("release",100),("source_id",100)):
            if key in fields or (not pk and key in ("title","platform")):
                setattr(game, key, string(fields, key, limit, key in ("title","platform")))
        if info:
            game.catalog_info = info
        if "edition_platforms" in fields and not game.catalog_info.get("platforms"):
            game.catalog_info = {**game.catalog_info, "platforms": planner.platform_list(fields["edition_platforms"])}
        was_tracking, previous_progress = planner.tracks_days(game), game.progress
        previous_cover = game.cover
        if "cover" in fields:
            game.cover = checked_cover(string(fields,"cover",500))
        if not game.cover and info.get("cover"):
            game.cover = checked_cover(info["cover"])
        if "progress" in fields:
            progress = fields["progress"]
            if type(progress) is not int or progress not in range(4):
                raise ValidationError("Выбери одно из четырёх положений.")
            game.progress = progress
        if "queue" in fields:
            if fields["queue"] not in QUEUES:
                raise ValidationError("Неизвестная очередь.")
            game.queue = fields["queue"]
        if "deadline" in fields:
            game.deadline = parse_day(fields["deadline"]) if fields["deadline"] else None
            if not game.deadline:
                game.plan_anchor = game.start_override = None
            elif not game.plan_anchor:
                game.plan_anchor = timezone.localdate()
        if "start_override" in fields:
            game.start_override = parse_day(fields["start_override"]) if fields["start_override"] else None
        if game.start_override and (not game.deadline or game.start_override > game.deadline):
            raise ValidationError("Дата старта должна быть не позже срока прохождения.")
        game.save()
        if not pk or identity_before != (game.title, game.platform, game.source_id, game.cover):
            new_steam_link = sync_saved_game(game)
        if game.cover != previous_cover:
            CoverThumbnail.objects.filter(game=game).delete()
            if game.cover:
                transaction.on_commit(lambda: artwork.prepare_thumbnail(game.pk,game.cover))
        if "periods" in fields:
            periods = fields["periods"]
            if not isinstance(periods, list) or len(periods) > 160:
                raise ValidationError("Максимум 160 периодов на игру.")
            rows = []
            for period in periods:
                if not isinstance(period, list) or len(period) != 2:
                    raise ValidationError("Проверь границы периода.")
                start, end = map(parse_day, period)
                if end < start:
                    raise ValidationError("Конец периода раньше начала.")
                rows.append(PlayPeriod(game=game, start=start, end=end))
            game.periods.all().delete()
            PlayPeriod.objects.bulk_create(rows)
        start = game.play_started
        planner.update_play_dates(game, was_tracking, previous_progress)
        if start != game.play_started:
            game.save(update_fields=["play_started"])
    if new_steam_link:
        from .steam import refresh_stats
        try:
            refresh_stats(new_steam_link)
        except ValidationError:
            pass  # The scheduled sync will retry. The card is already saved.
        game.refresh_from_db()
    windows = planner.calendar_ranges(list(Game.objects.filter(owner=request.user).prefetch_related("periods")))
    return {"game":game_data(game,window=windows.get(game.pk))}


@api(["POST"])
def suggest_start(request):
    fields = request.fields
    deadline = parse_day(fields.get("deadline"))
    games = list(Game.objects.filter(owner=request.user).prefetch_related("periods"))
    if fields.get("id") is None:
        candidate = Game(owner=request.user)
        games.append(candidate)
    else:
        candidate = next((g for g in games if g.pk == fields["id"]),None)
        if candidate is None:
            raise Http404
    candidate.deadline, candidate.start_override = deadline,None
    candidate.platform = string(fields,"platform",90,True)
    candidate.queue = fields.get("queue",candidate.queue)
    if candidate.queue not in QUEUES:
        raise ValidationError("Неизвестная очередь.")
    span = planner.calendar_ranges(games).get(candidate.pk)
    return {"start":iso(span[0]) if span else ""}


@api(["POST"])
def schedule_day(request, pk):
    day = parse_day(request.fields.get("day"))
    with transaction.atomic():
        game = get_object_or_404(Game, owner=request.user, pk=pk)
        if not game.periods.filter(start__lte=day, end__gte=day).exists():
            if game.periods.count() >= 160:
                raise ValidationError("Максимум 160 периодов на игру.")
            game.periods.create(start=day, end=day)
    return {}


@api(["POST"])
def delete_game(request, pk):
    get_object_or_404(Game, owner=request.user, pk=pk).delete()
    return {}


@api(["POST"])
def sharing(request):
    scope = request.fields.get("scope")
    enabled = request.fields.get("enabled")
    if scope not in ("card","library","calendar") or type(enabled) is not bool:
        raise ValidationError("Проверь параметры ссылки.")
    with transaction.atomic():
        game = get_object_or_404(Game, pk=request.fields.get("game_id"), owner=request.user) if scope == "card" else None
        shares = Share.objects.filter(owner=request.user, scope=scope, game=game)
        if not enabled:
            shares.delete()
            return {}
        share = shares.first() or Share.objects.create(owner=request.user, scope=scope, game=game, token=secrets.token_urlsafe(32))
        if scope in ("calendar", "library") and "named" in request.fields:
            if type(request.fields["named"]) is not bool:
                raise ValidationError("Проверь параметры ссылки.")
            share.named = request.fields["named"]
            share.save(update_fields=["named"])
    return {"token":share.token}


@api(["GET"])
def lookup(request):
    throttle(request, "catalog", 90, 60)
    query = request.GET.get("q","").strip()
    if len(query) > 100:
        raise ValidationError("Сократи запрос до 100 символов.")
    extras = []
    if len(query) >= 2:
        try:
            extras = editions.catalog_cards(query)
        except catalog._upstream_errors:
            pass
    if editions.is_gta(query) and extras:
        return {"results":extras}
    try:
        cards = catalog.lookup(query)
    except catalog.CatalogUnavailable:
        return {"results":extras, "unavailable":not extras}
    titles = {editions.norm(c["title"]) for c in cards}
    exact = [c for c in extras if editions.norm(c["title"]) == editions.norm(query) and editions.norm(c["title"]) not in titles]
    return {"results":exact + cards + [c for c in extras if c not in exact and editions.norm(c["title"]) not in titles]}


@api(["GET"])
def metadata(request):
    throttle(request, "metadata", 90, 60)
    title = request.GET.get("title","").strip()
    if not title or len(title) > 220:
        raise ValidationError("Проверь название игры.")
    try:
        return {"info": editions.metadata(title, request.GET.get("source","")[:100])}
    except catalog._upstream_errors:
        return {"info":{}, "unavailable":True}


@api(["POST"])
def preferences(request):
    platforms = planner.platform_list(request.fields.get("platforms"))
    PlatformPreferences.objects.update_or_create(owner=request.user,defaults={"platforms":platforms})
    return {}


@api(["POST"])
def move(request, pk):
    target = request.fields.get("lane")
    anchor_id = request.fields.get("anchor")
    with transaction.atomic():
        games = list(Game.objects.filter(owner=request.user))
        by_id = {g.pk:g for g in games}
        if pk not in by_id:
            raise Http404
        game = by_id[pk]
        games.remove(game)
        if anchor_id is not None:
            if type(anchor_id) is not int or anchor_id not in by_id or anchor_id == pk:
                raise ValidationError("Проверь место карточки.")
            anchor = by_id[anchor_id]
            if planner.lane(anchor) != target:
                raise ValidationError("Полка изменилась. Обнови страницу.")
            index = games.index(anchor) + (request.fields.get("after") is True)
        else:
            index = len(games)
        planner.place_in_lane(game,target)
        games.insert(index,game)
        changed = []
        for pos, item in enumerate(games,1):
            if item.position != pos:
                item.position = pos
                changed.append(item)
        Game.objects.bulk_update(changed,["position"])
    return {}
