"""The rule of a collection: every article and box with one of its tags belongs to it.

An entry that belongs to a collection by its rule has a CollectionEntry like one added by hand, with manual=False.
Whether such a row counts is decided when it is read, see CollectionEntryQuerySet.current(): an entry whose tag is
taken away leaves at once. The functions here create the missing rows and clear away the ones that don't count any more.
"""

from django.db.models import Exists, F, OuterRef

from inventory.models import InventoryEntry

from .models import (
    COLLECTABLE_TYPES,
    Collection,
    CollectionEntry,
    EditMode,
    has_rule_tag,
)


def drop_unmatched(rows):
    """Delete those of the given rows that are there by a rule that no longer matches."""
    rows.filter(manual=False).exclude(has_rule_tag()).delete()


def add_matching(collections, entry_ids=None, *, released=False):
    """Create the missing rows for entries that match the rule of one of the collections.

    With released, visitors of a public collection see them at once. Otherwise that depends on who can edit: where only
    the owner can, a member who sets a tag must not publish anything, so the row stays hidden until the owner shows it.
    """
    Rule = Collection.rule_tags.through
    rules = Rule.objects.filter(collection__in=collections, tag__entries__type__in=COLLECTABLE_TYPES,
                                tag__entries__inventory=F("collection__inventory"))
    if entry_ids is not None:
        rules = rules.filter(tag__entries__in=entry_ids)
    present = CollectionEntry.objects.filter(collection=OuterRef("collection"), entry=OuterRef("tag__entries"))
    missing = rules.exclude(Exists(present)).values_list("collection", "tag__entries", "collection__edit_mode").distinct()
    CollectionEntry.objects.bulk_create(
        [
            CollectionEntry(collection_id=collection, entry_id=entry, manual=False,
                            hidden=not released and edit_mode == EditMode.OWNER)
            for collection, entry, edit_mode in missing
        ],
        ignore_conflicts=True, batch_size=500,
    )


def apply_rule(collection):
    """After somebody changed the rule: that person sees which entries match, so they aren't hidden."""
    drop_unmatched(collection.items.all())
    add_matching([collection], released=True)


def on_tags_changed(sender, instance, action, reverse, pk_set, **kwargs):
    """An entry gets or lost tags, set on the entry or, with reverse, on the tag."""
    if reverse and action == "post_clear":
        # Which entries had the tag isn't known any more.
        rows = CollectionEntry.objects.filter(collection__rule_tags=instance)
        drop_unmatched(CollectionEntry.objects.filter(pk__in=rows.values("pk")))
    elif action in ("pre_add", "post_add", "post_remove", "post_clear"):
        entry_ids = list(pk_set) if reverse else [instance.pk]
        if action == "post_add":
            inventories = InventoryEntry.everything.filter(pk__in=entry_ids).values("inventory")
            add_matching(Collection.objects.filter(inventory__in=inventories), entry_ids)
        else:
            # Also before a tag is added: a row left over from a tag that went away without a signal would count again,
            # with its old hidden state.
            drop_unmatched(CollectionEntry.objects.filter(entry__in=entry_ids))


def on_tag_deleted(sender, instance, **kwargs):
    drop_unmatched(CollectionEntry.objects.filter(collection__inventory=instance.inventory_id))
