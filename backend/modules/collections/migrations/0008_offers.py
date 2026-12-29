import uuid

from django.db import migrations, models


def set_public_ids(apps, schema_editor):
    # AddField gives all existing rows the same default, so each one gets its own value here.
    Collection = apps.get_model("collections", "Collection")
    for collection in Collection.objects.filter(public_id=None).iterator():
        collection.public_id = uuid.uuid4()
        collection.save(update_fields=("public_id",))


class Migration(migrations.Migration):

    dependencies = [
        ("collections", "0007_kits"),
    ]

    operations = [
        migrations.AddField(
            model_name="collection",
            name="show_offers",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="collection",
            name="public_id",
            field=models.UUIDField(editable=False, null=True),
        ),
        migrations.RunPython(set_public_ids, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="collection",
            name="public_id",
            field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
        ),
    ]
