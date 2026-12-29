"""The language of Brother P-touch printers with 560 pins and 360 dpi: PT-P900, P900W, P950NW.

Written from Brother's "Raster Command Reference PT-P900/P900W/P950NW/P910BT", version 1.02. The page numbers
below are from there.
"""

from dataclasses import dataclass

from PIL import Image

from inventory.labels import MEDIA

from . import problems
from .problems import PrintProblem

PINS = 560
ROW_BYTES = PINS // 8
# Unused pins next to the first printed one, by the width of the tape in mm (page 20).
LEFT_PINS = {9: 219, 12: 197, 18: 155, 24: 112, 36: 45}
SUPPORTED_MEDIA = tuple(key for key, media in MEDIA.items() if media.system == "tze" and media.dpi == 360)
# Between 4 mm and 1 m (page 18).
MIN_ROWS, MAX_ROWS = 57, 14173
# 1 mm before and after each label, the least that is possible.
MARGIN_DOTS = 14
# Ends whatever a job before may have left unfinished, then starts from the beginning.
START = b"\x00" * 200 + b"\x1b@"

_INVERTED = bytes(255 - value for value in range(256))


def rows(image, width_mm):
    """The dots of a label, one command for each step along the tape. Its lower edge is at the lowest pin."""
    printed = MEDIA_BY_WIDTH[width_mm].print_dots
    if image.height != printed:
        raise ValueError(f"The label is {image.height} dots high, the tape has {printed}.")
    # One line for each step, and the pins from the highest to the lowest: the first bit is pin 559.
    head = Image.new("1", (PINS, max(image.width, MIN_ROWS)), 1)
    head.paste(image.convert("1").transpose(Image.Transpose.TRANSPOSE), (PINS - LEFT_PINS[width_mm] - printed, 0))
    # In Pillow a set bit is white, in the printer it is black.
    dots = head.tobytes().translate(_INVERTED)
    command = b"G" + ROW_BYTES.to_bytes(2, "little")
    return b"".join(command + dots[start:start + ROW_BYTES] for start in range(0, len(dots), ROW_BYTES))


def page(image, media, index, total, *, half_cut):
    """One label of a job (pages 33 to 38). The commands have to be repeated for each."""
    length = max(image.width, MIN_ROWS)
    if length > MAX_ROWS:
        raise ValueError("The label is too long for the printer.")
    width_mm = MEDIA[media].width_mm
    last = index == total - 1
    number = 2 if last else 0 if index == 0 else 1
    return b"".join((
        b"\x1bia\x01",  # raster mode
        # Width and kind of the tape have to be right, otherwise the printer stops. 00: every normal tape.
        b"\x1biz\x86\x00", bytes([width_mm, 0]), length.to_bytes(4, "little"), bytes([number, 0]),
        # With half cuts only the last label is cut through, which part-labels tried on a PT-P900W.
        b"\x1biM", b"\x40" if last or not half_cut else b"\x00",
        b"\x1biA\x01",
        b"\x1biK", b"\x0c" if half_cut else b"\x08",  # cut after the last one, half cuts between them
        b"\x1bid", MARGIN_DOTS.to_bytes(2, "little"),
        b"M\x00",  # not compressed
        rows(image, width_mm),
        b"\x1a" if last else b"\x0c",
    ))


MEDIA_BY_WIDTH = {MEDIA[key].width_mm: MEDIA[key] for key in SUPPORTED_MEDIA}

# Error information 1 and 2 (page 25), the most useful one first.
_ERRORS = (
    (9, 0x10, problems.COVER_OPEN),
    (8, 0x01, problems.NO_TAPE),
    (8, 0x02, problems.TAPE_END),
    (8, 0x04, problems.CUTTER),
    (8, 0x48, problems.POWER),
    (9, 0x20, problems.TOO_HOT),
    (9, 0x01, problems.WRONG_LABEL),
)
# Tape that is printed like normal tape: laminated, not laminated, fabric, flexible, satin (page 27).
_NORMAL_TAPE = {0x01, 0x03, 0x04, 0x14, 0x15}


@dataclass(frozen=True)
class Status:
    """The state of the printer (pages 24 to 28)."""

    error: str
    width_mm: int
    normal_tape: bool
    printing: bool


def read_status(data):
    """The Status in these bytes, or None if they are something else."""
    if data is None or len(data) < 32 or data[:2] != b"\x80\x20":
        return None
    error = next((code for offset, bits, code in _ERRORS if data[offset] & bits), "")
    if not error and (data[7] or data[8] or data[9]):
        error = problems.PRINTER_ERROR
    if not error and not data[10]:
        error = problems.NO_TAPE
    return Status(error=error, width_mm=data[10], normal_tape=data[11] in _NORMAL_TAPE, printing=data[19] == 0x01)


def find_problem(status, media):
    """Why this label can't be printed now, or None."""
    needed = MEDIA[media].width_mm
    if status.error:
        params = {"needed": needed} if status.error == problems.WRONG_LABEL else {}
        return PrintProblem(status.error, params)
    if status.width_mm != needed:
        return PrintProblem(problems.WRONG_LABEL, {"needed": needed, "loaded": status.width_mm})
    if not status.normal_tape:
        return PrintProblem(problems.WRONG_LABEL, {"needed": needed})
    return None
