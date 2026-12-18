from datetime import timedelta

from django import forms
from django.utils import timezone

from board.models import Category, Member, Role


class NoteForm(forms.Form):
    kid = forms.ModelChoiceField(queryset=Member.objects.none(), required=False, label="Pour")
    text = forms.CharField(label="Note", widget=forms.Textarea(attrs={"rows": 4}), max_length=2000)
    category = forms.ModelChoiceField(queryset=Category.objects.none(), label="Catégorie", empty_label=None)
    private = forms.BooleanField(required=False, label="Privé (les frères et sœurs ne la voient pas)")
    deadline = forms.DateField(
        required=False, label="Pour quand (facultatif)", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    )

    error_messages = {"required": "Ce champ est obligatoire."}

    def __init__(self, *args, member, note=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.note = note
        for field in self.fields.values():
            field.error_messages = {
                "required": "Ce champ est obligatoire.",
                "invalid": "Valeur invalide.",
                "invalid_choice": "Choix invalide.",
                "max_length": "Texte trop long.",
            }
        # A note keeps its own category even once retired.
        categories = Category.objects.filter(active=True)
        if note is not None:
            categories = Category.objects.filter(active=True) | Category.objects.filter(pk=note.category_id)
        self.fields["category"].queryset = categories.distinct()
        if member is not None and member.is_parent and note is None:
            self.fields["kid"].queryset = Member.objects.filter(role=Role.KID).order_by("name")
            self.fields["kid"].required = True
        else:
            del self.fields["kid"]

    def clean_deadline(self):
        deadline = self.cleaned_data["deadline"]
        unchanged = self.note is not None and deadline == self.note.deadline
        if deadline is not None and not unchanged and deadline < timezone.localdate() + timedelta(days=1):
            raise forms.ValidationError("L'échéance doit être demain ou plus tard.")
        return deadline


class AnswerForm(forms.Form):
    STATUSES = (("accepte", "Accepté"), ("refuse", "Refusé"), ("fait", "Fait"))
    status = forms.ChoiceField(choices=STATUSES, label="Réponse")
    comment = forms.CharField(required=False, label="Commentaire", max_length=1000)
