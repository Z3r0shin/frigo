from django.db import migrations


class Migration(migrations.Migration):
    """A note is for any member (« Pour »), not only a kid: the field is renamed; every row keeps its value."""

    dependencies = [
        ("board", "0004_member_colors"),
    ]

    operations = [
        migrations.RenameField(model_name="note", old_name="kid", new_name="recipient"),
    ]
