"""The prebuilt frontends of external modules: which ones the page loads, and their files.

Both work without signing in, like the frontends of the modules in the image, because public pages need them too.
Only the files of enabled modules are served, and only what was checked at the start (see external.py).
"""

import hashlib
import re

from django.contrib.auth.decorators import login_not_required
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.http import require_safe

from account_auth.models import InstanceSettings

from .external import get_external_module
from .package import package_digest
from .registry import get_available_modules

SCRIPT, STYLE = "frontend/index.js", "frontend/style.css"
_LOCALE = re.compile(r"frontend/locales/([a-z]{2,3})\.json")
CONTENT_TYPES = {
    ".js": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".webp": "image/webp",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}


def _enabled_module(name):
    module = get_external_module(name)
    if module is None or name not in {available.name for available in get_available_modules() if available.external}:
        return None
    return module if name in InstanceSettings.get_solo().enabled_modules else None


@login_not_required
@require_safe
def external_frontends_view(request):
    """The enabled external modules with a frontend: where its files are, which start with frontend/."""
    frontends = []
    for available in get_available_modules():
        module = _enabled_module(available.name) if available.external else None
        if module is None or SCRIPT not in module.hashes:
            continue
        locales = sorted(match[1] for match in map(_LOCALE.fullmatch, module.hashes) if match)
        frontends.append({
            "module": module.name,
            # The address changes with every file, so browsers can keep the files for good.
            "base": f"/api/modules/external/{module.name}/{package_digest(module.hashes)}/",
            "style": STYLE in module.hashes,
            "locales": locales,
            "public": "public-page" in available.manifest.uses,
        })
    response = JsonResponse({"modules": frontends})
    response["Cache-Control"] = "no-store"
    return response


@login_not_required
@require_safe
def external_file_view(request, name, digest, path):
    module = _enabled_module(name)
    file = f"frontend/{path}"
    content_type = CONTENT_TYPES.get(f".{path.rpartition('.')[2]}")
    if module is None or content_type is None or file not in module.hashes or digest != package_digest(module.hashes):
        raise Http404
    try:
        content = (module.directory / file).read_bytes()
    except OSError:
        raise Http404 from None
    if hashlib.sha256(content).hexdigest() != module.hashes[file]:
        raise Http404
    response = HttpResponse(content, content_type=content_type)
    response["Cache-Control"] = "public, max-age=31536000, immutable"
    response["X-Content-Type-Options"] = "nosniff"
    # Only matters if somebody opens a file directly, for example an SVG image.
    response["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; sandbox"
    return response
