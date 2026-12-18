"""One error shape for the whole API: {"detail": "<French message>"}."""
from django.http import Http404
from rest_framework.exceptions import NotFound, ParseError, Throttled, ValidationError
from rest_framework.response import Response
from rest_framework.views import exception_handler

from board.actions import NotAllowed


def first_message(data):
    """The first plain message found in a (possibly nested) validation error body."""
    if isinstance(data, dict):
        data = next(iter(data.values()), "")
    if isinstance(data, (list, tuple)):
        data = data[0] if data else ""
        return first_message(data)
    return str(data)


def handler(exc, context):
    if isinstance(exc, NotAllowed):
        return Response({"detail": str(exc)}, status=403)
    if isinstance(exc, (Http404, NotFound)):
        return Response({"detail": "Introuvable."}, status=404)
    if isinstance(exc, ParseError):
        return Response({"detail": "JSON invalide."}, status=400)
    response = exception_handler(exc, context)
    if response is not None and isinstance(exc, Throttled):
        response.data = {"detail": "Trop de tentatives. Réessayez plus tard."}
    if response is not None and isinstance(exc, ValidationError):
        body = {"detail": first_message(response.data)}
        if isinstance(response.data, dict):
            body["errors"] = response.data
        response.data = body
    return response
