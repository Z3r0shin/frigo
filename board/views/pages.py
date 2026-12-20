from datetime import timedelta

from django.db.models import F, Prefetch
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST

from board.actions import (
    KEEP, NotAllowed, accept_refusal, answer_note, answerers, can_settle, comment_note, edit_note, mark_seen,
    may_change, participants, post_note, reask_note, set_reask_blocked, tick_item, withdraw_note,
)
from board.history import history_notes
from board.shopping import buy_note, shopping_list
from board.models import BoardSettings, Category, Event, EventKind, ListItem, Member, Note, Role, Status, member_of
from board.visibility import get_visible_note, visible_notes

from .bell import read_note_notifications
from .forms import AnswerForm, NoteForm, ReaskForm

WAITING = (Status.NOUVEAU, Status.ECHU)


def _with_cards(queryset):
    events = Event.objects.select_related("actor__member").order_by("-at", "-id")
    return queryset.select_related("recipient", "category", "made_by__member").prefetch_related(
        Prefetch("events", queryset=events, to_attr="events_newest"), "items"
    )


def board_sections(user, now):
    """The board's two lists, shared with the API. A note shows in one section only."""
    notes = _with_cards(visible_notes(user))
    waiting = notes.filter(status__in=WAITING, withdrawn_at__isnull=True)
    en_attente = waiting.order_by(F("deadline").asc(nulls_last=True), "created_at", "id")
    since = now - timedelta(days=BoardSettings.get().recent_days)
    recents = (
        notes.exclude(pk__in=waiting.values("pk")).filter(changed_at__gte=since).order_by("-changed_at", "-id")
    )
    return {"recents": recents, "en_attente": en_attente}


def _who(event):
    if event.actor_id is None:
        return "Babillard"
    member = getattr(event.actor, "member", None)
    return member.name if member else "Quelqu'un"


def _decorate(note, user):
    """Attach what the templates need: latest answer, and which controls this person gets."""
    answers = [e for e in note.events_newest if e.kind == EventKind.ANSWERED]
    note.latest_answer = None
    if answers:
        e = answers[0]
        note.latest_answer = {"status": e.get_status_display(), "who": _who(e), "at": e.at, "comment": e.comment}
    note.history = [_line(e) for e in note.events_newest if e.kind != EventKind.WARNING_SENT]
    live = note.withdrawn_at is None
    open_ = live and note.closed_at is None
    mine = may_change(user, note)
    member = member_of(user)
    is_parent = member is not None and member.is_parent
    note.can_withdraw = live and mine
    note.can_edit = open_ and mine and note.first_answered_at is None
    note.can_answer = open_ and user.pk in {a.pk for a in answerers(note)}
    note.can_settle = can_settle(user, note)
    note.can_reask = note.can_settle and (is_parent or not note.reask_blocked)
    kids_own = not note.made_by_parent and not note.for_parent and note.recipient.account_id is not None
    note.can_block = open_ and is_parent and kids_own and note.first_answered_at is not None
    note.can_comment = open_ and user in participants(note)
    note.item_list = list(note.items.all()) if note.is_list else []
    note.items_done = sum(1 for i in note.item_list if i.done_at is not None)
    note.can_tick = note.status == Status.ACCEPTE and open_ and (
        user.pk in {a.pk for a in answerers(note)} or (is_parent and note.category.on_list))
    note.by_parent = note.made_by_parent
    note.maker_name = _who_account(note)
    return note


LINE_WHAT = {
    EventKind.SEEN: "Vu",
    EventKind.COMMENTED: "",
    EventKind.ITEM_DONE: "Coché",
    EventKind.ITEM_UNDONE: "Décoché",
}


def _line(event):
    """One line of a note's thread: what happened, who, when, and the words written with it."""
    if event.kind == EventKind.ANSWERED:
        what = event.get_status_display()
    else:
        what = LINE_WHAT.get(event.kind, event.get_kind_display())
    return {"kind": event.kind, "what": what, "who": _who(event), "at": event.at, "comment": event.comment}


def _who_account(note):
    member = getattr(note.made_by, "member", None)
    return member.name if member else "Quelqu'un"


