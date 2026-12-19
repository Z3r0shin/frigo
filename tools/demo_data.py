"""Fill a PREVIEW database with a made-up family and notes in every state, for looking at the screens.

Debug mode only: it refuses to run against a production database. Run it through tools/preview.sh.
Sign in as papa, maman, léa, zoé or inès, password Abcdef1! (Théo has no account).
"""
import os
import sys
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "fridge.settings")

import django  # noqa: E402

django.setup()

from django.conf import settings  # noqa: E402
from django.utils import timezone  # noqa: E402

if not settings.DEBUG:
    sys.exit("demo_data: refusing to run outside debug mode (FRIDGE_DEBUG=1).")

from board import deadlines  # noqa: E402
from board.actions import answer_note, post_note, withdraw_note  # noqa: E402
from board.models import Member  # noqa: E402
from tests.factories import make_family  # noqa: E402

if Member.objects.exists():
    sys.exit("demo_data: this database already has members; delete the preview data folder to start over.")

f = make_family()
now = timezone.now()
today = timezone.localtime(now).date()
past = now - timedelta(days=3)


def post(actor, kid, text, category, private=False, deadline=None, at=now):
    return post_note(actor.account, kid=kid, text=text, category=category, private=private, deadline=deadline, now=at)


post(f.lea, f.lea, "J'ai besoin de nouveaux bas noirs longs", f.achats)
post(f.zoe, f.zoe, "Il me faut des bottes d'hiver", f.achats, deadline=today + timedelta(days=5))
signer = post(f.ines, f.ines, "Signer ma dictée", f.ecole, private=True, deadline=today + timedelta(days=1))
answer_note(f.papa.account, signer, status="accepte", comment="Je la signe ce soir.", now=now)
cours = post(f.lea, f.lea, "Je voudrais m'inscrire au cours de natation", f.activites)
answer_note(f.maman.account, cours, status="refuse", comment="Pas cette session, on en reparle en janvier.", now=now)
chambre = post(f.papa, f.lea, "Ranger ta chambre", f.ecole)
answer_note(f.lea.account, chambre, status="fait", comment="C'est fait !", now=now)
post(f.maman, f.zoe, "Préparer ton sac de hockey pour samedi", f.activites, deadline=today + timedelta(days=2))
post(f.papa, f.theo, "Rendez-vous chez le dentiste", f.ecole, deadline=today + timedelta(days=7))
oubli = post(f.zoe, f.zoe, "Apporter des biscuits pour la classe", f.ecole, deadline=today - timedelta(days=1), at=past)
deadlines.run_tick(now)
retiree = post(f.ines, f.ines, "Un nouveau cahier", f.achats)
withdraw_note(f.ines.account, retiree, now=now)

print("demo_data: family and notes created. Sign in as papa, maman, léa, zoé or inès, password Abcdef1!")
