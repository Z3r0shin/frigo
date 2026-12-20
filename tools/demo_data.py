"""Fill a PREVIEW database with a family and notes in every state, for looking at the screens.

Debug mode only: it refuses to run against a production database. Run it through tools/preview.sh.
The family is made up unless a JSON file names it (FRIDGE_PREVIEW_FAMILY, default
~/.local/share/frigo-preview/family.json, kept outside the repository):
  {"parents": [{"username": "papa", "name": "Papa", "color": "#688b23"}, ...],
   "kids":    [{"username": "léa", "name": "Léa", "color": "#e2c71d", "shades": {"new": "#e2c71d", "no": "#AA9B65", "done": "#F1DB7D", "yes": "#EED669"}}, {"username": null, "name": "Théo", ...}]}
Every account's password is Abcdef1!
"""
import json
import os
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "fridge.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.contrib.auth import get_user_model  # noqa: E402
from django.utils import timezone  # noqa: E402

if not settings.DEBUG:
    sys.exit("demo_data: refusing to run outside debug mode (FRIDGE_DEBUG=1).")

from board import deadlines  # noqa: E402
from board.actions import comment_note, mark_seen, reask_note, tick_item  # noqa: E402
from board.actions import answer_note, post_note, withdraw_note  # noqa: E402
from board.models import Category, Member, Role  # noqa: E402

PASSWORD = "Abcdef1!"
MADE_UP = {
    "parents": [
        {"username": "papa", "name": "Papa", "color": "#688b23"},
        {"username": "maman", "name": "Maman", "color": "#6a34cb"},
    ],
    "kids": [
        {"username": "léa", "name": "Léa", "color": "#e2c71d", "shades": {"new": "#e2c71d", "no": "#AA9B65", "done": "#F1DB7D", "yes": "#EED669"}},
        {"username": "zoé", "name": "Zoé", "color": "#bc1383", "shades": {"new": "#bc1383", "no": "#9C6481", "done": "#DA7BAF", "yes": "#EC41B3"}},
        {"username": "inès", "name": "Inès", "color": "#260bdf", "shades": {"new": "#260bdf", "no": "#7259A7", "done": "#9169EE", "yes": "#7763F8"}},
        {"username": None, "name": "Théo", "color": "#33becc", "shades": {"new": "#33becc", "no": "#70999E", "done": "#7DD0DA", "yes": "#58CBD5"}},
    ],
}

if Member.objects.exists():
    sys.exit("demo_data: this database already has members; run tools/preview.sh reset to start over.")

family_file = Path(os.environ.get("FRIDGE_PREVIEW_FAMILY", Path.home() / ".local/share/frigo-preview/family.json"))
family = json.loads(family_file.read_text("utf-8")) if family_file.is_file() else MADE_UP


def member(entry, role):
    account = None
    if entry.get("username"):
        account = get_user_model().objects.create_user(username=entry["username"], password=PASSWORD)
    return Member.objects.create(name=entry["name"], role=role, color=entry.get("color", ""),
                                 shades=entry.get("shades", {}), account=account)


parents = [member(e, Role.PARENT) for e in family["parents"]]
kids = [member(e, Role.KID) for e in family["kids"]]
p1, p2 = parents[0], parents[-1]
achats = Category.objects.create(name="Achats", order=0, on_list=True)
ecole = Category.objects.create(name="École", order=1)
activites = Category.objects.create(name="Activités", order=2)

now = timezone.now()
today = timezone.localtime(now).date()
past = now - timedelta(days=3)


def post(by, kid, text, category, private=False, deadline=None, at=now, is_list=False):
    return post_note(by.account, recipient=kid, text=text, category=category, private=private, deadline=deadline,
                     now=at, is_list=is_list)


def answer(by, note, status, comment=""):
    answer_note(by.account, note, status=status, comment=comment, now=now)


NEEDS = [
    ("Il me faut des bottes d'hiver", achats), ("J'ai besoin d'une calculatrice", ecole),
    ("Je voudrais m'inscrire au soccer", activites), ("Des nouveaux bas noirs longs", achats),
    ("Signer ma dictée", ecole), ("Un cahier quadrillé", achats), ("Aller au cinéma avec mes amies", activites),
    ("Une sortie au musée avec l'école", ecole), ("Des écouteurs", achats), ("Un cours de dessin", activites),
]
TASKS = ["Ranger ta chambre", "Vider le lave-vaisselle", "Sortir le recyclage", "Préparer ton sac pour demain"]

for i, kid in enumerate(k for k in kids if k.account):
    need = lambda j: NEEDS[(i * 3 + j) % len(NEEDS)]  # noqa: E731
    text, cat = need(0)
    post(kid, kid, text, cat, deadline=today + timedelta(days=2 + i))                          # Nouveau
    text, cat = need(1)
    answer(p1, post(kid, kid, text, cat, private=(i == 0)), "accepte", "D'accord, samedi.")    # Accepté
    text, cat = need(2)
    answer(p2, post(kid, kid, text, cat), "refuse", "Pas cette fois-ci.")                     # Refusé
    answer(kid, post(p1, kid, TASKS[i % len(TASKS)], ecole), "fait", "C'est fait !")         # Fait, outline p1
    post(p2, kid, TASKS[(i + 1) % len(TASKS)], ecole, deadline=today + timedelta(days=1))     # Nouveau, outline p2
    post(kid, kid, "Apporter des biscuits pour la classe", ecole,
         deadline=today - timedelta(days=1), at=past)                                          # Échu after the tick
    if i == 1:
        withdraw_note(kid.account, post(kid, kid, "Un nouveau sac à dos", achats), now=now)    # Retirée

for kid in (k for k in kids if not k.account):
    post(p1, kid, "Rendez-vous chez le dentiste", ecole, deadline=today + timedelta(days=6))  # Nouveau
    answer(p1, post(p2, kid, "Des souliers neufs", achats), "accepte", "On y va dimanche.")   # Accepté
    answer(p2, post(p1, kid, "Inscription au camp de jour", activites), "fait")               # Fait
    answer(p1, post(p2, kid, "Une tablette", achats), "refuse", "Trop tôt.")                  # Refusé

# v.0.6: a refusal talked over, a list of chores, a shopping list, a note between the parents.
first = next(k for k in kids if k.account)
second = [k for k in kids if k.account][1]
talk = post(p1, first, "Ranger ta chambre avant le souper", ecole)
mark_seen(first.account, talk, now=now)
answer(first, talk, "refuse", "J'ai un examen demain")
comment_note(p1.account, talk, text="Après ton examen alors ?", now=now)
chores = post(p2, second, "Vider le lave-vaisselle\nSortir les poubelles\nNourrir le chat", ecole, is_list=True)
answer(second, chores, "accepte")
tick_item(second.account, chores.items.first(), True, now=now)
school = post(first, first, "Crayons de couleur\nCahier ligné\nGomme", achats, is_list=True)
answer(p2, school, "accepte", "Je passe au magasin demain.")
asked = post(second, second, "Une nouvelle console", achats)
answer(p1, asked, "refuse", "")
reask_note(second.account, asked, comment="Je vais payer la moitié avec mes sous", now=now)
post(p1, p2, "Appeler le garage pour les pneus", achats, deadline=today + timedelta(days=3))

deadlines.run_tick(now)
names = ", ".join(m.account.username for m in parents + kids if m.account)
print(f"demo_data: {len(parents) + len(kids)} members and their notes created. Sign in as {names}, password {PASSWORD}")
