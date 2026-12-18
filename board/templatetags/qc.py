from django import template

from board.formatting import qc_datetime, qc_deadline

register = template.Library()
register.filter("qc_datetime", qc_datetime)
register.filter("qc_deadline", qc_deadline)


@register.simple_tag(takes_context=True)
def unread_bell(context):
    from board.notify import unread_count

    return unread_count(context["request"].user)
