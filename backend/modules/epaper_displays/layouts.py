"""Turn an inventory entry into an OpenDisplay Language (ODL) payload.

The payload is plain data: ``odl-layout`` measures and positions it for the tag's
resolution and ``odl-renderer`` draws it (see ``rendering.py``). Nothing here knows
about pixels, so one payload fits every tag size.
"""

import hashlib
import json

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


def build_payload(entry, layout=LAYOUT_AUTO):
    """Return the ODL payload for ``entry`` in the given layout."""
    if resolve_layout(entry, layout) == LAYOUT_CONTENTS:
        return _contents_payload(entry)
    return _self_payload(entry)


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


def _contents_payload(entry):
    lines = [_child_line(child) for child in entry.children.all()]
    return [
        {
            "type": "column",
            "padding": "sm",
            "gap": "xs",
            "children": [
                _headline(entry),
                # ``grow`` makes the list fit the space left and report what it had to leave out.
                {
                    "type": "list",
                    "grow": 1,
                    "gap": "xs",
                    "max_cols": 2,
                    "overflow_counter": True,
                    "items": [
                        {"type": "text", "value": line, "truncate": True}
                        for line in lines
                    ],
                },
            ],
        }
    ]


def _self_payload(entry):
    children = [_headline(entry)]
    if entry.description:
        children.append(
            {"type": "text", "value": _clip(entry.description, 200), "clamp": 3}
        )
    if entry.quantity != 1:
        children.append({"type": "text", "value": f"{entry.quantity}x", "size": "lg"})
    return [{"type": "column", "padding": "sm", "gap": "xs", "children": children}]


def _child_line(child):
    quantity = f"{child.quantity}x " if child.quantity != 1 else ""
    return _clip(quantity + child.name)


def _clip(text, limit=MAX_LINE_LENGTH):
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"
