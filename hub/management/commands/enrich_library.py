import re
from urllib.request import Request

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
            steam = re.fullmatch(r"steam:([1-9]\d{0,9})",g.source_id) or re.match(
                r"https://shared\.fastly\.steamstatic\.com/store_item_assets/steam/apps/([1-9]\d{0,9})/",g.cover)
            source = g.source_id or ("steam:"+steam[1] if steam else "")
            try:
                info = editions.metadata(g.title, source)
            except catalog._upstream_errors:
                info = {}
            release = editions.date_for(info, g.platform)
            if not g.release and g.platform == "ПК" and not info.get("releases",{}).get("ПК"):
                try:
                    if steam:
                        app_id = steam[1]
                        url = f"https://store.steampowered.com/api/appdetails?appids={app_id}&filters=release_date&l=english&cc=US"
                        details = catalog._read(Request(url))[app_id]
                        if details.get("success"):
                            label = details["data"]["release_date"]["date"]
                            release = catalog._steam_date(label)[1] or release
                    else:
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
