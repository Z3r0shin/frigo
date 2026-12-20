"""The JSON API: the same actions as the pages, through the same domain modules."""
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status as http
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import ValidationError
from rest_framework.decorators import api_view
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from board.actions import (
    KEEP, NotAllowed, accept_refusal, answer_note, comment_note, edit_note, post_note, reask_note,
    set_reask_blocked, tick_item, withdraw_note,
)
from board.shopping import buy_note, shopping_list
from board.history import history_notes
from board.models import BoardSettings, Category, ListItem, Member, Note, member_of
from board.views.bell import bell_page, mark_all_read, open_notification
from board.views import push as push_logic
from board.views import settings as settings_logic
from board.views.settings import CategoryForm, SettingsForm
from board.views.pages import _with_cards, board_sections
from board.notify import unread_count
from board.visibility import get_visible_note

from .serializers import (
    AnswerInput,
    BlockInput,
    CommentInput,
    NoteInput,
    ReaskInput,
    TickInput,
    PasswordInput,
    category_json,
    notification_json,
    note_json,
)

PARENTS_ONLY = "Cette page est réservée aux parents."


class IsParent(BasePermission):
    message = PARENTS_ONLY

    def has_permission(self, request, view):
        member = member_of(request.user)
        return member is not None and member.is_parent


def _body(request):
    """The JSON body as an object, or 400."""
    if not isinstance(request.data, dict):
        raise ValidationError("Corps invalide.")
    return request.data


@api_view(["GET", "POST", "PUT", "PATCH", "DELETE"])
def not_found(request):
    raise Http404


def _fail(form):
    """Raise the first French message of an invalid Django form."""
    raise ValidationError(str(next(iter(form.errors.values()))[0]))


def _fresh(note, user):
    """The note again with its cards loaded, as JSON."""
    return note_json(_with_cards(Note.objects.filter(pk=note.pk)).get(), user)


# ---------------------------------------------------------------- notes


class NoteList(APIView):
    def get(self, request):
        user, q = request.user, request.query_params
        if q.get("vue") in ("recents", "en_attente"):
            notes = board_sections(user, timezone.now())[q["vue"]]
        else:
            notes = _with_cards(
                history_notes(
                    user, personne=q.get("personne"), statut=q.get("statut"), categorie=q.get("categorie"),
                    du=q.get("du"), au=q.get("au"),
                )
            ).order_by("-created_at", "-id")
        return Response([note_json(n, user) for n in notes])

    def post(self, request):
        user = request.user
        member = member_of(user)
        if member is None:
            raise NotAllowed("Ce compte n'est pas un membre de la famille.")
        serializer = NoteInput(data=_body(request))
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        recipient = data.get("recipient") or (None if member.is_parent else member)
        if recipient is None:
            raise ValidationError("Ce champ est obligatoire : recipient.")
        note = post_note(
            user, recipient=recipient, text=data["text"], category=data["category"], private=data.get("private", False),
            deadline=data.get("deadline"), now=timezone.now(), is_list=data.get("is_list", False),
        )
        return Response(_fresh(note, user), status=http.HTTP_201_CREATED)


class NoteDetail(APIView):
    def get(self, request, public_id):
        note = get_visible_note(request.user, public_id)
        return Response(_fresh(note, request.user))

    def patch(self, request, public_id):
        user = request.user
        note = get_visible_note(user, public_id)  # first: hidden is always 404
        serializer = NoteInput(data=_body(request), partial=True)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        edit_note(
            user, note,
            text=data.get("text", KEEP),
            category=data.get("category", KEEP),
            private=data.get("private", KEEP),
            deadline=data.get("deadline", KEEP),
            is_list=data.get("is_list", KEEP),
            now=timezone.now(),
        )
        return Response(_fresh(note, user))


class NoteWithdraw(APIView):
    def post(self, request, public_id):
        note = get_visible_note(request.user, public_id)
        withdraw_note(request.user, note, now=timezone.now())
        return Response(_fresh(note, request.user))


