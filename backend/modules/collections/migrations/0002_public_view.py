import uuid

from django.db import migrations, models


def set_public_ids(apps, schema_editor):
    # AddField gives all existing rows the same default, so each one gets its own value here.
    CollectionEntry = apps.get_model("collections", "CollectionEntry")
    for item in CollectionEntry.objects.filter(public_id=None).iterator():
        item.public_id = uuid.uuid4()
        item.save(update_fields=("public_id",))


class Migration(migrations.Migration):

    dependencies = [
        ("collections", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="collection",
            name="is_public",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="collection",
            name="public_token",
            field=models.CharField(blank=True, editable=False, max_length=43, null=True, unique=True),
        ),
        migrations.AddField(
            model_name="collectionentry",
            name="hidden",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="collectionentry",
            name="public_id",
            field=models.UUIDField(editable=False, null=True),
        ),
        migrations.RunPython(set_public_ids, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="collectionentry",
            name="public_id",
            field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
        ),
    ]
