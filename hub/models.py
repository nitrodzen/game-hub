from django.conf import settings
from django.db import models

class Game(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    title = models.CharField(max_length=220)
    platform = models.CharField(max_length=90)
    release = models.CharField(max_length=100, blank=True)
    cover = models.URLField(max_length=500, blank=True)
    source_id = models.CharField(max_length=100, blank=True)
    legacy_key = models.CharField(max_length=64, null=True)
    progress = models.PositiveSmallIntegerField(default=0)
    queue = models.CharField(max_length=32, default="В очереди")
    position = models.PositiveIntegerField(default=10000)
    deadline = models.DateField(null=True)
    note = models.CharField(max_length=1200, blank=True)

    plan_anchor = models.DateField(null=True)
    start_override = models.DateField(null=True)
    play_started = models.DateField(null=True)
    catalog_info = models.JSONField(default=dict, db_default={}, blank=True)

    class Meta:
        ordering = ["position", "id"]
        constraints = [models.UniqueConstraint(fields=["owner", "legacy_key"], name="unique_import_game")]

class PlayPeriod(models.Model):
    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="periods")
    start = models.DateField()
    end = models.DateField()

class PreviousNickname(models.Model):
    nickname = models.CharField(max_length=150, primary_key=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)


class Share(models.Model):
    named = models.BooleanField(default=False, db_default=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    scope = models.CharField(max_length=16)
    game = models.ForeignKey(Game, null=True, on_delete=models.CASCADE)
    token = models.CharField(max_length=64, unique=True)
    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner","scope"], condition=models.Q(game__isnull=True), name="one_global_share"),
            models.UniqueConstraint(fields=["owner","game"], condition=models.Q(game__isnull=False), name="one_game_share")
        ]

class Recovery(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    digest = models.CharField(max_length=128)

class Attempt(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    count = models.PositiveIntegerField()
    until = models.DateTimeField()

class VerifiedAddress(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    address = models.EmailField(unique=True)


class EmailChallenge(models.Model):
    key = models.CharField(max_length=64, primary_key=True)
    address = models.EmailField()
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.CASCADE)
    digest = models.CharField(max_length=64)
    expires = models.DateTimeField()
    remaining = models.PositiveSmallIntegerField(default=5)


class CoverThumbnail(models.Model):
    game = models.OneToOneField(Game, on_delete=models.CASCADE)
    source = models.URLField(max_length=500)
    image = models.BinaryField()

class PlatformPreferences(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    platforms = models.JSONField(default=list)

class SteamLinkRequest(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    state = models.CharField(max_length=64)
    expires = models.DateTimeField()


class SteamAccount(models.Model):
    owner = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    steam_id = models.CharField(max_length=17, unique=True)
    library = models.JSONField(default=list)
    refresh_requested = models.BooleanField(default=True, db_default=True)
    updated = models.DateTimeField(null=True)
    attempted = models.DateTimeField(null=True)
    sync_error = models.CharField(max_length=200, blank=True)


class SteamStats(models.Model):
    account = models.ForeignKey(SteamAccount, on_delete=models.CASCADE)
    game = models.OneToOneField(Game, on_delete=models.CASCADE)
    app_id = models.PositiveBigIntegerField()
    minutes = models.PositiveIntegerField(null=True)
    unlocked = models.PositiveIntegerField(null=True)
    total = models.PositiveIntegerField(null=True)
    checked = models.DateTimeField(null=True)

    class Meta:
        indexes = [models.Index(fields=["account","app_id"], name="steam_account_app_idx")]


class PlatformLibrary(models.Model):
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    provider = models.CharField(max_length=16)
    external_id = models.CharField(max_length=80)
    handle = models.CharField(max_length=100)
    credential = models.TextField(blank=True)
    games = models.JSONField(default=list)
    updated = models.DateTimeField(null=True)
    attempted = models.DateTimeField(null=True)
    error = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["owner", "provider"], name="one_library_per_provider"),
            models.UniqueConstraint(fields=["provider", "external_id"], name="one_owner_per_platform_id"),
        ]
