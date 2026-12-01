import calendar
import hashlib
import io
import json
import os
import re
from datetime import date
from functools import lru_cache

from django.core.cache import cache
from django.db.models import Prefetch, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.http import require_safe
from PIL import Image, ImageDraw, ImageFont

from .models import Game, PlayPeriod, Share

MONTHS = "Январь Февраль Март Апрель Май Июнь Июль Август Сентябрь Октябрь Ноябрь Декабрь".split()
COLORS = ("#d5f86c","#a2baff","#f8b48a")
WEEK = ("ПН","ВТ","СР","ЧТ","ПТ","СБ","ВС")


def month_start(value):
    if re.fullmatch(r"[1-9]\d{3}-(0[1-9]|1[0-2])", value or ""):
        return date.fromisoformat(value+"-01")
    return timezone.localdate().replace(day=1)


def snapshot(share, month):
    last = month.replace(day=calendar.monthrange(month.year,month.month)[1])
    periods = PlayPeriod.objects.filter(start__lte=last,end__gte=month)
    games = Game.objects.filter(owner_id=share.owner_id).filter(
        Q(deadline__range=(month,last)) | Q(pk__in=periods.values("game_id"))
    ).prefetch_related(Prefetch("periods",queryset=periods))
    titles, days = [], {}
    for index, game in enumerate(games):
        titles.append(game.title)
        for period in game.periods.all():
            for n in range(max(period.start,month).day, min(period.end,last).day+1):
                days.setdefault(n,set()).add(index)
        if game.deadline and month <= game.deadline <= last:
            days.setdefault(game.deadline.day,set()).add(index)
    return {"name":share.owner.username,"month":month.isoformat(),"titles":titles,
            "days":{n:sorted(values) for n,values in days.items()}}


def caption(data):
    month = date.fromisoformat(data["month"])
    label = f"{MONTHS[month.month-1]} {month.year}"
    count=len(data["titles"])
    desc = (f"{label} · Игр в планах: {count}. " + ", ".join(data["titles"][:3])[:150]
            if count else f"{label} · Пока свободный месяц.")
    return label, desc


@lru_cache(maxsize=24)
def font(size,bold=False):
    if os.name == "nt":
        filename="segoeuib.ttf" if bold else "segoeui.ttf"
        path=os.path.join(os.environ["WINDIR"],"Fonts",filename)
    else:
        path="/usr/share/fonts/truetype/dejavu/DejaVuSans"+("-Bold" if bold else "")+".ttf"
    return ImageFont.truetype(path,size)


def png(data):
    month=date.fromisoformat(data["month"])
    image=Image.new("RGB",(1200,630),"#141720")
    d=ImageDraw.Draw(image)
    def write(x,y,text,size,color="#f7f8ff",bold=False,width=None):
        face=font(size,bold)
        if width and d.textlength(text,font=face)>width:
            while text and d.textlength(text+"…",font=face)>width: text=text[:-1]
            text+="…"
        d.text((x,y),text,font=face,fill=color,anchor="lt")
    d.rounded_rectangle((47,42,99,94),radius=15,fill=COLORS[0])
    d.polygon([(73,49),(78,63),(92,68),(78,74),(73,88),(68,74),(54,68),(68,63)],fill="#20271b")
    write(114,54,"Game Hub",29,bold=True)
    write(51,157,"Игровой",69,bold=True)
    write(51,238,"календарь",69,bold=True)
    write(54,338,"@"+data["name"],29,COLORS[0],True,485)
    d.line((54,407,515,407),fill="#3e424f",width=2)
    if data["titles"]:
        for i,title in enumerate(data["titles"][:3]):
            y=442+i*47
            d.rounded_rectangle((56,y+2,65,y+21),radius=4,fill=COLORS[i])
            write(81,y,title,23,width=440)
    else:
        write(54,449,"В этом месяце пока свободно",23,"#b5bdcc")
    d.rounded_rectangle((561,40,1153,588),radius=30,fill="#222734",outline="#3b4252",width=2)
    write(597,79,caption(data)[0],37,bold=True)
    for i,day in enumerate(WEEK):
        write(609+i*74,158,day,17,"#b4bdce",True)
    for row,week in enumerate(calendar.Calendar().monthdayscalendar(month.year,month.month)):
        for col,n in enumerate(week):
            if not n:continue
            x,y=596+col*74,201+row*61
            entries=data["days"].get(n,[])
            d.rounded_rectangle((x,y,x+62,y+50),radius=10,fill="#384236" if entries else "#2b303d")
            write(x+11,y+9,str(n),21,COLORS[0] if entries else "#e2e6ef",bool(entries))
            for j,index in enumerate(entries[:3]):
                d.rounded_rectangle((x+10+j*15,y+39,x+20+j*15,y+42),radius=2,fill=COLORS[index%3])
    output=io.BytesIO()
    image.save(output,format="PNG")
    return output.getvalue()


@require_safe
def preview(request,token):
    share=get_object_or_404(Share.objects.select_related("owner"),token=token,scope="calendar")
    data=snapshot(share,month_start(request.GET.get("month")))
    key="social-preview-v1:"+hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    content=cache.get(key)
    if content is None:
        content=png(data)
        cache.set(key,content,900)
    return HttpResponse(content,content_type="image/png")
