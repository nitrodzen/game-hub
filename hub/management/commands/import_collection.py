import hashlib
import json
from datetime import datetime
from pathlib import Path

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils.crypto import salted_hmac

from hub.models import Game, Recovery
from hub.views import QUEUES, checked_cover


class Command(BaseCommand):
    help = "Preview or import a private legacy collection into its owner's account."

    def add_arguments(self, parser):
        parser.add_argument("collection", type=Path)
        parser.add_argument("--owner-file", type=Path, required=True)
        parser.add_argument("--apply", action="store_true")

    @transaction.atomic
    def handle(self, collection, owner_file, apply, **options):
        entries = json.loads(collection.read_text(encoding="utf-8-sig"))
        credentials = json.loads(owner_file.read_text(encoding="utf-8-sig"))
        user = User.objects.filter(username=credentials["username"]).first()
        if user and not user.check_password(credentials["password"]):
            raise CommandError("Owner account already exists with different credentials.")
        if apply and not user:
            user = User.objects.create_user(username=credentials["username"], password=credentials["password"])
            Recovery.objects.create(owner=user, digest=salted_hmac("recovery",credentials["recovery"]).hexdigest())
        created = deadlines = 0
        for row in entries:
            title, platform, status = row["name"], row["platform"], row["status"]
            deadline = datetime.strptime(row["date"], "%d.%m.%Y").date() if row["date"] != "Без срока" else None
            deadlines += bool(deadline)
            steam_id = row.get("app")
            cover = row.get("cover") or (f"https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{int(steam_id)}/header.jpg" if steam_id else "")
            defaults = dict(title=title, platform=platform, note=row.get("note",""), deadline=deadline,
                            queue=status if status in QUEUES else "В очереди", position=row.get("order") or 10000,
                            cover=checked_cover(cover), progress={"В процессе":1,"Пройдена":2}.get(status,0))
            key = hashlib.sha256((platform+"\0"+title).encode()).hexdigest()
            if apply:
                _, fresh = Game.objects.get_or_create(owner=user,legacy_key=key,defaults=defaults)
                created += fresh
        self.stdout.write(f"Input {len(entries)} games, {deadlines} deadlines. Created {created}.")