def forbidden(request, exc):
    return render(request, "board/403.html", {"message": str(exc)}, status=403)


def babillard(request):
    user, now = request.user, timezone.now()
    member = member_of(user)
    sections = board_sections(user, now)
    ctx = {
        "en_attente": [_decorate(n, user) for n in sections["en_attente"]],
        "recents": [_decorate(n, user) for n in sections["recents"]],
        "answer_form": AnswerForm(),
        "recent_days": BoardSettings.get().recent_days,
    }
    return render(request, "board/babillard.html", ctx)


def historique(request):
    user, q = request.user, request.GET
    notes = history_notes(
        user, personne=q.get("personne"), statut=q.get("statut"), categorie=q.get("categorie"),
        du=q.get("du"), au=q.get("au"),
    ).order_by("-created_at", "-id")
    ctx = {
        "notes": [_decorate(n, user) for n in _with_cards(notes)],
        "kids": Member.objects.filter(role=Role.KID).order_by("name"),
        "categories": Category.objects.all(),
        "statuses": [*Status.choices, ("retiree", "Retirée")],
        "q": {k: q.get(k, "") for k in ("personne", "statut", "categorie", "du", "au")},
    }
    return render(request, "board/historique.html", ctx)


@require_http_methods(["GET", "POST"])
def note_new(request):
    user = request.user
    member = member_of(user)
    if member is None:
        return forbidden(request, NotAllowed("Ce compte n'est pas un membre de la famille."))
    form = NoteForm(request.POST or None, member=member)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            note = post_note(
                user,
                recipient=data["recipient"] if member.is_parent else member,
                text=data["text"],
                category=data["category"],
                private=data["private"],
                deadline=data["deadline"],
                now=timezone.now(),
                is_list=data["is_list"],
            )
        except NotAllowed as exc:
            return forbidden(request, exc)
        return redirect("note", public_id=note.public_id)
    return render(request, "board/note_form.html", _form_ctx(form, "Nouvelle note", editing=False))


@require_http_methods(["GET", "POST"])
def note_edit(request, public_id):
    user = request.user
    note = get_visible_note(user, public_id)
    member = member_of(user)
    if not may_change(user, note):
        return forbidden(request, NotAllowed("Vous ne pouvez pas modifier cette note."))
    if note.withdrawn_at is not None:
        return forbidden(request, NotAllowed("Cette note est retirée."))
    if note.first_answered_at is not None:
        return forbidden(request, NotAllowed("Cette note a déjà reçu une réponse."))
    initial = {
        "text": note.text, "category": note.category_id, "private": note.private, "deadline": note.deadline,
        "is_list": note.is_list,
    }
    form = NoteForm(request.POST or None, member=member, note=note, initial=initial)
    if request.method == "POST" and form.is_valid():
        data = form.cleaned_data
        try:
            edit_note(
                user, note,
                text=data["text"], category=data["category"], private=data["private"],
                deadline=data["deadline"], is_list=data["is_list"], now=timezone.now(),
            )
        except NotAllowed as exc:
            return forbidden(request, exc)
        return redirect("note", public_id=note.public_id)
    return render(request, "board/note_form.html", _form_ctx(form, "Modifier la note", editing=True, note=note))


def _form_ctx(form, title, *, editing, note=None):
    """The note form's page; `parent_ids` lets the page hide « Privé » when « Pour » is a parent."""
    parent_ids = list(Member.objects.filter(role=Role.PARENT).values_list("pk", flat=True))
    return {"form": form, "title": title, "editing": editing, "note": note, "parent_ids": parent_ids}


def note_page(request, public_id):
    user = request.user
    note = get_visible_note(user, public_id)
    mark_seen(user, note, now=timezone.now())
    read_note_notifications(user, note)
    return _note_page(request, note)


def _note_page(request, note, *, error=None, where=None, values=None, status=200):
    """The note page; after a refused action, the message sits by the form that sent it, with what was typed."""
    note = _with_cards(Note.objects.filter(pk=note.pk)).get()
    _decorate(note, request.user)
    note.history = list(reversed(note.history))  # oldest first: a conversation reads down
    ctx = {"note": note, "answer_form": AnswerForm(), "error": error, "where": where, "values": values or {}}
    return render(request, "board/note.html", ctx, status=status)


