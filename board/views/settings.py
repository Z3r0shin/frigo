from functools import wraps

from axes.models import AccessAttempt
from axes.utils import reset as axes_reset
from django import forms
from django.conf import settings
from django.contrib import messages
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods, require_POST
from rest_framework.authtoken.models import Token

from board import colors
from board.actions import NotAllowed
from board.models import COLOR_PATTERN, SHADE_KEYS, BoardSettings, Category, Member, member_of

from .pages import forbidden

MESSAGES = {
    "required": "Ce champ est obligatoire.",
    "invalid": "Valeur invalide.",
    "max_length": "Ce texte est trop long (60 caractères au plus).",
}


def parents_only(view):
    """Only a parent member gets in. Kids and accounts with no member get the French 403 page."""

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        member = member_of(request.user)
        if member is None or not member.is_parent:
            return forbidden(request, NotAllowed("Cette page est réservée aux parents."))
        return view(request, *args, **kwargs)

    return wrapper


class SettingsForm(forms.Form):
    recent_days = forms.IntegerField(
        label="Jours pendant lesquels une note modifiée reste dans « Récemment modifiés »",
        min_value=1,
        error_messages={**MESSAGES, "min_value": "Le nombre de jours doit être de 1 ou plus."},
    )
    warning_hour = forms.IntegerField(
        label="Heure du rappel du soir (0 à 23)",
        min_value=0,
        max_value=23,
        error_messages={
            **MESSAGES,
            "min_value": "L'heure doit être entre 0 et 23.",
            "max_value": "L'heure doit être entre 0 et 23.",
        },
    )


