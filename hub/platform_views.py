import os
import re
import secrets
import time
from urllib.parse import quote

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect
from django.views.decorators.http import require_GET

from . import psray
from .models import PlatformLibrary, SteamAccount
from .platform_sync import cipher, xbox_api
from .views import api, throttle


def pending_psn(request):
    pending = request.session.get("psn_challenge", [])
    if len(pending) == 4 and pending[0] == request.user.pk and pending[3] > time.time():
        return pending
    return None


@api(["GET"])
def accounts(request):
    rows = PlatformLibrary.objects.filter(owner=request.user).values("provider", "handle", "updated", "error")
    pending = pending_psn(request)
    steam = SteamAccount.objects.filter(owner=request.user).values("updated", "sync_error").first()
    return {"steam":steam, "psn_pending_handle":pending[1] if pending else "", "accounts":list(rows), "xbox_ready":bool(os.getenv("GAMEHUB_XBL_PUBLIC") and os.getenv("GAMEHUB_XBL_SECRET"))}


@api(["POST"])
def xbox_start(request):
    if not os.getenv("GAMEHUB_XBL_PUBLIC") or not os.getenv("GAMEHUB_XBL_SECRET"):
        raise ValidationError("Регистрация Game Hub в OpenXBL ещё не завершена.")
    if PlatformLibrary.objects.filter(owner=request.user, provider="xbox").exists():
        raise ValidationError("Xbox уже подключён.")
    throttle(request, "xbox-start", 10, 600, identity=str(request.user.pk))
    request.session.pop("xbox_candidate", None)
    request.session["xbox_started"] = [request.user.pk, time.time()]
    return {"url":"https://api.xbl.io/app/auth/" + quote(os.environ["GAMEHUB_XBL_PUBLIC"], safe="")}


@require_GET
def xbox_return(request):
    # OpenXBL documents a fixed redirect URI. Stage the identity and require a
    # CSRF-protected confirmation showing the handle before linking anything.
    started = request.session.pop("xbox_started", [])
    code = request.GET.get("code", "")
    if (not request.user.is_authenticated or len(started) != 2 or started[0] != request.user.pk
            or time.time()-started[1] > 600 or not 1 <= len(code) <= 1024):
        return redirect("/#xbox-expired")
    try:
        data = xbox_api("app/claim", payload={"code":code, "app_key":os.environ["GAMEHUB_XBL_SECRET"]})
        uid = str(data.get("xuid",""))
        handle, key = data.get("gamertag"), data.get("app_key")
        if not re.fullmatch(r"[0-9]{1,20}",uid) or not isinstance(handle,str) or not 0 < len(handle) <= 100 or not isinstance(key,str) or not 0 < len(key) <= 1024:
            raise ValidationError("Некорректный ответ Xbox.")
        request.session["xbox_candidate"] = {"user":request.user.pk, "expires":time.time()+300, "id":uid,
            "handle":handle, "key":cipher().encrypt(key.encode()).decode(), "confirmation":secrets.token_urlsafe(24)}
    except (ValidationError, KeyError):
        return redirect("/#xbox-expired")
    return redirect("/#xbox-confirm")


@api(["GET","POST"])
def xbox_confirm(request):
    candidate = request.session.get("xbox_candidate") or {}
    if candidate.get("user") != request.user.pk or candidate.get("expires",0) < time.time():
        raise ValidationError("Подтверди вход в Xbox ещё раз.")
    if request.method == "GET":
        return {"handle":candidate["handle"], "confirmation":candidate["confirmation"]}
    if request.fields.get("confirmation") != candidate["confirmation"]:
        raise ValidationError("Подтверди выбранный профиль Xbox.")
    request.session.pop("xbox_candidate",None)
    try:
        with transaction.atomic():
            PlatformLibrary.objects.create(owner=request.user, provider="xbox", external_id=candidate["id"],
                handle=candidate["handle"], credential=candidate["key"])
    except IntegrityError:
        raise ValidationError("Профиль Xbox уже подключён.") from None
    return {}


@api(["POST"])
def xbox_queue(request):
    from django.utils import timezone
    from datetime import timedelta
    from django.db.models import Q
    throttle(request, "xbox-refresh", 3, 3600, identity=str(request.user.pk))
    account = PlatformLibrary.objects.filter(owner=request.user, provider="xbox")
    if not account.filter(Q(attempted__isnull=True) | Q(attempted__lt=timezone.now()-timedelta(minutes=15))).update(
            updated=None, attempted=None):
        raise ValidationError("Синхронизация уже запланирована или недавно запускалась.")
    return {}


@api(["POST"])
def unlink(request, provider):
    if provider not in ("xbox", "psn"):
        raise ValidationError("Неизвестный источник.")
    PlatformLibrary.objects.filter(owner=request.user, provider=provider).delete()
    request.session.pop("xbox_candidate", None)
    return {}

@api(["POST"])
def psn_start(request):
    throttle(request, "psn-start", 10, 3600, identity=str(request.user.pk))
    handle = request.fields.get("handle")
    if not isinstance(handle, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{2,32}", handle.strip()):
        raise ValidationError("Введи свой PSN Online ID.")
    handle = handle.strip()
    pending = pending_psn(request)
    if pending and pending[1].casefold() == handle.casefold():
        return {"marker":pending[2], "handle":pending[1]}
    marker = "GH-" + secrets.token_hex(8)
    request.session["psn_challenge"] = [request.user.pk, handle, marker, time.time()+3600]
    return {"marker":marker,"handle":handle}


@api(["POST"])
def psn_confirm(request):
    throttle(request,"psn-confirm",12,3600,identity=str(request.user.pk))
    pending = pending_psn(request)
    if not pending:
        raise ValidationError("Запроси новый код для профиля PlayStation.")
    record = psray.profile(pending[1])
    fields = [record.get("about_me")]
    for field in ("text_left","text_right"):
        section = record.get(field)
        if isinstance(section,dict):
            fields.extend(section.get(k) for k in ("body","title"))
    if record.get("is_profile_public") is not True or not any(
            pending[2] in text for text in fields if isinstance(text,str)):
        raise ValidationError("Код пока не виден в открытом профиле PSRay. Обнови профиль и попробуй снова.")
    uid = str(record.get("account_id",""))
    if not re.fullmatch(r"[0-9]{1,20}",uid):
        raise ValidationError("PSRay не вернул идентификатор аккаунта.")
    try:
        with transaction.atomic():
            account = PlatformLibrary.objects.create(owner=request.user,provider="psn",external_id=uid,handle=record["psnid"])
    except IntegrityError:
        raise ValidationError("Этот профиль уже подключён.") from None
    request.session.pop("psn_challenge",None)
    return {"handle":account.handle}
