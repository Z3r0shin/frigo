from django.core.exceptions import ValidationError


class FamilyPasswordValidator:
    """At least one uppercase letter, one lowercase letter, one digit and one special character."""

    def validate(self, password, user=None):
        errors = []
        if not any(c.isupper() for c in password):
            errors.append(ValidationError("Le mot de passe doit contenir au moins une majuscule.", code="no_upper"))
        if not any(c.islower() for c in password):
            errors.append(ValidationError("Le mot de passe doit contenir au moins une minuscule.", code="no_lower"))
        if not any(c.isdigit() for c in password):
            errors.append(ValidationError("Le mot de passe doit contenir au moins un chiffre.", code="no_digit"))
        if not any(not c.isalnum() for c in password):
            errors.append(
                ValidationError("Le mot de passe doit contenir au moins un caractère spécial.", code="no_special")
            )
        if errors:
            raise ValidationError(errors)

    def get_help_text(self):
        return "Le mot de passe doit contenir une majuscule, une minuscule, un chiffre et un caractère spécial."
