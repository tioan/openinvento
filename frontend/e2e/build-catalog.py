"""Builds a catalog of external modules for the UI tests: build-catalog.py <checkout> <folder>.

Signed with keys that only exist during the run. Prints both public keys. The states of the catalog:
  index-1.json  the example module as it is, one that doesn't start and one whose frontend fails
  index-2.json  also an update of the example module, with the next minor version
  index-3.json  the update is withdrawn
  index-4.json  only the example module as it is and the modules that register more, if the checkout has that
  index-5.json  the same, signed with the second key
  index-6.json  the same, signed with the first key again
"""

import base64
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

checkout, out = Path(sys.argv[1]).resolve(), Path(sys.argv[2])
sys.path.insert(0, str(checkout / "backend"))
from modules.contract import API_VERSION  # noqa: E402
from modules.package import read_package  # noqa: E402
from modules.signing import ENTRY, INDEX, sign  # noqa: E402

out.mkdir(parents=True)
key, second_key = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()


# A list action and a page without a login, built like a real module.
MORE_PLACES = """
import { createElement } from "react"
import { useParams } from "react-router"
import { StarIcon } from "lucide-react"

import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog"
import { registerListAction, registerPublicPage } from "@/slots/slot-manager"

registerListAction({
  module: "MODULE", id: "show", labelKey: "modules.MODULE.show", icon: StarIcon, entryTypes: ["article"],
  component: ({ entries, onClose }) => createElement(Dialog, { open: true, onOpenChange: () => onClose(true) },
    createElement(DialogContent, null,
      createElement(DialogTitle, null, "Chosen"),
      createElement(DialogDescription, null, entries.map((entry) => entry.name).join(", ")))),
})
registerPublicPage({ module: "MODULE", path: "hello/:word", component: () => createElement("h1", null, `Hello ${useParams().word}`) })
"""


def pack(source):
    result = subprocess.run(
        [sys.executable, str(checkout / "module-sdk" / "pack.py"), str(source), "--out", str(out)],
        check=True, stdout=subprocess.PIPE, text=True,
    )
    file = Path(result.stdout.splitlines()[0])
    package = read_package(file)
    manifest = json.loads(package.files[f"{package.name}/module.json"])
    return sign(ENTRY, {
        "name": package.name, "version": package.manifest.version, "url": file.name, "files": package.hashes, "manifest": manifest,
    }, key)


def change(folder, **values):
    path = next(folder.glob("*/module.json"))
    path.write_text(json.dumps(json.loads(path.read_text()) | values))


def small_module(folder, name, label, files):
    """A module without anything of its own."""
    module = folder / name
    (module / "frontend" / "locales").mkdir(parents=True)
    files = {
        "__init__.py": "", "apps.py": f'from django.apps import AppConfig\n\n\nclass SmallConfig(AppConfig):\n    name = "modules.{name}"\n',
        "module.json": json.dumps({"name": label, "description": "Only for the UI tests.", "uses": ["page"], "version": "1.0.0", "api": API_VERSION, "license": "MIT"}),
        **files,
    }
    for path, content in files.items():
        (module / path).write_text(content)
    return folder


with tempfile.TemporaryDirectory() as temporary:
    work = Path(temporary)
    example = checkout / "module-sdk" / "example"
    first = pack(example)
    major, minor, _ = json.loads((example / "example_notes" / "module.json").read_text())["version"].split(".")
    update = f"{major}.{int(minor) + 1}.0"

    # Next to the original, because its style sheet imports ../../theme.css.
    (work / "sdk").mkdir()
    shutil.copy(checkout / "module-sdk" / "theme.css", work / "sdk")
    newer = work / "sdk" / "example"
    shutil.copytree(example, newer)
    change(newer, version=update, uses=["entry-card", "page", "outbound"])
    models = newer / "example_notes" / "models.py"
    models.write_text(re.sub(r"( +)created_at = ", r"\1pinned = models.BooleanField(default=False)\n\1created_at = ", models.read_text()))
    (newer / "example_notes" / "migrations" / "0002_note_pinned.py").write_text(
        "from django.db import migrations, models\n\n\nclass Migration(migrations.Migration):\n"
        "    dependencies = [('example_notes', '0001_initial')]\n"
        "    operations = [migrations.AddField('note', 'pinned', models.BooleanField(default=False))]\n"
    )
    second = pack(newer)

    no_start = pack(small_module(work / "a", "no_start", "Does not start", {"models.py": "raise RuntimeError('This module does not start')\n"}))
    no_page = pack(small_module(work / "b", "no_page", "Broken frontend", {"frontend/index.js": "throw new Error('This frontend is broken')\n"}))

    later = [first]
    if "registerPublicPage" in (checkout / "frontend" / "src" / "slots" / "module-api.ts").read_text():
        for name, label, uses in (("more_places", "More places", ["list-actions", "public-page"]), ("hidden_page", "Hidden page", ["page"])):
            folder = small_module(work / name, name, label, {
                "module.json": json.dumps({
                    "name": label, "description": "Only for the UI tests.", "uses": uses, "version": "1.0.0", "api": API_VERSION, "license": "MIT",
                    "requires": ["list-actions", "register-public-page"],
                }),
                "frontend/locales/en.json": json.dumps({"name": label, "show": "Show the chosen"}),
            })
            (folder / "frontend").mkdir()
            (folder / "frontend" / "index.ts").write_text(MORE_PLACES.replace("MODULE", name))
            later.append(pack(folder))

states = [
    {"modules": [first, no_start, no_page], "withdrawn": []},
    {"modules": [first, second, no_start, no_page], "withdrawn": []},
    {"modules": [first, no_start, no_page], "withdrawn": [{"name": "example_notes", "version": update, "reason": "It loses notes."}]},
]
for number, state in enumerate(states, 1):
    (out / f"index-{number}.json").write_text(json.dumps(sign(INDEX, {"counter": number, **state}, key)))
for number, signer in ((4, key), (5, second_key), (6, key)):
    entries = [sign(ENTRY, json.loads(entry["payload"]), signer) for entry in later]
    index = {"counter": number, "created": "2026-12-24", "modules": entries, "withdrawn": []}
    (out / f"index-{number}.json").write_text(json.dumps(sign(INDEX, index, signer)))
print(",".join(base64.b64encode(one.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode() for one in (key, second_key)))
