import django.db.models.deletion
from django.db import migrations, models


def copy_items(apps, schema_editor):
    """Every request so far was for one entry."""
    LoanRequest = apps.get_model("collections", "LoanRequest")
    LoanRequestItem = apps.get_model("collections", "LoanRequestItem")
    fields = ("entry_id", "entry_name", "quantity", "starts_on", "ends_on", "booking_reference")
    LoanRequestItem.objects.bulk_create(
        [LoanRequestItem(request_id=pk, **dict(zip(fields, values, strict=True)))
         for pk, *values in LoanRequest.objects.order_by("created_at").values_list("pk", *fields)],
        batch_size=500,
    )


class Migration(migrations.Migration):

    dependencies = [
        ("collections", "0004_request_period_info"),
        ("inventory", "0022_category_prefix"),
    ]

    operations = [
        migrations.AddField(
            model_name="loanrequest",
            name="needs_everything",
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name="LoanRequestItem",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("entry_name", models.CharField(max_length=255)),
                ("quantity", models.PositiveIntegerField(default=1)),
                ("starts_on", models.DateField()),
                ("ends_on", models.DateField()),
                ("booking_reference", models.CharField(blank=True, max_length=64)),
                ("entry", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name="+", to="inventory.inventoryentry")),
                ("request", models.ForeignKey(on_delete=django.db.models.deletion.CASCADE, related_name="items", to="collections.loanrequest")),
            ],
            options={
                "ordering": ("pk",),
            },
        ),
        migrations.RunPython(copy_items, migrations.RunPython.noop),
    ]
