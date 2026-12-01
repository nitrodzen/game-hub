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
        end = max(start, min(today, game.deadline or today))
        PlayPeriod.objects.get_or_create(game=game, start=start, end=end)
        game.play_started = None
    elif game.pk and not was_tracking and previous_progress != 3 and game.progress == 3:
        PlayPeriod.objects.get_or_create(game=game, start=today, end=today)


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
