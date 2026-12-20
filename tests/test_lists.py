"""List notes: one note, several items, answered as a whole, ticked off item by item."""
import pytest

from board.actions import NotAllowed, answer_note, edit_note, post_note, reask_note, split_items, tick_item
from board.models import Event, EventKind, Notification, Status
from tests.factories import at, make_family

pytestmark = pytest.mark.django_db

NOW = at(2026, 12, 17)
LATER = at(2026, 12, 18)
CHORES = "Ranger ta chambre\n\n  Vider le lave-vaisselle  \nSortir les poubelles\n"


@pytest.fixture
def fam():
    return make_family()


def chores(fam, **kw):
    args = dict(recipient=fam.lea, text=CHORES, category=fam.ecole, private=False, deadline=None, now=NOW,
                is_list=True)
    args.update(kw)
    return post_note(fam.papa.account, **args)


def items(note):
    return [i.text for i in note.items.order_by("position")]


def test_split_items_keeps_non_empty_lines_in_order():
    assert split_items(CHORES) == ["Ranger ta chambre", "Vider le lave-vaisselle", "Sortir les poubelles"]


@pytest.mark.parametrize("text", ["\n".join(f"item {i}" for i in range(31)), "x" * 201])
def test_split_items_limits(text):
    with pytest.raises(NotAllowed):
        split_items(text)


def test_empty_list_refused(fam):
    with pytest.raises(NotAllowed):
        chores(fam, text="  \n \n")


def test_post_creates_items_in_order(fam):
    note = chores(fam)
    assert note.is_list and items(note) == ["Ranger ta chambre", "Vider le lave-vaisselle", "Sortir les poubelles"]


def test_plain_note_has_no_items(fam):
    note = chores(fam, is_list=False)
    assert not note.is_list and items(note) == []


def test_edit_before_answer_replaces_items(fam):
    note = chores(fam)
    edit_note(fam.papa.account, note, text="Plier le linge\nArroser les plantes", now=NOW)
    assert items(note) == ["Plier le linge", "Arroser les plantes"]


def test_tick_only_on_accepte_by_the_answer_side(fam):
    note = chores(fam)
    first = note.items.order_by("position").first()
    with pytest.raises(NotAllowed):
        tick_item(fam.lea.account, first, True, now=NOW)  # still Nouveau
    answer_note(fam.lea.account, note, status=Status.ACCEPTE, comment="", now=NOW)
    with pytest.raises(NotAllowed):
        tick_item(fam.papa.account, first, True, now=NOW)  # the asker side does not tick
    with pytest.raises(NotAllowed):
        tick_item(fam.zoe.account, first, True, now=NOW)
    Notification.objects.all().delete()
    tick_item(fam.lea.account, first, True, now=LATER)
    first.refresh_from_db()
    assert first.done_at == LATER and first.done_by == fam.lea.account
    assert Event.objects.get(note=note, kind=EventKind.ITEM_DONE).comment == "Ranger ta chambre"
    assert not Notification.objects.exists()
    tick_item(fam.lea.account, first, False, now=LATER)
    first.refresh_from_db()
    assert first.done_at is None


def test_last_tick_makes_the_note_fait_once(fam):
    note = chores(fam)
    answer_note(fam.lea.account, note, status=Status.ACCEPTE, comment="", now=NOW)
    for item in note.items.order_by("position"):
        tick_item(fam.lea.account, item, True, now=LATER)
    note.refresh_from_db()
    assert note.status == Status.FAIT
    assert Event.objects.filter(note=note, kind=EventKind.ANSWERED, status=Status.FAIT).count() == 1
    with pytest.raises(NotAllowed):
        tick_item(fam.lea.account, note.items.first(), False, now=LATER)


def test_parents_tick_a_kids_list(fam):
    note = post_note(fam.lea.account, recipient=fam.lea, text="Crayons\nCahier", category=fam.achats,
                     private=False, deadline=None, now=NOW, is_list=True)
    answer_note(fam.papa.account, note, status=Status.ACCEPTE, comment="", now=NOW)
    tick_item(fam.maman.account, note.items.first(), True, now=LATER)


def test_reask_with_a_new_text_replaces_items_and_resets_ticks(fam):
    note = chores(fam)
    answer_note(fam.lea.account, note, status=Status.REFUSE, comment="Trop pour un soir", now=NOW)
    reask_note(fam.papa.account, note, comment="Juste deux alors", text="Ranger ta chambre\nSortir les poubelles",
               now=LATER)
    assert items(note) == ["Ranger ta chambre", "Sortir les poubelles"]
    assert all(i.done_at is None for i in note.items.all())
