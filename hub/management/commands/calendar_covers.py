from django.core.management.base import BaseCommand
from django.db.models import F, Q

from hub.artwork import prepare_thumbnail
from hub.models import Game


class Command(BaseCommand):
    help = "Prepare missing thumbnails for existing calendar covers."
    def handle(self, **options):
        rows = list(Game.objects.exclude(cover="").filter(Q(coverthumbnail__isnull=True) |
                    ~Q(coverthumbnail__source=F("cover"))).values_list("pk","cover"))
        ready = sum(prepare_thumbnail(pk,url) for pk,url in rows)
        self.stdout.write(f"Ready {ready}/{len(rows)}")
