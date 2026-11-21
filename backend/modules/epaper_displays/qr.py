"""The QR code on an e-paper label: what it holds and how big it can be drawn.

The value is the same as on printed codes (``inventory.code_utils.qr_code_value``), so
``SCAN_BASE_URL`` and the "QR codes include a URL" instance setting apply to labels too.
``odl-layout`` and ``odl-renderer`` both build QR codes with error correction H, which
is mirrored here to know how many modules a value needs.
"""

import qrcode
from qrcode.constants import ERROR_CORRECT_H

from account_auth.models import InstanceSettings
from inventory.code_utils import qr_code_value

QR_BORDER = 1  # quiet zone in modules; the label's white surroundings add to it
MIN_BOXSIZE = 2  # pixels per module; smaller is unreliable to scan from an e-paper tag
MAX_WIDTH_SHARE = 0.45  # the text keeps the rest of the width
MARGIN = 8  # pixels of padding and spacing that the QR code must leave on each axis


def entry_qr_value(entry):
    """What the label's QR code holds: the scan URL or, without one, the entry's identifier."""
    return qr_code_value(
        entry, use_urls=InstanceSettings.get_solo().qr_codes_include_url
    )


def module_count(data):
    """Modules per side of the QR code for ``data``, without the quiet zone."""
    code = qrcode.QRCode(version=1, error_correction=ERROR_CORRECT_H, border=0)
    code.add_data(data)
    code.make(fit=True)
    return code.modules_count


def choose_boxsize(data, width, height):
    """The largest whole number of pixels per module that fits, or None if even the smallest does not."""
    available = min(height - MARGIN, int(width * MAX_WIDTH_SHARE))
    modules = module_count(data) + 2 * QR_BORDER
    boxsize = available // modules
    return boxsize if boxsize >= MIN_BOXSIZE else None
