from django import template

from board import colors
from board.formatting import qc_datetime, qc_day, qc_deadline

register = template.Library()
register.filter("qc_datetime", qc_datetime)
register.filter("qc_deadline", qc_deadline)
register.filter("qc_day", qc_day)

FALLBACK = ("#e2c71d", "#bc1383", "#260bdf", "#33becc", "#688b23", "#6a34cb", "#e8742c", "#2a9d5c")


def _hex_of(member):
    if member is None:
        return FALLBACK[0]
    return member.color or FALLBACK[member.pk % len(FALLBACK)]


@register.filter
def note_style(note):
    """CSS variables for a card: the child's shades and text colours and, for a parent's note, the outline."""
    kid = note.recipient
    s = colors.member_shades(_hex_of(kid), getattr(kid, "shades", None))
    parts = []
    for key in ("new", "yes", "done", "no"):
        parts += [f"--c-{key}:{s[key]}", f"--t-{key}:{s[key + '_text']}", f"--t-{key}-alt:{s[key + '_text_alt']}"]
    maker = getattr(note.made_by, "member", None)
    if maker is not None and maker.is_parent:
        r = colors.ring(_hex_of(maker))
        parts += [f"--ring:{r['ring']}", f"--ring-tab:{r['ring_tab']}", f"--ring-text:{r['ring_text']}"]
    return ";".join(parts)


@register.filter
def dot_style(member):
    return f"--c-dot:{colors.shades(_hex_of(member))['dot']}"


@register.filter
def maker_member(note):
    return getattr(note.made_by, "member", None)


@register.simple_tag(takes_context=True)
def unread_bell(context):
    from board.notify import unread_count

    return unread_count(context["request"].user)
