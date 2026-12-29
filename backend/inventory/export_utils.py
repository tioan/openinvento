import csv
import io
import json
import logging
import tempfile
import zipfile
from pathlib import PurePosixPath
from shutil import copyfileobj

from modules.export_columns import export_columns
from openinvento.csv_cells import defused

from .history import history_data
from .models import (
    ArticleAttachment,
    ArticleCategory,
    CategoryField,
    EntryHistory,
    EntryPhoto,
    EntryTemplate,
    InventoryEntry,
    Piece,
)
from .serializers import (
    ArticleAttachmentSerializer,
    ArticleCategorySerializer,
    CategoryFieldSerializer,
    EntryPhotoSerializer,
    InventoryEntrySerializer,
    InventorySerializer,
    PieceSerializer,
)
from .template_serializers import EntryTemplateSerializer

logger = logging.getLogger(__name__)

_HISTORY_COLUMNS = ("at", "entry", "entry_name", "entry_type", "kind", "changes", "source")
_HISTORY_CHUNK = 1000


def _cell(value):
    """A value as the tables contain it: nested data as JSON, texts safe to open in a spreadsheet."""
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return defused(value) if isinstance(value, str) else value


def _write_history(archive, inventory, with_names):
    """history.csv, oldest first. The name of an API key can say whose it is, so it counts as a name."""
    columns = (*_HISTORY_COLUMNS, "source_name", "user") if with_names else _HISTORY_COLUMNS
    rows = EntryHistory.objects.filter(inventory=inventory).select_related("user").order_by("id")
    with archive.open("history.csv", "w") as file, io.TextIOWrapper(file, "utf-8-sig", newline="") as text:
        writer = csv.writer(text)
        writer.writerow(columns)
        last = 0
        # In chunks: a long history doesn't have to fit into the memory.
        while found := history_data(rows.filter(pk__gt=last)[:_HISTORY_CHUNK]):
            last = found[-1]["id"]
            for row in found:
                row["at"] = row["at"].isoformat()
                row["changes"] = json.dumps(row["changes"], ensure_ascii=False)
                writer.writerow(
                    defused(row[column] or "") if column in ("entry_name", "source_name", "user") else row[column]
                    for column in columns
                )


def generate_inventory_csv_export(inventory, user=None, history_names=False):
    """Build a ZIP of public serializer data as CSV tables plus referenced media.

    ``user`` is who exports it. Modules add columns to entries.csv that not every member may have
    (modules/export_columns.py), so without a user there are none. ``history_names`` says whether the history
    names the people behind the changes.
    """
    archive_file = tempfile.TemporaryFile()  # noqa: SIM115 - the caller streams and closes the file
    media_files = set()

    def archive_media(file_field):
        if not file_field:
            return ""
        path = PurePosixPath(file_field.name.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts:
            return ""
        archive_path = f"files/{path.as_posix()}"
        if archive_path not in media_files:
            try:
                source = file_field.storage.open(file_field.name, "rb")
            except FileNotFoundError:
                logger.warning("The file %s is missing, the export of inventory %s goes without it.", file_field.name, inventory.pk)
                return ""
            with source, archive.open(archive_path, "w") as target:
                copyfileobj(source, target)
            media_files.add(archive_path)
        return archive_path

    def write_table(archive, filename, serializer_class, objects, excluded=(), extras=None):
        serializer = serializer_class(objects, many=True)
        records = serializer.data
        headers = [field for field in serializer.child.fields if field not in excluded]
        extra_fields = list(extras or ())
        output = io.StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(headers + extra_fields)
        for index, record in enumerate(records):
            values = [record.get(field, "") for field in headers]
            values.extend(extras[field](objects[index], record) for field in extra_fields)
            writer.writerow([_cell(value) for value in values])
        archive.writestr(filename, output.getvalue().encode("utf-8-sig"))

    with zipfile.ZipFile(archive_file, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        inventory_data = InventorySerializer(inventory).data
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=list(inventory_data.keys()))
        writer.writeheader()
        writer.writerow({field: _cell(value) for field, value in inventory_data.items()})
        archive.writestr("inventory.csv", output.getvalue().encode("utf-8-sig"))

        entries = list(InventoryEntry.objects.filter(inventory=inventory).select_related("parent", "category")
                       .prefetch_related("field_values__field").order_by("created_at"))
        module_columns = {
            column: lambda entry, _record, values=values: values.get(entry.pk, "")
            for column, values in export_columns(user, inventory).items()
        }
        write_table(archive, "entries.csv", InventoryEntrySerializer, entries, excluded=("gone_pieces", "template"),
                    extras={"image_archive_file": lambda entry, _record: archive_media(entry.image), **module_columns})
        write_table(archive, "categories.csv", ArticleCategorySerializer,
                    list(ArticleCategory.objects.filter(inventory=inventory).order_by("created_at")))
        write_table(archive, "category_fields.csv", CategoryFieldSerializer,
                    list(CategoryField.objects.filter(inventory=inventory).select_related("category").order_by("created_at")))

        templates = list(EntryTemplate.objects.filter(inventory=inventory).select_related("inventory")
                         .prefetch_related("tags", "values__field").order_by("created_at", "uuid"))
        write_table(archive, "entry_templates.csv", EntryTemplateSerializer, templates,
                    excluded=("image_small", "tags", "field_values_input"),
                    extras={"image_archive_file": lambda template, _record: archive_media(template.image)})

        photos = list(EntryPhoto.objects.filter(entry__inventory=inventory)
                      .order_by("entry__created_at", "entry_id", *EntryPhoto._meta.ordering))
        # Not the small version: it is made from the photo.
        write_table(archive, "photos.csv", EntryPhotoSerializer, photos, excluded=("image_small",),
                    extras={"image_archive_file": lambda photo, _record: archive_media(photo.image)})

        write_table(archive, "pieces.csv", PieceSerializer,
                    list(Piece.objects.filter(entry__inventory=inventory).order_by("created_at", "uuid")))

        attachments = list(ArticleAttachment.objects.filter(entry__inventory=inventory)
                           .select_related("entry").order_by("id"))
        write_table(
            archive,
            "attachments.csv",
            ArticleAttachmentSerializer,
            attachments,
            excluded=("id",),
            extras={
                "entry": lambda attachment, _record: str(attachment.entry_id),
                "archive_file": lambda attachment, _record: archive_media(attachment.file),
            },
        )

        _write_history(archive, inventory, history_names)

    archive_file.seek(0)
    return archive_file
