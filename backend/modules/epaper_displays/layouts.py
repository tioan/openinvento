"""Turn an inventory entry into an OpenDisplay Language (ODL) payload.

The payload is plain data: ``odl-layout`` measures and positions it for the tag's
resolution and ``odl-renderer`` draws it (see ``rendering.py``). Nothing here knows
about pixels, except the QR code, whose module size has to be a whole number of pixels.
"""

import hashlib
import json

from .qr import QR_BORDER, choose_boxsize, entry_qr_value

LAYOUT_AUTO = "auto"
LAYOUT_CONTENTS = "contents"
LAYOUT_SELF = "self"
LAYOUT_CHOICES = (LAYOUT_AUTO, LAYOUT_CONTENTS, LAYOUT_SELF)

# Child lines are plain text; keep them short so that a list never needs wrapping.
MAX_LINE_LENGTH = 60
ACCENT = "red"


def resolve_layout(entry, layout=LAYOUT_AUTO):
    """``auto`` shows the contents of an entry that has children and the entry itself otherwise."""
    if layout not in LAYOUT_CHOICES:
        raise ValueError(f"Unknown layout {layout!r}.")
    if layout != LAYOUT_AUTO:
        return layout
    return LAYOUT_CONTENTS if entry.children.exists() else LAYOUT_SELF


def build_payload(entry, layout=LAYOUT_AUTO, *, size=None, show_qr=True):
    """Return the ODL payload for ``entry`` in the given layout.

    With ``size`` (width, height of the tag as it is read) and ``show_qr`` the entry's QR code
    is placed to the right of the text, as large as fits. It is left out if it would not
    be big enough to scan.
    """
    qr = _qr_element(entry, size) if show_qr and size else None
    # The QR code takes width from the text, so the list gets one column then.
    if resolve_layout(entry, layout) == LAYOUT_CONTENTS:
        children = _contents_children(entry, columns=1 if qr else 2)
    else:
        children = _self_children(entry)
    if qr is None:
        return [_column(children)]
    return [
        {
            "type": "row",
            "padding": "sm",
            "gap": "sm",
            "children": [_column(children, padding=None, grow=1), qr],
        }
    ]


def payload_hash(payload, width, height, rotate=0):
    """A stable digest of what would be drawn, used to skip uploads of an unchanged label."""
    document = json.dumps(
        [payload, width, height, rotate],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(document.encode("utf-8")).hexdigest()


def _headline(entry):
    return {
        "type": "text",
        "value": _clip(entry.name),
        "size": "lg",
        "bold": True,
        "color": ACCENT,
        "truncate": True,
    }


def _column(children, padding="sm", grow=None):
    column = {"type": "column", "gap": "xs", "children": children}
    if padding:
        column["padding"] = padding
    if grow:
        column["grow"] = grow
    return column


def _qr_element(entry, size):
    data = entry_qr_value(entry)
    boxsize = choose_boxsize(data, *size)
    if boxsize is None:
        return None
    return {"type": "qrcode", "data": data, "boxsize": boxsize, "border": QR_BORDER}


def _contents_children(entry, columns):
    lines = [_child_line(child) for child in entry.children.all()]
    return [
        _headline(entry),
        # ``grow`` makes the list fit the space left and report what it had to leave out.
        {
            "type": "list",
            "grow": 1,
            "gap": "xs",
            "max_cols": columns,
            "overflow_counter": True,
            "items": [
                {"type": "text", "value": line, "truncate": True} for line in lines
            ],
        },
    ]


def _self_children(entry):
    children = [_headline(entry)]
    if entry.description:
        children.append(
            {"type": "text", "value": _clip(entry.description, 200), "clamp": 3}
        )
    if entry.quantity != 1:
        children.append({"type": "text", "value": f"{entry.quantity}x", "size": "lg"})
    return children


def _child_line(child):
    quantity = f"{child.quantity}x " if child.quantity != 1 else ""
    return _clip(quantity + child.name)


def _clip(text, limit=MAX_LINE_LENGTH):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
