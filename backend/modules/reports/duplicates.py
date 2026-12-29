"""Articles that may have been recorded twice: with the same product barcode, or with very similar names.

Different numbers and words of one or two letters make different things: "M4" and "M5", "2 m" and "3 m", "L" and "XL".
So names are only compared if they have the same ones. Otherwise the order of the words, capitals, marks and
punctuation don't matter.
"""

import re
from collections import Counter, defaultdict

from inventory.models import Barcode, InventoryEntry
from inventory.search import sort_key

# How much of their trigrams two names have in common, from 0 to 1. Set with the names of a real inventory of 659
# articles, see tests_duplicates.py for examples from both sides.
SIMILAR = 0.8

_WORDS = re.compile(r"\d+(?:[.,]\d+)*|[^\W\d_]+")


def _parts(name):
    """The numbers and short words of a name, and its other words, both sorted."""
    marks, words = [], []
    for word in _WORDS.findall(sort_key(name)):
        if word[0].isdigit() or len(word) < 3:
            marks.append(word.replace(",", "."))
        else:
            words.append(word)
    return tuple(sorted(marks)), sorted(words)


def _trigrams(words):
    return {f" {word} "[start:start + 3] for word in words for start in range(len(word))}


def similar_names(names):
    """Groups of keys with very similar names. ``names`` has (key, group, name); only names of one group are compared."""
    blocks = defaultdict(list)
    for key, group, name in names:
        marks, words = _parts(name)
        if marks or words:
            blocks[group, marks].append((key, _trigrams(words)))
    found = []
    for block in blocks.values():
        found += _groups_of(block)
    return found


def _groups_of(block):
    if len(block) < 2:
        return []
    # Which names have a trigram. Only names that share some are compared at all.
    having = defaultdict(list)
    group_of = list(range(len(block)))

    def first(number):
        while group_of[number] != number:
            number = group_of[number]
        return number

    for number, (_, trigrams) in enumerate(block):
        shared = Counter()
        for trigram in trigrams:
            shared.update(having[trigram])
            having[trigram].append(number)
        if not trigrams:
            # Only numbers and short words, which are the same in the whole block.
            shared.update(other for other in range(number) if not block[other][1])
        for other, count in shared.items():
            total = len(trigrams) + len(block[other][1])
            if total == 0 or 2 * count / total >= SIMILAR:
                group_of[first(number)] = first(other)
    groups = defaultdict(list)
    for number, (key, _) in enumerate(block):
        groups[first(number)].append(key)
    return [keys for keys in groups.values() if len(keys) > 1]


def find_duplicates(inventory):
    """[(reason, code or None, ids)] with the reasons "barcode" and "name", by the names of the articles."""
    articles = InventoryEntry.objects.filter(inventory=inventory, type="article")
    by_code = defaultdict(list)
    for pk, code in Barcode.objects.filter(entry__in=articles).order_by("entry__name", "entry").values_list("entry", "value"):
        by_code[code].append(pk)
    found = [("barcode", code, ids) for code, ids in by_code.items() if len(ids) > 1]
    known = [set(ids) for _, _, ids in found]
    names = list(articles.order_by("name", "pk").values_list("pk", "category", "name"))
    order = {pk: number for number, (pk, _, _) in enumerate(names)}
    # Those with the same code are listed already.
    similar = [ids for ids in similar_names(names) if not any(set(ids) <= same for same in known)]
    return found + [("name", None, ids) for ids in sorted(similar, key=lambda ids: order[ids[0]])]
