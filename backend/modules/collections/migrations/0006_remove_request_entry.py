from django.db import migrations


class Migration(migrations.Migration):
    """Separate from 0005: PostgreSQL can't change a table in the transaction that wrote rows pointing to it."""

    dependencies = [
        ("collections", "0005_request_items"),
    ]

    operations = [
        migrations.RemoveField(model_name="loanrequest", name=name)
        for name in ("entry", "entry_name", "quantity", "starts_on", "ends_on", "booking_reference")
    ]
