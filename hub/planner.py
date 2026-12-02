from bisect import bisect_right
from collections import defaultdict
from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone

from .models import PlayPeriod

LANES = ("finished", "playing", "waiting", "paused")


def lane(game):
    if game.queue == "Отложена":
        return "paused"
    return ("waiting", "playing", "finished", "finished")[game.progress]


def tracks_days(game):
    return game.progress in (1, 2) and game.queue != "Отложена"


def update_play_dates(game, was_tracking, previous_progress):
    today = timezone.localdate()
    if tracks_days(game):
        if not game.play_started:
            game.play_started = today
    elif game.play_started:
        start = game.play_started
        end = max(start, today if game.progress == 3 else min(today, game.deadline or today))
        PlayPeriod.objects.get_or_create(game=game, start=start, end=end)
        game.play_started = None
    elif game.pk and not was_tracking and previous_progress != 3 and game.progress == 3:
        PlayPeriod.objects.get_or_create(game=game, start=today, end=today)


def finish_verified(games):
    """Apply a confirmed achievement completion inside the caller's transaction."""
    for game in games.exclude(progress=3):
        previous = game.progress
        tracking = tracks_days(game)
        game.progress = 3
        if game.queue == "Отложена":
            game.queue = "В очереди"
        if game.play_started:
            update_play_dates(game, tracking, previous)
        game.save(update_fields=["progress", "queue", "play_started"])


def place_in_lane(game, target):
    if target not in LANES:
        raise ValidationError("Выбери раздел полки.")
    if lane(game) == target:
        return
    tracking, progress = tracks_days(game), game.progress
    if target == "paused":
        game.queue = "Отложена"
    else:
        if game.queue == "Отложена":
            game.queue = "В очереди"
        game.progress = {"waiting": 0, "playing": 1, "finished": max(2, progress)}[target]
    update_play_dates(game, tracking, progress)
    game.save(update_fields=["queue", "progress", "play_started"])


def platform_list(values):
    if not isinstance(values, list) or len(values) > 60:
        raise ValidationError("Можно выбрать до 60 платформ.")
    result = []
    for value in values:
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= 90:
            raise ValidationError("Проверь название платформы.")
        value = value.strip()
        if value not in result:
            result.append(value)
    return result

def platform_queue(label):
    label = " ".join(label.casefold().split())
    if label in {"пк", "пк / vr", "пк/vr", "pc", "pc / vr", "pc/vr", "windows", "microsoft windows"}:
        return "pc"
    return {"ps5 pro":"ps5", "playstation 5":"ps5", "playstation 5 pro":"ps5"}.get(label,label)


def calendar_ranges(games):
    """Inclusive windows by game ID. Explicit starts may overlap the deadline queue."""
    windows, previous = {}, {}
    finished = defaultdict(list)
    for game in games:
        if game.progress == 3:
            ends = [period.end for period in game.periods.all()]
            if ends:
                finished[platform_queue(game.platform)].append(max(ends))
    for ends in finished.values():
        ends.sort()
    candidates = (g for g in games if g.queue != "Отложена" and g.progress != 3 and (g.deadline or g.play_started))
    for game in sorted(candidates,key=lambda g:(g.deadline or date.max, g.position, g.pk or 0)):
        key = platform_queue(game.platform)
        start = game.start_override or game.play_started
        if not game.deadline:
            if start:
                windows[game.pk] = (start,None)
            continue
        if not start:
            prior = previous.get(key)
            ends = finished.get(key,[])
            index = bisect_right(ends,game.deadline)
            if index:
                prior = max(prior or date.min,ends[index-1])
            if prior is None:
                start = min(game.plan_anchor or timezone.localdate(),game.deadline)
            elif prior < game.deadline:
                start = prior + timedelta(days=1)
        if start:
            windows[game.pk] = (start,max(start,game.deadline))
        previous[key] = game.deadline
    return windows