@require_POST
def note_withdraw(request, public_id):
    note = get_visible_note(request.user, public_id)
    try:
        withdraw_note(request.user, note, now=timezone.now())
    except NotAllowed as exc:
        return forbidden(request, exc)
    return redirect("note", public_id=note.public_id)


@require_POST
def note_answer(request, public_id):
    note = get_visible_note(request.user, public_id)
    form = AnswerForm(request.POST)
    if not form.is_valid():
        return forbidden(request, NotAllowed("Réponse invalide."))
    try:
        answer_note(
            request.user, note,
            status=form.cleaned_data["status"], comment=form.cleaned_data["comment"], now=timezone.now(),
        )
    except NotAllowed as exc:
        if str(exc) == "Explique ta réponse.":
            return _note_page(request, note, error=str(exc), where="answer",
                              values={"comment": form.cleaned_data["comment"]}, status=400)
        return forbidden(request, exc)
    return redirect("note", public_id=note.public_id)


@require_POST
def note_daccord(request, public_id):
    note = get_visible_note(request.user, public_id)
    try:
        accept_refusal(request.user, note, now=timezone.now())
    except NotAllowed as exc:
        return forbidden(request, exc)
    return redirect("note", public_id=note.public_id)


@require_POST
def note_reask(request, public_id):
    note = get_visible_note(request.user, public_id)
    form = ReaskForm(request.POST)
    if not form.is_valid():
        return _note_page(request, note, error=_first_error(form), where="reask", values=request.POST, status=400)
    data = form.cleaned_data
    try:
        reask_note(request.user, note, comment=data["comment"], text=data["text"] or KEEP,
                   deadline=data["deadline"], now=timezone.now())
    except NotAllowed as exc:
        if not can_settle(request.user, note):
            return forbidden(request, exc)
        return _note_page(request, note, error=str(exc), where="reask", values=request.POST, status=400)
    return redirect("note", public_id=note.public_id)


@require_POST
def note_block(request, public_id):
    note = get_visible_note(request.user, public_id)
    try:
        set_reask_blocked(request.user, note, request.POST.get("blocked") == "1", now=timezone.now())
    except NotAllowed as exc:
        return forbidden(request, exc)
    return redirect("note", public_id=note.public_id)


@require_POST
def note_comment(request, public_id):
    note = get_visible_note(request.user, public_id)
    text = request.POST.get("text", "")
    try:
        comment_note(request.user, note, text=text, now=timezone.now())
    except NotAllowed as exc:
        if request.user not in participants(note):
            return forbidden(request, exc)
        return _note_page(request, note, error=str(exc), where="comment", values={"text": text}, status=400)
    return redirect("note", public_id=note.public_id)


def _first_error(form):
    for errors in form.errors.values():
        return errors[0]
    return "Valeur invalide."


def liste(request):
    member = member_of(request.user)
    return render(request, "board/liste.html", {
        "entries": shopping_list(request.user),
        "can_tick": member is not None and member.is_parent,
    })


@require_POST
def liste_buy(request, public_id):
    note = get_visible_note(request.user, public_id)
    try:
        buy_note(request.user, note, now=timezone.now())
    except NotAllowed as exc:
        return forbidden(request, exc)
    return redirect("liste")


@require_POST
def item_tick(request, pk):
    """Tick or untick one item of a list note; back to where the button was (the list or the note)."""
    try:
        item = ListItem.objects.select_related("note").get(pk=pk)
    except ListItem.DoesNotExist:
        raise Http404("No such item") from None
    get_visible_note(request.user, item.note.public_id)
    try:
        tick_item(request.user, item, request.POST.get("done") == "1", now=timezone.now())
    except NotAllowed as exc:
        return forbidden(request, exc)
    if request.POST.get("back") == "liste":
        return redirect("liste")
    return redirect("note", public_id=item.note.public_id)
