import re

from django import template
from django.utils import timezone
from django.utils.formats import date_format

register = template.Library()


@register.filter
def num(value):
    """1234567 -> '1,234,567'."""
    try:
        return f'{int(value):,}'
    except (TypeError, ValueError):
        return value


@register.filter
def get(mapping, key):
    try:
        return mapping.get(key)
    except AttributeError:
        return None


@register.filter
def plural(count, word):
    return word if count == 1 else f'{word}s'


@register.filter
def ago(value):
    """'just now', '5 min ago', '2 hr ago', '3 d ago' - like the old frontend."""
    if not value:
        return '—'
    secs = max(0, int((timezone.now() - value).total_seconds()))
    if secs < 60:
        return 'just now'
    if secs < 3600:
        return f'{secs // 60} min ago'
    if secs < 86400:
        return f'{secs // 3600} hr ago'
    return f'{secs // 86400} d ago'


_KEEP_UPPER = {'II', 'III', 'IV', 'VI', 'VII', 'VIII', 'IX', 'XI', 'XII'}


@register.filter
def nice(name):
    """'KARIM LAMIDO' -> 'Karim Lamido', 'Ardo-kola' -> 'Ardo-Kola': the records mix
    capitals and small letters, which looks uneven side by side on a big screen."""
    return re.sub(r"[A-Za-z][A-Za-z']*",
                  lambda m: m[0] if m[0].upper() in _KEEP_UPPER else m[0][0].upper() + m[0][1:].lower(), name or '')


def _luminance(color):
    channels = []
    for i in (1, 3, 5):
        c = int(color[i:i + 2], 16) / 255
        channels.append(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


@register.filter
def ink(color):
    """Text colour that reads on a party colour: white where it is clear enough, else near-black."""
    try:
        return '#ffffff' if 1.05 / (_luminance(color) + 0.05) >= 3.4 else '#04170e'
    except (TypeError, ValueError, IndexError):
        return '#ffffff'


@register.filter
def day_time(moment):
    """'11:34' for today, '4 Dec, 11:34' for any other day, in Nigerian time."""
    if not moment:
        return ''
    local = timezone.localtime(moment)
    return date_format(local, 'H:i' if local.date() == timezone.localdate() else 'j M, H:i')
