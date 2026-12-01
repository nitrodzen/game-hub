from django.core.management.base import BaseCommand

from hub import catalog, editions
from hub.models import Game


class Command(BaseCommand):
    help = "Look up missing release and platform data without changing personal edits."

    def handle(self, *args, **options):
        matched = dated = 0
        for g in Game.objects.all().iterator():
            if g.release and g.catalog_info:
                continue
            try:
                info = editions.metadata(g.title, g.source_id)
            except catalog._upstream_errors:
                info = {}
            release = editions.date_for(info, g.platform)
            if not g.release and g.platform == "ПК" and not info.get("releases",{}).get("ПК"):
                try:
                    hits = catalog._steam(g.title)
                    matches = [c for c in hits if editions.norm(c["title"]) == editions.norm(g.title)]
                    if len(matches) == 1 and matches[0]["release"]:
                        release = matches[0]["release"]
                except catalog._upstream_errors:
                    pass
            if info and not g.catalog_info:
                matched += Game.objects.filter(pk=g.pk,title=g.title,catalog_info={}).update(catalog_info=info)
            if release and not g.release:
                dated += Game.objects.filter(pk=g.pk,title=g.title,platform=g.platform,release="").update(release=release)
        self.stdout.write(f"Updated platform data: {matched}. Filled releases: {dated}.")
