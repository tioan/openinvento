"""What goes on the labels for label printers, from the entries and options of a request.

labels.py draws a label from its content. This module decides on the content, for the download on the codes
page and for modules that print: it reads and checks the options, creates the label codes and only does so
once the labels can be drawn.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace

from openinvento.api_errors import ApiError, api_error, invalid_parameter

from .code_utils import (
    CONTENT_LABEL_CODE,
    CONTENTS,
    label_code_scan_url,
    printed_code,
    qr_code_value,
    scan_base_url,
)
from .contents_list import CONTAINER_TYPES
from .contents_list import contents as entries_in
from .label_codes import (
    DEFAULT_GROUPING,
    format_label_code,
    generate_label_code,
    get_or_create_label,
)
from .labels import (
    DEFAULT_MEDIA,
    MAX_LABELS,
    MEDIA,
    LabelContent,
    LabelError,
    check_label,
    check_printable,
    fit_names,
    normalized_name,
    printable,
)
from .models import InventoryEntry, Label, LabelCodeGrouping
from .sheets import SheetOptions, check_sheet


@dataclass(frozen=True)
class LabelOptions:
    media: str
    layout: str
    # Whether the name is printed after the code.
    name: bool = False
    content: str = CONTENT_LABEL_CODE
    # None: the default of the inventory.
    grouping: str | None = None
    # Whether the names of what is in a box, shelf or area are printed after that, as many as fit.
    contents: bool = False


def read_label_options(data: Mapping, *, media: str | None = None) -> LabelOptions:
    """The options of a request, checked. With media, the label size is fixed and the one in data doesn't count."""
    if media is None:
        media = data.get("media", DEFAULT_MEDIA)
    if not isinstance(media, str) or media not in MEDIA:
        raise invalid_parameter("media", allowed=list(MEDIA))
    layouts = MEDIA[media].layouts
    layout = data.get("layout", layouts[0])
    name = data.get("name", False)
    content = data.get("content", CONTENT_LABEL_CODE)
    grouping = data.get("grouping") or None
    contents = data.get("contents", False)
    if not isinstance(layout, str) or layout not in layouts:
        raise invalid_parameter("layout", allowed=list(layouts))
    if not isinstance(name, bool):
        raise invalid_parameter("name")
    if content not in CONTENTS:
        raise invalid_parameter("content", allowed=list(CONTENTS))
    if grouping is not None and grouping not in LabelCodeGrouping.values:
        raise invalid_parameter("grouping", allowed=list(LabelCodeGrouping.values))
    if not isinstance(contents, bool):
        raise invalid_parameter("contents")
    # The names of what is inside make tape longer. A label with a fixed size has no room for them.
    if contents and MEDIA[media].size is not None:
        raise invalid_parameter("contents")
    return LabelOptions(media, layout, name, content, grouping, contents)


def read_label_uuids(data: Mapping) -> list:
    """The selected entries of a request: a list that isn't empty and not too long."""
    uuids = data.get("uuids")
    if not isinstance(uuids, list) or not uuids:
        raise invalid_parameter("uuids")
    if len(uuids) > MAX_LABELS:
        raise invalid_parameter("uuids", max_items=MAX_LABELS)
    return uuids


def label_error(error: LabelError):
    """The 400 for a label that can't be rendered, with the characters when the font can't draw the name."""
    if error.code == ApiError.LABEL_NAME_UNPRINTABLE.code:
        return api_error(ApiError.LABEL_NAME_UNPRINTABLE, str(error), params={"characters": error.characters})
    return api_error(ApiError.LABEL_NOT_PRINTABLE, str(error))


def code_content(code: str, grouping: str | None, use_urls: bool, name: str = "") -> LabelContent:
    """The label of a label code, whether it belongs to an entry or not."""
    value = label_code_scan_url(code) if use_urls and scan_base_url() else code
    return LabelContent(value, format_label_code(code, grouping or DEFAULT_GROUPING), name, label_code=True)


def make_labels(
    items: Iterable[InventoryEntry | str], options: LabelOptions, use_urls: bool, *, preview: bool = False
) -> list[LabelContent]:
    """What the labels show, one for each item: an entry, or a label code that doesn't belong to an entry yet.

    The caller checks the access to the entries. Raises LabelError if a label can't be drawn, before it creates
    any label codes. With preview it creates none: an entry without a code gets a sample code of the same length.
    With contents, every item has to be a box, shelf or area.
    """
    items = list(items)
    if options.contents and any(isinstance(item, str) or item.type not in CONTAINER_TYPES for item in items):
        raise invalid_parameter("contents")
    if options.content == CONTENT_LABEL_CODE and items and not preview:
        # Label codes are stored for good, so they are only created once the labels can be rendered: every
        # code has the same length, so a sample code shows whether the QR code fits, and the names are
        # checked for characters the font can't print.
        check_label(_sample(items[0], options, use_urls), options.layout, options.media)
        entries = [item for item in items if not isinstance(item, str)]
        for entry in entries if options.name else ():
            check_printable(normalized_name(_name(entry, options)), f"name of {entry.identifier}", code="label_name_unprintable")
        for entry in entries:
            get_or_create_label(entry)
    return [_content(item, options, use_urls) for item in items]


def make_sheet_labels(
    entries: Iterable[InventoryEntry], sheet: SheetOptions, use_urls: bool, *, content: str, grouping: str | None, name: bool
) -> list[LabelContent]:
    """What the labels of entries show on a sheet. Raises LabelError before it creates codes for labels that don't fit.

    A name the font can't draw doesn't stop the sheet: sheets.py leaves it out, like the PDF without a sheet.
    """
    entries = list(entries)
    if content == CONTENT_LABEL_CODE:
        # All codes have the same length, so one sample for each grouping shows whether they fit.
        groupings = {grouping or entry.inventory.label_code_grouping for entry in entries}
        samples = [code_content(generate_label_code(), sample, use_urls) for sample in sorted(groupings)]
        check_sheet(samples, sheet)
        for entry in entries:
            get_or_create_label(entry)
    return [
        LabelContent(
            qr_code_value(entry, use_urls, content),
            printed_code(entry, content, grouping),
            entry.name if name else "",
            label_code=content == CONTENT_LABEL_CODE,
        )
        for entry in entries
    ]


def _name(entry, options):
    if not options.name:
        return ""
    # A list has "?" for what the font can't draw, like the PDF. One name of many mustn't keep it from being printed.
    return printable(entry.name) if options.contents else entry.name


def _content(item, options, use_urls):
    if isinstance(item, str):
        return code_content(item, options.grouping, use_urls)
    label = _label(item, options, use_urls)
    if not options.contents:
        return label
    names = [entry.name for _, entry in entries_in(item, first_level_only=True)]
    lines, more = fit_names(names, 0, options.media)
    return replace(label, lines=lines, more=more)


def _label(item, options, use_urls):
    name = _name(item, options)
    if options.content == CONTENT_LABEL_CODE and not Label.objects.filter(entry=item).exists():
        # Only in a preview: a sample code that is never stored.
        return _sample(item, options, use_urls, name)
    return LabelContent(
        qr_code_value(item, use_urls, options.content),
        printed_code(item, options.content, options.grouping),
        name,
        label_code=options.content == CONTENT_LABEL_CODE,
    )


def _sample(item, options, use_urls, name=""):
    """A label with a code that is never stored, as long as a real one, so it has the real size."""
    grouping = options.grouping if isinstance(item, str) else options.grouping or item.inventory.label_code_grouping
    return code_content(generate_label_code(), grouping, use_urls, name)