class CategoryForm(forms.Form):
    name = forms.CharField(label="Nom", max_length=60, error_messages=MESSAGES)
    order = forms.IntegerField(label="Ordre", min_value=0, required=False, error_messages=MESSAGES)
    on_list = forms.BooleanField(label="Sur la liste d'achats", required=False)

    def __init__(self, *args, category=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.category = category

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if not name:
            raise forms.ValidationError(MESSAGES["required"])
        taken = Category.objects.filter(name__iexact=name)
        if self.category is not None:
            taken = taken.exclude(pk=self.category.pk)
        if taken.exists():
            raise forms.ValidationError("Une catégorie de ce nom existe déjà.")
        return name


SHADE_LABELS = {"new": "Nouveau", "yes": "Accepté", "done": "Fait", "no": "Refusé et échu"}


class MemberColorsForm(forms.Form):
    """A member's colour and, for a kid, the four note shades. Every value is #rrggbb."""

    color = forms.RegexField(regex=COLOR_PATTERN, label="Couleur", widget=forms.TextInput(attrs={"type": "color"}),
                             error_messages={**MESSAGES, "invalid": "Une couleur s'écrit #rrggbb."})

    def __init__(self, *args, member, **kwargs):
        if not args and "initial" not in kwargs:
            shades = colors.member_shades(member.color, member.shades)
            kwargs["initial"] = {"color": member.color or shades["dot"], **{k: shades[k] for k in SHADE_KEYS}}
        super().__init__(*args, **kwargs)
        self.member = member
        if not member.is_parent:
            for key in SHADE_KEYS:
                self.fields[key] = forms.RegexField(
                    regex=COLOR_PATTERN, label=SHADE_LABELS[key], widget=forms.TextInput(attrs={"type": "color"}),
                    error_messages={**MESSAGES, "invalid": "Une couleur s'écrit #rrggbb."},
                )
        for name, field in self.fields.items():
            field.widget.attrs["id"] = f"color-{member.pk}-{name}"


def save_member_colors(member, cleaned):
    member.color = cleaned["color"].lower()
    member.shades = {} if member.is_parent else {k: cleaned[k].lower() for k in SHADE_KEYS}
    member.save(update_fields=["color", "shades"])
    return member


def locked_usernames():
    """Usernames locked out right now: enough failures, still inside the cool-off."""
    since = timezone.now() - settings.AXES_COOLOFF_TIME
    attempts = AccessAttempt.objects.filter(
        failures_since_start__gte=settings.AXES_FAILURE_LIMIT, attempt_time__gte=since
    )
    return sorted({a.username for a in attempts if a.username})


def save_board_settings(recent_days, warning_hour):
    current = BoardSettings.get()
    current.recent_days = recent_days
    current.warning_hour = warning_hour
    current.save()
    return current


def add_category(name):
    top = Category.objects.order_by("-order").values_list("order", flat=True).first()
    return Category.objects.create(name=name, order=(top or 0) + 1)


def update_category(category, *, name, order=None, on_list=None):
    category.name = name
    if order is not None:
        category.order = order
    if on_list is not None:
        category.on_list = on_list
    category.save()
    return category


def set_category_active(category, active):
    category.active = active
    category.save(update_fields=["active"])
    return category


def token_account(pk, active_only=True):
    """The account behind a token page or call: a Member's account (active ones only for a new token), or 404."""
    members = Member.objects.filter(account_id=pk).select_related("account")
    if active_only:
        members = members.filter(account__is_active=True)
    member = members.first()
    if member is None:
        raise Http404
    return member.account


def replace_token(account):
    """Atomically replace the account's token; the new key is shown once by the caller."""
    with transaction.atomic():
        Token.objects.filter(user=account).delete()
        return Token.objects.create(user=account)


def revoke_token(account):
    Token.objects.filter(user=account).delete()


def unlock_username(username):
    """Reset the lockout of a username that is locked right now. False when it is not locked."""
    if username in locked_usernames():
        axes_reset(username=username)
        return True
    return False


def _page(request, *, settings_form=None, add_form=None, bad_category=None, new_token=None, bad_colors=None):
    members = Member.objects.filter(account__is_active=True).select_related("account").order_by("name")
    palette = []
    for member in Member.objects.order_by("-role", "pk"):
        if bad_colors is not None and bad_colors[0].pk == member.pk:
            member.colors_form = bad_colors[1]
        else:
            member.colors_form = MemberColorsForm(member=member)
        palette.append(member)
    tokens = {t.user_id for t in Token.objects.all()}
    categories = []
    for category in Category.objects.all():
        if bad_category is not None and bad_category[0].pk == category.pk:
            category.form = bad_category[1]
        else:
            category.form = CategoryForm(
                initial={"name": category.name, "order": category.order, "on_list": category.on_list},
                category=category,
            )
        categories.append(category)
    current = BoardSettings.get()
    ctx = {
        "settings_form": settings_form
        or SettingsForm(initial={"recent_days": current.recent_days, "warning_hour": current.warning_hour}),
        "add_form": add_form or CategoryForm(),
        "categories": categories,
        "members": [(m, m.account_id in tokens) for m in members],
        "locked": locked_usernames(),
        "new_token": new_token,
        "palette": palette,
    }
    return render(request, "board/reglages.html", ctx)


@parents_only
@require_http_methods(["GET", "POST"])
def reglages(request):
    if request.method == "POST":
        form = SettingsForm(request.POST)
        if not form.is_valid():
            return _page(request, settings_form=form)
        save_board_settings(form.cleaned_data["recent_days"], form.cleaned_data["warning_hour"])
        messages.success(request, "Réglages enregistrés.")
        return redirect("reglages")
    return _page(request)


@parents_only
@require_POST
def category_add(request):
    form = CategoryForm(request.POST)
    if not form.is_valid():
        return _page(request, add_form=form)
    add_category(form.cleaned_data["name"])
    messages.success(request, "Catégorie ajoutée.")
    return redirect("reglages")


@parents_only
@require_POST
def category_edit(request, pk):
    category = get_object_or_404(Category, pk=pk)
    form = CategoryForm(request.POST, category=category)
    if not form.is_valid():
        return _page(request, bad_category=(category, form))
    update_category(category, name=form.cleaned_data["name"], order=form.cleaned_data["order"],
                    on_list=form.cleaned_data["on_list"])
    messages.success(request, "Catégorie enregistrée.")
    return redirect("reglages")


@parents_only
@require_POST
def category_active(request, pk):
    category = get_object_or_404(Category, pk=pk)
    set_category_active(category, bool(request.POST.get("active")))
    messages.success(request, "Catégorie réactivée." if category.active else "Catégorie retirée de la liste.")
    return redirect("reglages")


@parents_only
@require_POST
def member_colors(request, pk):
    member = get_object_or_404(Member, pk=pk)
    form = MemberColorsForm(request.POST, member=member)
    if not form.is_valid():
        return _page(request, bad_colors=(member, form))
    save_member_colors(member, form.cleaned_data)
    messages.success(request, f"Couleurs de {member.name} enregistrées.")
    return redirect("reglages")


@parents_only
@require_POST
def token_create(request, pk):
    """Replace the account's token. The key is shown on this response only."""
    account = token_account(pk)
    token = replace_token(account)
    response = _page(request, new_token={"name": account.member.name, "key": token.key})
    response["Cache-Control"] = "no-store"
    return response


@parents_only
@require_POST
def token_revoke(request, pk):
    revoke_token(token_account(pk, active_only=False))
    messages.success(request, "Jeton révoqué.")
    return redirect("reglages")


@parents_only
@require_POST
def unlock(request):
    username = request.POST.get("username", "")
    if unlock_username(username):
        messages.success(request, f"Compte « {username} » débloqué.")
    return redirect("reglages")
