"""Match a user's shelf against their last successful Steam library snapshot."""
import re

from . import editions
from .models import SteamAccount, SteamStats


PC_LABELS = {"пк", "pc", "пк / vr", "pc / vr", "steam deck", "linux", "macos", "mac", "windows",
             "pc (microsoft windows)", "pc vr", "steamvr"}


def steam_app(game):
    match = re.fullmatch(r"steam:([1-9]\d*)", game.source_id) or re.match(
        r"https://shared\.fastly\.steamstatic\.com/store_item_assets/steam/apps/([1-9]\d*)/", game.cover)
    return int(match[1]) if match else None


class LibraryIndex:
    def __init__(self, library):
        self.by_id = {item["id"]: item for item in library}
        self.by_title = {}
        for item in library:
            title = editions.norm(item["name"])
            self.by_title[title] = None if title in self.by_title else item

    def find(self, game):
        if game.platform.strip().casefold() not in PC_LABELS:
            return None
        app_id = steam_app(game)
        if app_id:
            return self.by_id.get(app_id)
        return self.by_title.get(editions.norm(game.title))


def reconcile(account, library, games, *, allow_new=True):
    """Called inside the same transaction as the library refresh or card save."""
    index = LibraryIndex(library)
    games = list(games)
    existing = SteamStats.objects.filter(account=account, game_id__in=[g.pk for g in games])
    rows = {row.game_id: row for row in existing}
    remove, create, update = [], [], []
    missing = False
    for game in games:
        row = rows.get(game.pk)
        item = index.find(game)
        if row and (not item or row.app_id != item["id"]):
            remove.append(row.pk)
            row = None
        if not item:
            missing |= game.platform.strip().casefold() in PC_LABELS
        elif row:
            if row.minutes != item.get("minutes"):
                row.minutes = item.get("minutes")
                update.append(row)
        elif allow_new:
            create.append(SteamStats(account=account, game_id=game.pk, app_id=item["id"],
                                     minutes=item.get("minutes")))
    if remove:
        SteamStats.objects.filter(pk__in=remove).delete()
    SteamStats.objects.bulk_update(update, ["minutes"])
    SteamStats.objects.bulk_create(create)
    return create, missing


def sync_saved_game(game):
    account = SteamAccount.objects.filter(owner_id=game.owner_id).first()
    if account:
        created, missing = reconcile(account, account.library, [game], allow_new=not account.sync_error)
        if missing and not account.refresh_requested:
            SteamAccount.objects.filter(pk=account.pk).update(refresh_requested=True)
        return next(iter(created), None)
