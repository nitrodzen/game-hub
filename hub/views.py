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

from . import artwork, catalog
from .models import Attempt, CoverThumbnail, Game, PlayPeriod, Recovery, Share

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


def game_data(game, scope="owner"):
    data = {"id":game.pk, "title":game.title, "platform":game.platform, "cover":game.cover, "deadline":iso(game.deadline)}
    if scope != "calendar":
        data.update(progress=game.progress, release=game.release)
    if scope in ("owner","library"):
        data["queue"] = game.queue
    if scope in ("owner","calendar"):
        data["periods"] = [[iso(period.start),iso(period.end)] for period in game.periods.all()]
    if scope == "owner":
        data["note"] = game.note
    return data


@never_cache
@ensure_csrf_cookie
@require_safe
def shell(request, token=None):
    context = {}
    if token:
        share = get_object_or_404(Share.objects.select_related("owner"), token=token)
        if share.scope == "calendar":
            from .previews import caption, month_start, snapshot
            month = month_start(request.GET.get("month"))
            _, description = caption(snapshot(share,month))
            origin = settings.GAMEHUB_ORIGIN
            query = "?month=" + month.strftime("%Y-%m")
            path = "/s/" + token + "/"
            context["social"] = {"title":"Игровой календарь · " + share.owner.username,
                                 "description":description, "url":origin+path+query,
                                 "image":origin+path+"preview.png"+query}
    return render(request, "hub/index.html", context)


@api(["GET"], public=True)
def state(request, token=None):
    if token:
        share = get_object_or_404(Share.objects.select_related("owner"), token=token)
        games = Game.objects.filter(owner=share.owner)
        if share.scope == "card":
            games = games.filter(pk=share.game_id)
        if share.scope == "calendar":
            games = games.filter(models_calendar_filter()).distinct()
        return {"mode":share.scope, "username":share.owner.username,
                "games":[game_data(g, share.scope) for g in games.prefetch_related("periods")]}
    if not request.user.is_authenticated:
        return {"mode":"guest"}
    games = Game.objects.filter(owner=request.user).prefetch_related("periods")
    shares = Share.objects.filter(owner=request.user).values("scope","game_id","token")
    return {"mode":"owner", "username":request.user.username, "email":getattr(getattr(request.user,"verifiedaddress",None),"address",""), "games":[game_data(g) for g in games], "shares":list(shares)}


def models_calendar_filter():
    from django.db.models import Q
    return Q(periods__isnull=False) | Q(deadline__isnull=False)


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
    with transaction.atomic():
        if pk:
            game = get_object_or_404(Game, pk=pk, owner=request.user)
        else:
            if Game.objects.filter(owner=request.user).count() >= 2000:
                raise ValidationError("Достигнут предел коллекции.")
            game = Game(owner=request.user)
        for key, limit in (("title",220),("platform",90),("note",1200),("release",100),("source_id",100)):
            if key in fields or (not pk and key in ("title","platform")):
                setattr(game, key, string(fields, key, limit, key in ("title","platform")))
        previous_cover = game.cover
        if "cover" in fields:
            game.cover = checked_cover(string(fields,"cover",500))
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
        game.save()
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
    return {"game":game_data(game)}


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
    return {"token":share.token}


@api(["GET"])
def lookup(request):
    throttle(request, "catalog", 90, 60)
    query = request.GET.get("q","").strip()
    if len(query) > 100:
        raise ValidationError("Сократи запрос до 100 символов.")
    try:
        return {"results":catalog.lookup(query)}
    except catalog.CatalogUnavailable:
        return {"results":[], "unavailable":True}
