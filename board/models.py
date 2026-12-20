import re
import uuid

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.utils import timezone


class Role(models.TextChoices):
    PARENT = "parent", "Parent"
    KID = "kid", "Enfant"


class Status(models.TextChoices):
    NOUVEAU = "nouveau", "Nouveau"
    ACCEPTE = "accepte", "Accepté"
    REFUSE = "refuse", "Refusé"
    FAIT = "fait", "Fait"
    ECHU = "echu", "Échu"


class EventKind(models.TextChoices):
    POSTED = "posted", "Publiée"
    EDITED = "edited", "Modifiée"
    WITHDRAWN = "withdrawn", "Retirée"
    ANSWERED = "answered", "Répondue"
    ECHU = "echu", "Échue"
    WARNING_SENT = "warning_sent", "Rappel envoyé"
    REFUSAL_OK = "refusal_ok", "Refus accepté"
    REASKED = "reasked", "Redemandée"
    REASK_BLOCKED = "reask_blocked", "Redemander bloqué"
    REASK_UNBLOCK = "reask_unblock", "Redemander débloqué"
    COMMENTED = "commented", "Commentaire"
    SEEN = "seen", "Vue"
    ITEM_DONE = "item_done", "Élément coché"
    ITEM_UNDONE = "item_undone", "Élément décoché"


COLOR_PATTERN = r"^#[0-9a-fA-F]{6}\Z"  # \Z, not $: $ also matches before a final newline
SHADE_KEYS = ("new", "yes", "done", "no")


class Member(models.Model):
    """A person on the board. The youngest kid may have no account."""

    name = models.CharField("nom", max_length=60)
    role = models.CharField("rôle", max_length=10, choices=Role.choices)
    color = models.CharField(
        "couleur", max_length=7, blank=True, default="",
        validators=[RegexValidator(COLOR_PATTERN, "Une couleur s'écrit #rrggbb.")],
    )
    # A kid's four note shades chosen by hand: {"new", "yes", "done", "no"} as #rrggbb. Missing ones are derived.
    shades = models.JSONField("nuances", default=dict, blank=True)
    account = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        verbose_name="compte",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="member",
    )

    class Meta:
        verbose_name = "membre"
        verbose_name_plural = "membres"

    def __str__(self):
        return self.name

    @property
    def is_parent(self):
        return self.role == Role.PARENT

    @property
    def group_key(self):
        """Board order of the per-person groups: kids first, then the parents."""
        return (1 if self.is_parent else 0, self.pk)

    def clean(self):
        shades = self.shades
        bad = not isinstance(shades, dict) or any(
            key not in SHADE_KEYS or not isinstance(value, str) or not re.fullmatch(COLOR_PATTERN, value)
            for key, value in shades.items()
        )
        if bad:
            raise ValidationError({"shades": "Nuances : new, yes, done et no, chacune en #rrggbb."})

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        if self.account_id is not None:
            account = self.account
            parent = self.is_parent
            if account.is_staff != parent or account.is_superuser != parent:
                account.is_staff = parent
                account.is_superuser = parent
                account.save(update_fields=["is_staff", "is_superuser"])


def member_of(user):
    """The account's Member, or None for an account that has none (e.g. a fresh createsuperuser)."""
    return Member.objects.filter(account=user).first()


class Category(models.Model):
    name = models.CharField("nom", max_length=60)
    order = models.PositiveIntegerField("ordre", default=0)
    active = models.BooleanField("active", default=True)
    on_list = models.BooleanField("sur la liste d'achats", default=False)

    class Meta:
        ordering = ["order", "name"]
        verbose_name = "catégorie"
        verbose_name_plural = "catégories"

    def __str__(self):
        return self.name


class Note(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    recipient = models.ForeignKey(Member, on_delete=models.PROTECT, related_name="notes")  # « Pour »: any member
    made_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="notes_made")
    text = models.TextField()
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="notes")
    private = models.BooleanField(default=False)
    deadline = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.NOUVEAU)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    first_answered_at = models.DateTimeField(null=True, blank=True)
    # « D'accord »: the asker accepted the refusal; the note takes no further answer, comment or « Redemander ».
    closed_at = models.DateTimeField(null=True, blank=True)
    # A parent stopped the kid from using « Redemander » on this note (until unblocked).
    reask_blocked = models.BooleanField(default=False)
    # A list note: each line of the text is an item, ticked off once the note is accepted (ListItem).
    is_list = models.BooleanField(default=False)
    created_at = models.DateTimeField(default=timezone.now)
    changed_at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return f"{self.recipient} : {self.text[:30]}"

    @property
    def made_by_parent(self):
        member = member_of(self.made_by)
        return member is not None and member.is_parent

    @property
    def for_parent(self):
        """A note between the parents: kids never see it."""
        return self.recipient.role == Role.PARENT


class ListItem(models.Model):
    note = models.ForeignKey(Note, on_delete=models.CASCADE, related_name="items")
    position = models.PositiveSmallIntegerField()
    text = models.CharField(max_length=200)
    done_at = models.DateTimeField(null=True, blank=True)
    done_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="items_done"
    )

    class Meta:
        ordering = ["position", "id"]


class Event(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    note = models.ForeignKey(Note, on_delete=models.PROTECT, related_name="events")
    kind = models.CharField(max_length=15, choices=EventKind.choices)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="events"
    )
    at = models.DateTimeField(default=timezone.now)
    status = models.CharField(max_length=10, choices=Status.choices, blank=True, default="")
    comment = models.TextField(blank=True, default="")
    data = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["at", "id"]


class Notification(models.Model):
    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="notifications")
    read_at = models.DateTimeField(null=True, blank=True)


class PushSubscription(models.Model):
    account = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.TextField(unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    created_at = models.DateTimeField(default=timezone.now)


class BoardSettings(models.Model):
    recent_days = models.PositiveIntegerField("jours des notes récentes", default=7, validators=[MinValueValidator(1)])
    warning_hour = models.PositiveSmallIntegerField(
        "heure du rappel du soir", default=19, validators=[MaxValueValidator(23)]
    )

    class Meta:
        verbose_name = "réglages du babillard"
        verbose_name_plural = "réglages du babillard"

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
