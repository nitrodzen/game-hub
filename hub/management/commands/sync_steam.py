from datetime import timedelta

from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand
from django.db.models import F, Q
from django.utils import timezone

from hub.platform_sync import refresh_due
from hub.models import SteamAccount, SteamStats
from hub.steam import configured, refresh_library, refresh_stats


class Command(BaseCommand):
    help = "Refresh linked Steam libraries and achievements in bounded batches."

    def handle(self, *args, **options):
        refresh_due()
        if not configured():
            return
        now=timezone.now()
        due=SteamAccount.objects.filter(Q(refresh_requested=True)|Q(updated__lt=now-timedelta(hours=12))|Q(updated__isnull=True)).filter(
            Q(attempted__lt=now-timedelta(hours=1))|Q(attempted__isnull=True)|
            Q(sync_error="",attempted__lt=now-timedelta(minutes=1)))
        libraries=achievements=unavailable=0
        for account in due.order_by(F("attempted").asc(nulls_first=True))[:12]:
            try:
                refresh_library(account)
                libraries+=1
            except ValidationError:
                unavailable+=1
        due_stats=SteamStats.objects.select_related("account").defer("account__library").filter(
            Q(checked__lt=now-timedelta(hours=6))|Q(checked__isnull=True))
        for stats in due_stats.order_by(F("checked").asc(nulls_first=True))[:40]:
            try:
                if refresh_stats(stats):
                    achievements+=1
            except ValidationError:
                unavailable+=1
        self.stdout.write(f"Libraries: {libraries}. Achievement queries: {achievements}. Unavailable: {unavailable}.")
