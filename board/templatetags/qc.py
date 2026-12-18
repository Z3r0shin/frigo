from django import template

from board.formatting import qc_datetime, qc_deadline

register = template.Library()
register.filter("qc_datetime", qc_datetime)
register.filter("qc_deadline", qc_deadline)
