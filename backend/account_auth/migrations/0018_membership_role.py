import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models


class Migration(migrations.Migration):
    """Gives every membership a role. Everybody who is a member becomes Admin, which is what members could do so far."""

    dependencies = [
        ("account_auth", "0017_history_attachment_names"),
        ("inventory", "0001_initial"),
    ]

    operations = [
        # The table exists already: Django made it for the plain many-to-many field.
        migrations.SeparateDatabaseAndState(
            state_operations=[
                migrations.CreateModel(
                    name="Membership",
                    fields=[
                        ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                        (
                            "customuser",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE, related_name="memberships", to=settings.AUTH_USER_MODEL,
                            ),
                        ),
                        (
                            "inventory",
                            models.ForeignKey(
                                on_delete=django.db.models.deletion.CASCADE, related_name="memberships", to="inventory.inventory",
                            ),
                        ),
                    ],
                    options={
                        "db_table": "account_auth_customuser_inventories",
                        "unique_together": {("customuser", "inventory")},
                    },
                ),
                migrations.AlterField(
                    model_name="customuser",
                    name="inventories",
                    field=models.ManyToManyField(
                        blank=True, related_name="users", through="account_auth.Membership", to="inventory.inventory",
                    ),
                ),
            ],
        ),
        migrations.AddField(
            model_name="membership",
            name="role",
            field=models.PositiveSmallIntegerField(
                choices=[(10, "Viewer"), (20, "Borrower"), (30, "Editor"), (40, "Admin")], db_default=40, default=40,
            ),
        ),
    ]
