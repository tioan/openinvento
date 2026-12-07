import ast
import re
from pathlib import Path

from django.conf import settings
from django.test import SimpleTestCase

BRAND = "OpenInvento"
# The brand name in any spelling, including "Open Invento" and "Open-Invento".
BRAND_PATTERN = re.compile(r"open[ -]?invento", re.IGNORECASE)
# Characters that make the word part of an identifier, a path, a URL or an environment variable.
IDENTIFIER_NEIGHBOURS = re.compile(r"[A-Za-z0-9_./:@\\-]")
SKIPPED_DIRECTORIES = {"migrations", "tests", "node_modules", ".venv", "data", "build"}


def wrong_brand_spellings(text):
    """Return the spellings of the brand name in a text that are not exactly OpenInvento."""
    found = []
    for match in BRAND_PATTERN.finditer(text):
        spelling = match.group(0)
        before = text[match.start() - 1] if match.start() > 0 else ""
        after = text[match.end()] if match.end() < len(text) else ""
        if spelling == BRAND:
            continue
        split = " " in spelling or "-" in spelling
        # A bare spelling inside an identifier, path or URL is not prose. A split spelling is only
        # ignored when it is part of a longer word.
        inside_identifier = not split and (IDENTIFIER_NEIGHBOURS.match(before) or IDENTIFIER_NEIGHBOURS.match(after))
        inside_word = split and (before.isalnum() or after.isalnum())
        if inside_identifier or inside_word:
            continue
        found.append(spelling)
    return found


def prose_strings(source):
    """Yield (line, text) for the strings of a Python source that are prose: docstrings and strings with a space."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and " " in node.value.strip():
            yield node.lineno, node.value


class WrongBrandSpellingTests(SimpleTestCase):
    def test_exact_spelling_is_correct(self):
        self.assertEqual(wrong_brand_spellings("Welcome to OpenInvento today"), [])

    def test_every_other_spelling_is_found(self):
        for wrong in ("openinvento", "OPENINVENTO", "Openinvento", "openInvento", "OPENinvento", "Open Invento", "Open-Invento"):
            with self.subTest(wrong=wrong):
                self.assertEqual(wrong_brand_spellings(f"Welcome to {wrong} today"), [wrong])

    def test_identifiers_paths_urls_and_variables_are_not_prose(self):
        for text in (
            "https://github.com/openinvento/openinvento",
            "ghcr.io/openinvento/openinvento:latest",
            "OPENINVENTO_MODULES is set",
            "backend/openinvento/settings.py",
            "the package openinvento-frontend",
            "openinvento.views module",
        ):
            with self.subTest(text=text):
                self.assertEqual(wrong_brand_spellings(text), [])

    def test_only_strings_with_a_space_count_as_prose(self):
        source = 'a = "openinvento"\nb = "openinvento_modules"\nc = "Update for openinvento available"\n'
        self.assertEqual(list(prose_strings(source)), [(3, "Update for openinvento available")])


class BackendUsesTheBrandNameCorrectlyTests(SimpleTestCase):
    def test_prose_in_the_backend_spells_the_brand_name_correctly(self):
        problems = []
        for path in sorted(Path(settings.BASE_DIR).rglob("*.py")):
            if SKIPPED_DIRECTORIES.intersection(path.relative_to(settings.BASE_DIR).parts):
                continue
            for line, text in prose_strings(path.read_text(encoding="utf-8")):
                for spelling in wrong_brand_spellings(text):
                    problems.append(f"{path.relative_to(settings.BASE_DIR)}:{line}: write OpenInvento, not {spelling!r}")
        self.assertEqual(problems, [])
