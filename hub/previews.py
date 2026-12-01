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
from PIL import Image, ImageDraw, ImageFont, ImageOps

from .models import CoverThumbnail, Game, PlayPeriod, Share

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
        Q(deadline__range=(month,last)) | Q(pk__in=periods.values("game_id")) |
        (Q(play_started__lte=last) & (Q(deadline__gte=month) | Q(deadline__isnull=True) | Q(play_started__gte=month)))
    ).prefetch_related(Prefetch("periods",queryset=periods))
    titles, days, thumbnails = [], {}, []
    deadlines = set()
    games = games.select_related('coverthumbnail').defer('coverthumbnail__image')
    for index, game in enumerate(games):
        titles.append(game.title)
        thumb = getattr(game,"coverthumbnail",None)
        thumbnails.append(thumb.pk if thumb and thumb.source==game.cover else None)
        spans = [(p.start, p.end) for p in game.periods.all()]
        if game.play_started:
            spans.append((game.play_started, max(game.play_started,game.deadline or last)))
        for start,end in spans:
            if start > last or end < month:
                continue
            for n in range(max(start,month).day, min(end,last).day+1):
                days.setdefault(n,set()).add(index)
        if game.deadline and month <= game.deadline <= last:
            days.setdefault(game.deadline.day,set()).add(index)
            deadlines.add(game.deadline.day)
    return {"name":share.owner.username,"month":month.isoformat(),"titles":titles,
            "days":{n:sorted(values) for n,values in days.items()}, "thumbnails":thumbnails, "deadlines":sorted(deadlines)}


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
    image=Image.new("RGB",(1600,840),"#141720")
    d=ImageDraw.Draw(image)
    def write(x,y,text,size,color="#f7f8ff",bold=False,width=None):
        face=font(size,bold)
        if width and d.textlength(text,font=face)>width:
            while text and d.textlength(text+"…",font=face)>width: text=text[:-1]
            text+="…"
        d.text((x,y),text,font=face,fill=color,anchor="lt")
    d.rounded_rectangle((38,27,84,73),radius=12,fill=COLORS[0])
    d.polygon([(61,32),(66,44),(79,50),(66,56),(61,69),(56,56),(43,50),(56,44)],fill="#20271b")
    write(101,39,"Game Hub",26,bold=True)
    write(278,32,"Игровой календарь",43,bold=True)
    write(279,87,"@"+data["name"],22,COLORS[0],True,730)
    write(1100,45,caption(data)[0],34,bold=True,width=450)
    for i,day in enumerate(WEEK):
        write(46+i*219,138,day,19,"#bdc4d2",True)
    weeks=calendar.Calendar().monthdayscalendar(month.year,month.month)
    step=644//len(weeks)
    ids=data.get("thumbnails",[])
    used={ids[i] for entries in data["days"].values() for i in entries[:3] if i<len(ids) and ids[i]}
    art={pk:Image.open(io.BytesIO(raw)).convert("RGB") for pk,raw in
         CoverThumbnail.objects.filter(pk__in=used).values_list("pk","image")} if used else {}
    for row,week in enumerate(weeks):
        for col,n in enumerate(week):
            if not n:continue
            x,y=38+col*219,174+row*step
            w,h=210,step-8
            entries=data["days"].get(n,[])
            d.rounded_rectangle((x,y,x+w,y+h),radius=9,fill="#282e39")
            visible=entries[:3]
            for j,index in enumerate(visible):
                left=x+j*w//len(visible)
                right=x+(j+1)*w//len(visible)-1
                cover=art.get(ids[index]) if index<len(ids) else None
                if cover:
                    image.paste(ImageOps.fit(cover,(right-left+1,h)),(left,y))
                else:
                    d.rectangle((left,y,right,y+h-1),fill=("#3a4548","#403e55","#52423b")[index%3])
                d.rounded_rectangle((left+3,y+h-26,right-2,y+h-3),radius=4,fill="#181b22")
                write(left+6,y+h-22,data["titles"][index],15,width=right-left-12)
            if entries:
                d.rounded_rectangle((x+4,y+4,x+45,y+32),radius=6,fill="#171b23")
            write(x+9,y+8,str(n),20,COLORS[0] if entries else "#d2d7e1",True)
            if n in data.get("deadlines",[]):
                d.polygon([(x+w-26,y+4),(x+w-6,y+4),(x+w-6,y+30),(x+w-16,y+23),(x+w-26,y+30)],fill=COLORS[0])
            if len(entries)>3:
                d.rounded_rectangle((x+50,y+5,x+101,y+31),radius=5,fill="#171b23")
                write(x+55,y+9,"+"+str(len(entries)-3),16)
    output=io.BytesIO()
    image.save(output,format="PNG")
    return output.getvalue()


@require_safe
def preview(request,token):
    share=get_object_or_404(Share.objects.select_related("owner"),token=token,scope="calendar")
    data=snapshot(share,month_start(request.GET.get("month")))
    key="social-preview-art-v2:"+hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    content=cache.get(key)
    if content is None:
        content=png(data)
        cache.set(key,content,900)
    return HttpResponse(content,content_type="image/png")
