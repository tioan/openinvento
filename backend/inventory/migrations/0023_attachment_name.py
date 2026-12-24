from django.db import migrations, models


class Migration(migrations.Migration):
    """Stored attachments keep their name and their file."""

    dependencies = [
        ("inventory", "0022_category_prefix"),
    ]

    operations = [
        migrations.RenameField(model_name="articleattachment", old_name="original_name", new_name="name"),
        migrations.AlterField(
            model_name="articleattachment",
            name="name",
            field=models.CharField(blank=True, default="", max_length=255),
        ),
    ]
