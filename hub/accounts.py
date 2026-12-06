"""Verified addresses, session-bound signup codes and single-use password reset links."""
import re
import secrets
from datetime import timedelta
from smtplib import SMTPException
from email.utils import make_msgid, parseaddr

from django.conf import settings
from django.contrib.auth import authenticate, login, update_session_auth_hash
from django.contrib.auth.models import User
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.db import transaction
from django.http import Http404
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode

from .models import EmailChallenge, PreviousNickname, Recovery, VerifiedAddress
from .views import string, throttle


def mail(address, subject, body, *, instruction, action, lifetime, link=False):
    try:
        sender = settings.DEFAULT_FROM_EMAIL
        domain = parseaddr(sender)[1].rsplit("@", 1)[-1]
        message = EmailMultiAlternatives(subject, body, sender, [address],
                                         headers={"Message-ID": make_msgid(domain=domain)})
        message.attach_alternative(render_to_string("hub/email.html", {
            "instruction": instruction, "action": action, "lifetime": lifetime, "link": link,
        }), "text/html")
        message.send()
    except (OSError, SMTPException) as exc:
        raise ValidationError("Почта временно недоступна. Попробуй чуть позже.") from exc


def address_from(fields):
    address = string(fields, "email", 254, True).lower()
    validate_email(address)
    return address


def password_from(fields):
    password = string(fields, "password", 256, True, strip=False)
    if len(password) < 10:
        raise ValidationError("В пароле должно быть хотя бы 10 символов.")
    return password


def name_taken(name, owner_id=None):
    return (name in {"api", "static"} or
            User.objects.filter(username=name).exclude(pk=owner_id).exists() or
            PreviousNickname.objects.filter(pk=name).exclude(owner_id=owner_id).exists())


def nickname(fields, address, owner_id=None):
    supplied = User.normalize_username(string(fields, "nickname", 48, owner_id is not None)).lower()
    if supplied:
        if not re.fullmatch(r"[\w.-]{3,48}", supplied):
            raise ValidationError("В нике допустимы 3–48 букв, цифр, точек, дефисов или подчёркиваний.")
        if name_taken(supplied, owner_id):
            raise ValidationError("Этот ник уже занят. Выбери другой.")
        return supplied
    base = re.sub(r"[^\w.-]", "", User.normalize_username(address.split("@", 1)[0]).lower())[:40]
    if len(base) < 3:
        base = "player-" + base
    candidate = base
    while name_taken(candidate):
        candidate = base + "-" + secrets.token_hex(3)
    return candidate


def update_profile(request, action):
    if not request.user.is_authenticated:
        raise Http404
    throttle(request, "profile-change", 10, 600, identity=str(request.user.pk))
    fields = request.fields
    current = string(fields, "current", 256, True, strip=False)
    with transaction.atomic():
        user = User.objects.select_for_update().get(pk=request.user.pk, is_active=True)
        if not user.check_password(current):
            raise ValidationError("Проверь текущий пароль.")
        if action == "nickname":
            name = nickname(fields, user.email, user.pk)
            if name != user.username:
                PreviousNickname.objects.get_or_create(nickname=user.username, defaults={"owner":user})
                user.username = name
                user.save(update_fields=["username"])
        else:
            password = password_from(fields)
            if password != string(fields, "repeat", 256, True, strip=False):
                raise ValidationError("Новые пароли не совпадают.")
            if password == current:
                raise ValidationError("Выбери другой пароль.")
            user.set_password(password)
            user.save(update_fields=["password"])
            EmailChallenge.objects.filter(owner=user).delete()
    if action == "password":
        update_session_auth_hash(request, user)
    return {}


def send_code(request, bind):
    address = address_from(request.fields)
    user = request.user if bind else None
    if bind:
        if not user.is_authenticated:
            raise Http404
        if VerifiedAddress.objects.filter(owner=user).exists():
            raise ValidationError("У аккаунта уже есть подтверждённая почта.")
        if not user.check_password(string(request.fields, "password", 256, True, strip=False)):
            raise ValidationError("Проверь текущий пароль.")
    throttle(request, "code-address", 1, 60, identity=address)
    throttle(request, "code-address-hour", 5, 3600, identity=address)
    token = secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(1000000):06d}"
    now = timezone.now()
    previous = request.session.get("email_challenge")
    with transaction.atomic():
        EmailChallenge.objects.filter(expires__lte=now).delete()
        if previous:
            EmailChallenge.objects.filter(pk=previous).delete()
        if not VerifiedAddress.objects.filter(address=address).exists():
            challenge = EmailChallenge.objects.create(key=token, address=address, owner=user,
                digest=salted_hmac(token, code).hexdigest(), expires=now + timedelta(minutes=10))
        else:
            challenge = None
    request.session["email_challenge"] = token
    if challenge:
        try:
            reason = "привязки почты" if bind else "регистрации"
            mail(address, "Game Hub · Код подтверждения", f"Код для {reason} в Game Hub: {code}\n\n"
                 "Введи его на сайте в течение 10 минут. Если ты не запрашивал код, письмо можно удалить.",
                 instruction=f"Код для {reason} в Game Hub", action=code, lifetime="10 минут")
        except ValidationError:
            challenge.delete()
            raise
    return {"sent":True}


