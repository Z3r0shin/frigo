from datetime import timedelta

from django import forms
from django.core.validators import MaxLengthValidator
from django.utils import timezone

from board.models import Category, Member, Role


class NoteForm(forms.Form):
    recipient = forms.ModelChoiceField(queryset=Member.objects.none(), required=False, label="Pour")
    text = forms.CharField(
        label="Note",
        widget=forms.Textarea(attrs={"rows": 4, "maxlength": 2000}),
        validators=[MaxLengthValidator(2000, message="Le texte est trop long (2000 caractères au plus).")],
    )
    category = forms.ModelChoiceField(queryset=Category.objects.none(), label="Catégorie", empty_label=None)
    private = forms.BooleanField(required=False, label="Privé (les frères et sœurs ne la voient pas)")
    deadline = forms.DateField(
        required=False, label="Pour quand (facultatif)", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )
    is_list = forms.BooleanField(required=False, label="Liste (une ligne par élément)")

    def __init__(self, *args, member, note=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.note = note
        for field in self.fields.values():
            field.error_messages = {**field.error_messages, **{
                "required": "Ce champ est obligatoire.",
                "invalid": "Valeur invalide.",
                "invalid_choice": "Choix invalide.",
            }}
        # A note keeps its own category even once retired.
        categories = Category.objects.filter(active=True)
        if note is not None:
            categories = Category.objects.filter(active=True) | Category.objects.filter(pk=note.category_id)
        self.fields["category"].queryset = categories.distinct()
        if member is not None and member.is_parent and note is None:
            # Kids first, then the other parent; never the poster.
            self.fields["recipient"].queryset = Member.objects.exclude(pk=member.pk).order_by("role", "name")
            self.fields["recipient"].required = True
            self.fields["recipient"].empty_label = "Choisir une personne"
        else:
            del self.fields["recipient"]

    def clean_deadline(self):
        deadline = self.cleaned_data["deadline"]
        unchanged = self.note is not None and deadline == self.note.deadline
        if deadline is not None and not unchanged and deadline < timezone.localdate() + timedelta(days=1):
            raise forms.ValidationError("L'échéance doit être demain ou plus tard.")
        return deadline


class AnswerForm(forms.Form):
    STATUSES = (("accepte", "Accepté"), ("refuse", "Refusé"), ("fait", "Fait"))
    status = forms.ChoiceField(choices=STATUSES, label="Réponse")
    comment = forms.CharField(required=False, label="Commentaire", validators=[MaxLengthValidator(1000, message="Le commentaire est trop long.")])


class ReaskForm(forms.Form):
    """« Redemander »: the explanation (checked in the action), and optionally a new text or deadline."""
    comment = forms.CharField(required=False, label="Pourquoi tu redemandes",
                              validators=[MaxLengthValidator(1000, message="Le commentaire est trop long.")])
    text = forms.CharField(required=False, label="La note",
                           validators=[MaxLengthValidator(2000, message="Le texte est trop long.")])
    deadline = forms.DateField(required=False, label="Pour quand (facultatif)",
                               error_messages={"invalid": "Date invalide."})
