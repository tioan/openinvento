from django.db import migrations


class Migration(migrations.Migration):
    """Brings the branches of the pieces and the saved filters together."""

    dependencies = [
        ("inventory", "0023_saved_filters"),
        ("inventory", "0025_merge_pieces"),
    ]

    operations = []