def verify_code(request, bind):
    key = request.session.get("email_challenge")
    supplied = string(request.fields, "code", 6, True)
    failed = False
    if bind and not request.user.is_authenticated:
        raise Http404
    with transaction.atomic():
        challenge = EmailChallenge.objects.filter(pk=key, owner=request.user if bind else None,
            expires__gt=timezone.now(), remaining__gt=0).first()
        if not challenge:
            raise ValidationError("Код истёк. Запроси новое письмо.")
        if not constant_time_compare(salted_hmac(challenge.key, supplied).hexdigest(), challenge.digest):
            challenge.remaining -= 1
            challenge.save(update_fields=["remaining"])
            failed = True
        else:
            if VerifiedAddress.objects.filter(address=challenge.address).exists():
                raise ValidationError("Адрес уже привязан. Попробуй войти или восстановить пароль.")
            if bind:
                user = request.user
                if VerifiedAddress.objects.filter(owner=user).exists():
                    raise ValidationError("У аккаунта уже есть подтверждённая почта.")
            else:
                user = User.objects.create_user(username=nickname(request.fields,challenge.address),
                                                password=password_from(request.fields))
            VerifiedAddress.objects.create(owner=user, address=challenge.address)
            user.email = challenge.address
            user.save(update_fields=["email"])
            Recovery.objects.filter(owner=user).delete()
            challenge.delete()
    if failed:
        raise ValidationError("Неверный код подтверждения.")
    request.session.pop("email_challenge", None)
    if not bind:
        login(request, user)
    return {}


def request_reset(request):
    address = address_from(request.fields)
    throttle(request,"reset-address",1,60,identity=address)
    throttle(request,"reset-address-hour",5,3600,identity=address)
    verified = VerifiedAddress.objects.select_related("owner").filter(address=address,owner__is_active=True).first()
    lifetime = f"{settings.PASSWORD_RESET_TIMEOUT // 3600} ч"
    if verified:
        uid = urlsafe_base64_encode(force_bytes(verified.owner_id))
        token = default_token_generator.make_token(verified.owner)
        link = f"{settings.GAMEHUB_ORIGIN}/#reset/{uid}/{token}"
        mail(address, "Game Hub · Восстановление пароля",
             f"Чтобы задать новый пароль, открой ссылку:\n\n{link}\n\nСсылка действует {lifetime}. "
             "Если ты не запрашивал смену пароля, ничего делать не нужно.",
             instruction="Восстановление пароля Game Hub", action=link, lifetime=lifetime, link=True)
    return {"sent":True, "lifetime":lifetime}


def finish_reset(request):
    password = password_from(request.fields)
    try:
        user_id = int(urlsafe_base64_decode(string(request.fields,"uid",32,True)))
    except (ValueError,TypeError,OverflowError):
        user_id = 0
    token = string(request.fields,"token",128,True)
    with transaction.atomic():
        user = User.objects.filter(pk=user_id if 0 < user_id < 2**63 else 0,is_active=True,verifiedaddress__isnull=False).first()
        if not user or not default_token_generator.check_token(user,token):
            raise ValidationError("Ссылка истекла или уже использована. Запроси новое письмо.")
        user.set_password(password)
        user.save(update_fields=["password"])
    login(request,user)
    return {}


def email_account(request, action):
    if action in {"password", "nickname"}:
        return update_profile(request, action)
    if action not in {"login","register","verify","forgot","reset","bind","bind-verify"}:
        raise Http404
    throttle(request, "auth-"+action, 10 if action in ("register","forgot","bind") else 30, 600)
    if action == "login":
        name = string(request.fields,"username",254,True).lower()
        if "@" in name:
            name = VerifiedAddress.objects.filter(address=name).values_list("owner__username",flat=True).first() or ""
        user = authenticate(request, username=name, password=string(request.fields,"password",256,True,strip=False))
        if not user:
            raise ValidationError("Проверь почту или ник и пароль.")
        login(request,user)
        return {}
    if action in ("register","bind"):
        return send_code(request, action=="bind")
    if action in ("verify","bind-verify"):
        return verify_code(request, action=="bind-verify")
    if action == "forgot":
        return request_reset(request)
    return finish_reset(request)