class NoteAnswer(APIView):
    def post(self, request, public_id):
        note = get_visible_note(request.user, public_id)
        serializer = AnswerInput(data=request.data)
        if not serializer.is_valid():
            raise NotAllowed("Réponse invalide.")  # same refusal as the page
        data = serializer.validated_data
        answer_note(request.user, note, status=data["status"], comment=data.get("comment", ""), now=timezone.now())
        return Response(_fresh(note, request.user))


class NoteDaccord(APIView):
    def post(self, request, public_id):
        note = get_visible_note(request.user, public_id)
        accept_refusal(request.user, note, now=timezone.now())
        return Response(_fresh(note, request.user))


class NoteReask(APIView):
    def post(self, request, public_id):
        note = get_visible_note(request.user, public_id)
        serializer = ReaskInput(data=_body(request))
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        reask_note(
            request.user, note, comment=data.get("comment", ""), text=data.get("text", KEEP),
            deadline=data.get("deadline", KEEP), now=timezone.now(),
        )
        return Response(_fresh(note, request.user))


class NoteBlock(APIView):
    def post(self, request, public_id):
        note = get_visible_note(request.user, public_id)
        serializer = BlockInput(data=_body(request))
        serializer.is_valid(raise_exception=True)
        set_reask_blocked(request.user, note, serializer.validated_data["blocked"], now=timezone.now())
        return Response(_fresh(note, request.user))


class NoteComment(APIView):
    def post(self, request, public_id):
        note = get_visible_note(request.user, public_id)
        serializer = CommentInput(data=_body(request))
        serializer.is_valid(raise_exception=True)
        comment_note(request.user, note, text=serializer.validated_data["text"], now=timezone.now())
        return Response(_fresh(note, request.user))


class ItemTick(APIView):
    def post(self, request, pk):
        item = get_object_or_404(ListItem.objects.select_related("note"), pk=pk)
        get_visible_note(request.user, item.note.public_id)  # hidden is always 404
        serializer = TickInput(data=_body(request))
        serializer.is_valid(raise_exception=True)
        tick_item(request.user, item, serializer.validated_data["done"], now=timezone.now())
        return Response(_fresh(item.note, request.user))


class ShoppingList(APIView):
    def get(self, request):
        return Response({"results": [
            {"note": str(e["note"].public_id), "item": e["item"].pk if e["item"] else None, "text": e["text"],
             "recipient": {"id": e["recipient"].pk, "name": e["recipient"].name}}
            for e in shopping_list(request.user)
        ]})


class ShoppingBuy(APIView):
    def post(self, request, public_id):
        note = get_visible_note(request.user, public_id)
        buy_note(request.user, note, now=timezone.now())
        return Response(_fresh(note, request.user))


# ---------------------------------------------------------------- bell


class NotificationList(APIView):
    def get(self, request):
        page = bell_page(request.user, request.query_params.get("page"))
        return Response({
            "results": [notification_json(item) for item in page],
            "page": page.number,
            "num_pages": page.paginator.num_pages,
        })


class NotificationCount(APIView):
    def get(self, request):
        return Response({"unread": unread_count(request.user)})


class NotificationReadAll(APIView):
    def post(self, request):
        mark_all_read(request.user, _body(request).get("jusqua"))
        return Response({"unread": unread_count(request.user)})


class NotificationRead(APIView):
    def post(self, request, public_id):
        note = open_notification(request.user, public_id)
        return Response({"ok": True, "note": str(note.public_id)})


# ---------------------------------------------------------------- push, account


class PushKey(APIView):
    def get(self, request):
        key = push_logic.public_key()
        if key is None:
            return Response({"detail": push_logic.UNAVAILABLE}, status=http.HTTP_503_SERVICE_UNAVAILABLE)
        return Response({"key": key})


