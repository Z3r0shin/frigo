import json

from django.core.exceptions import ValidationError
from django.core.management import BaseCommand, CommandError
from django.db import transaction

from board.models import Member


class Command(BaseCommand):
    help = (
        "Set members' colours from a JSON file: {\"parents\": [...], \"kids\": [...]}, each entry with \"username\" "
        "(or \"name\" for a member without an account), \"color\" and, for kids, \"shades\" "
        "({\"new\", \"yes\", \"done\", \"no\"}). All or nothing."
    )

    def add_arguments(self, parser):
        parser.add_argument("path")

    def handle(self, path, **options):
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError) as error:
            raise CommandError(f"Cannot read {path}: {error}") from error
        groups = [data.get("parents", []), data.get("kids", [])] if isinstance(data, dict) else None
        if groups is None or not all(isinstance(g, list) and all(isinstance(e, dict) for e in g) for g in groups):
            raise CommandError("Expected {\"parents\": [{...}], \"kids\": [{...}]}; nothing was saved.")
        entries = groups[0] + groups[1]
        with transaction.atomic():
            for entry in entries:
                member = self._find(entry)
                color = entry.get("color", member.color)
                shades = entry.get("shades", member.shades)
                if not isinstance(color, str) or not isinstance(shades, dict) or not all(
                    isinstance(v, str) for v in shades.values()
                ):
                    raise CommandError(f"{member.name}: colour and shades must be text; nothing was saved.")
                member.color = color.lower()
                member.shades = {k: v.lower() for k, v in shades.items()}
                try:
                    member.full_clean()
                except ValidationError as error:
                    raise CommandError(f"{member.name}: {'; '.join(error.messages)}") from error
                member.save(update_fields=["color", "shades"])
        self.stdout.write(f"Colours set for {len(entries)} member(s).")

    @staticmethod
    def _find(entry):
        if entry.get("username"):
            found = Member.objects.filter(account__username=entry["username"]).first()
        else:
            found = Member.objects.filter(name=entry.get("name", ""), account__isnull=True).first()
        if found is None:
            raise CommandError(f"No member for {entry.get('username') or entry.get('name')!r}; nothing was saved.")
        return found
