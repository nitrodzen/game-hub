"""Local thumbnails for shared calendar images. Never fetch images on public reads."""
import io
import re
from http.client import HTTPException
from urllib.error import URLError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

from django.db import transaction
from PIL import Image, ImageOps

from .models import CoverThumbnail, Game


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def thumbnail_url(source):
    parts = urlsplit(source)
    patterns = {
        "images.igdb.com": r"/igdb/image/upload/t_[a-z0-9_]+/[A-Za-z0-9_]+\.jpg",
        "shared.fastly.steamstatic.com": r"/store_item_assets/steam/apps/[0-9]+/(?:[A-Za-z0-9_-]+/)?[A-Za-z0-9_-]+\.jpg",
        "www.rockstargames.com": r"/VI/_next/static/media/[A-Za-z0-9._-]+\.(?:jpg|jpeg|png)",
    }
    if parts.scheme != "https" or not re.fullmatch(patterns.get(parts.netloc, r"(?!)"),parts.path):
        return None
    return urlunsplit(("https",parts.netloc,parts.path,"imwidth=640" if parts.netloc=="www.rockstargames.com" else "",""))


def prepare_thumbnail(game_id, source):
    url = thumbnail_url(source)
    if not url:
        return False
    try:
        with build_opener(NoRedirect()).open(Request(url), timeout=3) as response:
            raw = response.read(4_000_001)
        if len(raw) > 4_000_000:
            return False
        with Image.open(io.BytesIO(raw),formats=["JPEG","PNG","WEBP"]) as img:
            if img.width * img.height > 10_000_000:
                return False
            img.thumbnail((480,320))
            thumb = ImageOps.exif_transpose(img).convert("RGB")
            out = io.BytesIO()
            thumb.save(out,"JPEG",quality=84)
    except (OSError,ValueError,URLError,HTTPException,Image.DecompressionBombError):
        return False
    with transaction.atomic():
        if not Game.objects.filter(pk=game_id,cover=source).exists():
            return False
        CoverThumbnail.objects.update_or_create(game_id=game_id,defaults={"source":source,"image":out.getvalue()})
    return True