class PushSubscribe(APIView):
    def post(self, request):
        data = request.data if isinstance(request.data, dict) else None
        if not push_logic.store_subscription(request.user, data):
            return Response({"detail": push_logic.INVALID["error"]}, status=http.HTTP_400_BAD_REQUEST)
        return Response({"ok": True})


class PasswordChange(APIView):
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "password"

    def post(self, request):
        serializer = PasswordInput(data=_body(request))
        serializer.is_valid(raise_exception=True)
        old, new = serializer.validated_data["old"], serializer.validated_data["new"]
        form = PasswordChangeForm(
            request.user, {"old_password": old, "new_password1": new, "new_password2": new}
        )
        if not form.is_valid():
            _fail(form)
        user = form.save()
        if isinstance(request.successful_authenticator, SessionAuthentication):
            update_session_auth_hash(request._request, user)
        return Response({"ok": True})


# ---------------------------------------------------------------- parents only


class ParentsWrite(APIView):
    """Reading is open to every signed-in account; writing is for parents."""

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated()]
        return [IsAuthenticated(), IsParent()]


class CategoryList(ParentsWrite):
    def get(self, request):
        return Response([category_json(c) for c in Category.objects.all()])

    def post(self, request):
        form = CategoryForm({"name": _body(request).get("name")})
        if not form.is_valid():
            _fail(form)
        category = settings_logic.add_category(form.cleaned_data["name"])
        return Response(category_json(category), status=http.HTTP_201_CREATED)


class CategoryDetail(APIView):
    permission_classes = [IsAuthenticated, IsParent]

    def patch(self, request, pk):
        category = get_object_or_404(Category, pk=pk)
        data = _body(request)
        form = CategoryForm(
            {"name": data.get("name", category.name), "order": data.get("order", category.order)}, category=category
        )
        if not form.is_valid():
            _fail(form)
        active = data.get("active", category.active)
        if not isinstance(active, bool):
            raise ValidationError("Valeur invalide.")
        settings_logic.update_category(category, name=form.cleaned_data["name"], order=form.cleaned_data["order"])
        settings_logic.set_category_active(category, active)
        return Response(category_json(category))


def _settings_json():
    current = BoardSettings.get()
    tokens = set(settings_logic.Token.objects.values_list("user_id", flat=True))
    members = Member.objects.filter(account__is_active=True).order_by("name")
    return {
        "recent_days": current.recent_days,
        "warning_hour": current.warning_hour,
        "locked": settings_logic.locked_usernames(),
        "members": [{"id": m.account_id, "name": m.name, "token": m.account_id in tokens} for m in members],
    }


class SettingsView(APIView):
    permission_classes = [IsAuthenticated, IsParent]

    def get(self, request):
        return Response(_settings_json())

    def patch(self, request):
        current = BoardSettings.get()
        data = _body(request)
        form = SettingsForm({
            "recent_days": data.get("recent_days", current.recent_days),
            "warning_hour": data.get("warning_hour", current.warning_hour),
        })
        if not form.is_valid():
            _fail(form)
        settings_logic.save_board_settings(form.cleaned_data["recent_days"], form.cleaned_data["warning_hour"])
        return Response(_settings_json())


class TokenView(APIView):
    permission_classes = [IsAuthenticated, IsParent]

    def post(self, request, pk):
        token = settings_logic.replace_token(settings_logic.token_account(pk))
        response = Response({"key": token.key}, status=http.HTTP_201_CREATED)
        response["Cache-Control"] = "no-store"
        return response

    def delete(self, request, pk):
        settings_logic.revoke_token(settings_logic.token_account(pk, active_only=False))
        return Response(status=http.HTTP_204_NO_CONTENT)


class Unlock(APIView):
    permission_classes = [IsAuthenticated, IsParent]

    def post(self, request, username):
        if not settings_logic.unlock_username(username):
            raise Http404
        return Response({"ok": True})
