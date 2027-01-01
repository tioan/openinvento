"""Shared inventory tool definitions and execution for chat and MCP adapters."""

import json
import uuid
from types import SimpleNamespace

from django.db import transaction
from django.db.models import Q

from account_auth.roles import may, require
from inventory.deleting import delete_entries
from inventory.entry_events import entry_changes_by
from inventory.models import ArticleCategory, InventoryEntry, Tag
from inventory.pieces import locked_entries
from inventory.quick_changes import adjust_stock_as
from inventory.search import search_entries
from inventory.serializers import InventoryEntrySerializer

# What the user needs for each tool, see account_auth/roles.py. One that is missing here needs admin and isn't offered.
TOOL_ACTIONS = {
    "search_entries": "read",
    "list_contents": "read",
    "list_categories": "read",
    "list_tags": "read",
    "get_entry": "read",
    "create_entry": "edit",
    "create_entries": "edit",
    "update_entry": "edit",
    # For taking pieces. What adding needs is checked in adjust_stock_as().
    "change_stock": "take_stock",
    "delete_entry": "delete",
}
# What a role without the tools can't do, in words for the model.
CHANGES = {
    "create_entry": "creating entries",
    "update_entry": "changing or moving entries",
    "change_stock": "taking pieces out of the stock or adding some",
    "delete_entry": "deleting entries",
}


def offered_tools(inventory, user):
    """The names of the tools that the role of the user allows at the moment."""
    allowed = {action for action in set(TOOL_ACTIONS.values()) if may(user, inventory, action)}
    return {name for name, action in TOOL_ACTIONS.items() if action in allowed}


def missing_tools_note(inventory, user):
    """What the system prompt has to say about tools the role doesn't offer, or an empty text.

    Otherwise a model that is asked to create something looks for a tool that isn't there, and may not answer at all.
    """
    offered = offered_tools(inventory, user)
    refused = [what for name, what in CHANGES.items() if name not in offered]
    if not refused:
        return ""
    return (
        f" The role of this user in the inventory does not allow: {'; '.join(refused)}. There are no tools for that, so do not "
        "look for one. If the user asks for it, answer right away that their role in this inventory does not allow it."
    )


def tool_specs_for(inventory, user):
    offered = offered_tools(inventory, user)
    return [spec for spec in inventory_tool_specs() if spec["function"]["name"] in offered]


def inventory_tool_specs():
    """JSON-schema representation required by OpenAI-compatible and Gemini APIs."""
    return [
        {"type": "function", "function": {"name": "search_entries", "description": "Find entries or locations by words in their name, description, codes or text fields. All words have to match, in any order, so use few. The words are not looked up in tags and categories: filter by those with tags and category, with names from list_tags and list_categories, and leave query empty if there is nothing else to look for. Use this first to find a location, then call list_contents to see everything stored inside it.", "parameters": {"type": "object", "properties": {"query": {"type": "string"}, "entry_type": {"type": "string", "enum": ["", "area", "shelf", "box", "article"]}, "category": {"type": "string", "description": "Only articles of this category."}, "tags": {"type": "array", "items": {"type": "string"}, "description": "Only entries that have all of these tags."}, "limit": {"type": "integer"}}}}},
        {"type": "function", "function": {"name": "list_contents", "description": "List all nested entries inside an area, shelf, or box. Use the location UUID or printed identifier returned by search_entries. Returns up to the requested limit and reports whether results were truncated.", "parameters": {"type": "object", "properties": {"identifier": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["identifier"]}}},
        {"type": "function", "function": {"name": "list_categories", "description": "List categories in this inventory.", "parameters": {"type": "object", "properties": {}}}},
        {"type": "function", "function": {"name": "list_tags", "description": "List tags in this inventory.", "parameters": {"type": "object", "properties": {}}}},
        {"type": "function", "function": {"name": "get_entry", "description": "Get an entry by UUID or printed identifier.", "parameters": {"type": "object", "properties": {"identifier": {"type": "string"}}, "required": ["identifier"]}}},
        {"type": "function", "function": {"name": "create_entry", "description": "Create one area, shelf, box, or article. To put it into an existing location, find that location with search_entries first and pass it as parent. An area can be at the top level or inside another area.", "parameters": {"type": "object", "properties": {"name": {"type": "string"}, "entry_type": {"type": "string", "enum": ["area", "shelf", "box", "article"]}, "parent": {"type": "string", "description": "UUID or printed identifier of an existing location, as returned by search_entries."}, "description": {"type": "string"}, "quantity": {"type": "integer"}}, "required": ["name", "entry_type"]}}},
        _create_entries_tool_spec(),
        {"type": "function", "function": {"name": "update_entry", "description": "Update an existing entry.", "parameters": {"type": "object", "properties": {"identifier": {"type": "string"}, "name": {"type": "string"}, "parent": {"type": "string", "description": "UUID or printed identifier of an existing location, as returned by search_entries."}, "description": {"type": "string"}, "quantity": {"type": "integer"}, "stock_tracking": {"type": "boolean"}}, "required": ["identifier"]}}},
        {"type": "function", "function": {"name": "change_stock", "description": "Take pieces of an article out of the stock or add some. change is relative: -2 takes two, 3 adds three. Use this instead of update_entry when the user takes, uses, adds or refills something; use update_entry with quantity only for a counted total. Refused if there are not that many.", "parameters": {"type": "object", "properties": {"identifier": {"type": "string"}, "change": {"type": "integer"}}, "required": ["identifier", "change"]}}},
        {"type": "function", "function": {"name": "delete_entry", "description": "Delete an entry and all descendants. Confirm with the user before calling. Refused if something of it is lent out, reserved, returned with an open problem or held for buyers: then tell the user what the error names, and only call it again with include_busy after the user agreed to lose that too.", "parameters": {"type": "object", "properties": {"identifier": {"type": "string"}, "include_busy": {"type": "boolean"}}, "required": ["identifier"]}}},
    ]


def _create_entries_tool_spec():
    entry_properties = {
        "ref": {"type": "string"},
        "name": {"type": "string"},
        "entry_type": {"type": "string", "enum": ["area", "shelf", "box", "article"]},
        "parent": {"type": "string", "description": "UUID or printed identifier of an existing location, as returned by search_entries."},
        "parent_ref": {"type": "string"},
        "description": {"type": "string"},
        "quantity": {"type": "integer"},
        "stock_tracking": {"type": "boolean"},
        "category": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "icon": {"type": "string"},
    }
    return {
        "type": "function",
        "function": {
            "name": "create_entries",
            "description": (
                "Create multiple related entries in one operation. Process entries in order; "
                "each needs a unique ref. Use parent for an existing entry UUID/identifier and "
                "parent_ref for the ref of an earlier entry. Use this to create a box and its contents together. "
                "An area can be at the top level or inside another area."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "entries": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": entry_properties,
                            "required": ["ref", "name", "entry_type"],
                        },
                    },
                },
                "required": ["entries"],
            },
        },
    }


def execute_inventory_tool(inventory, user, name, arguments):
    # Asked every time: a model can call what it wasn't offered, and the role can change during a chat.
    require(user, inventory, TOOL_ACTIONS.get(name, "admin"))
    result = _execute_inventory_tool(inventory, user, name, arguments)
    # DRF UUID fields and Django values can remain Python objects in serializer data.
    # Both LLM function responses and MCP tool results require plain JSON values.
    return json.loads(json.dumps(result, default=str))


def _create_entries(inventory, user, batch):
    if not isinstance(batch, list) or not batch or len(batch) > 50:
        raise ValueError("Provide between 1 and 50 entries.")

    allowed_fields = {
        "ref", "name", "entry_type", "parent", "parent_ref", "description",
        "quantity", "stock_tracking", "category", "tags", "icon",
    }
    entries = InventoryEntry.objects.filter(inventory=inventory)
    created_by_ref = {}
    results = []
    context = {"request": SimpleNamespace(user=user, headers={})}

    with transaction.atomic():
        for entry in batch:
            if not isinstance(entry, dict):
                raise ValueError("Each entry must be an object.")
            unexpected_fields = set(entry) - allowed_fields
            if unexpected_fields:
                raise ValueError(f"Unsupported entry fields: {', '.join(sorted(unexpected_fields))}.")
            if "parent" in entry and "parent_ref" in entry:
                raise ValueError("Specify either parent or parent_ref, not both.")

            reference = entry.get("ref")
            if not isinstance(reference, str) or not reference.strip():
                raise ValueError("Each entry needs a unique, non-empty ref.")
            reference = reference.strip()
            if reference in created_by_ref:
                raise ValueError("Each entry needs a unique, non-empty ref.")

            data = {
                key: value
                for key, value in entry.items()
                if key not in {"ref", "entry_type", "parent_ref"}
            }
            if "parent_ref" in entry:
                parent_ref = entry["parent_ref"]
                if not isinstance(parent_ref, str) or parent_ref.strip() not in created_by_ref:
                    raise ValueError("parent_ref must refer to an earlier entry.")
                data["parent"] = created_by_ref[parent_ref.strip()]
            elif data.get("parent") is not None:
                parent = data["parent"]
                if not isinstance(parent, str):
                    raise ValueError("Entry parent must be an existing UUID or identifier.")
                data["parent"] = _find_entry(entries, parent).uuid if parent else None

            data["inventory"] = str(inventory.uuid)
            data["type"] = entry.get("entry_type", "")
            serializer = InventoryEntrySerializer(data=data, context=context)
            serializer.is_valid(raise_exception=True)
            created_entry = serializer.save()
            created_by_ref[reference] = str(created_entry.uuid)
            results.append(InventoryEntrySerializer(created_entry, context=context).data)
    return results


def _find_entry(entries, identifier):
    matches = Q(identifier=identifier)
    try:
        matches |= Q(uuid=uuid.UUID(identifier))
    except ValueError:
        pass  # Not a UUID, so it can only be a printed identifier.
    result = entries.filter(matches).first()
    if result is None:
        raise ValueError("Entry not found in this inventory.")
    return result


def _search_filters(inventory, args):
    """The filters of search_entries. An unknown name is an error, so that a model doesn't report that nothing has it."""
    category, tags = args.get("category") or "", args.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    if not isinstance(category, str) or not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        raise ValueError("category must be a name and tags a list of names.")
    wanted = {"category": [category] if category.strip() else [], "tag": [tag for tag in tags if tag.strip()]}
    for name, model, tool in (("category", ArticleCategory, "list_categories"), ("tag", Tag, "list_tags")):
        if not wanted[name]:
            continue
        known = {value.strip().lower() for value in model.objects.filter(inventory=inventory).values_list("name", flat=True)}
        for value in wanted[name]:
            if value.strip().lower() not in known:
                raise ValueError(f"There is no {name} with this name: {value[:100]}. Call {tool} for the names.")
    return wanted


def _execute_inventory_tool(inventory, user, name, arguments):
    args = arguments if isinstance(arguments, dict) else {}
    entries = InventoryEntry.objects.filter(inventory=inventory)

    def find_entry(identifier):
        return _find_entry(entries, identifier)

    context = {"request": SimpleNamespace(user=user, headers={})}
    if name == "search_entries":
        query = str(args.get("query") or "")[:255]
        if args.get("entry_type"):
            entries = entries.filter(type=args["entry_type"])
        limit = max(1, min(int(args.get("limit", 20)), 50))
        # The same search as on the search page.
        found, _ = search_entries(entries, query, _search_filters(inventory, args))
        by_id = entries.prefetch_related("field_values__field").in_bulk(found[:limit])
        results = [by_id[pk] for pk in found[:limit] if pk in by_id]
        return InventoryEntrySerializer(results, many=True, context=context).data
    if name == "list_contents":
        location = _find_entry(
            entries.prefetch_related("field_values__field"),
            str(args.get("identifier", "")),
        )
        if location.type not in ("area", "shelf", "box"):
            raise ValueError("Contents can only be listed for an area, shelf, or box.")
        limit = max(1, min(int(args.get("limit", 50)), 100))
        descendants = []
        frontier = [location.pk]
        truncated = False
        while frontier:
            remaining = limit - len(descendants)
            children = list(
                entries.filter(parent_id__in=frontier)
                .order_by("name")
                .prefetch_related("field_values__field")[:remaining + 1]
            )
            if len(children) > remaining:
                descendants.extend(children[:remaining])
                truncated = True
                break
            descendants.extend(children)
            frontier = [child.pk for child in children]
            if len(descendants) == limit and frontier:
                truncated = entries.filter(parent_id__in=frontier).exists()
                break
        return {
            "location": InventoryEntrySerializer(location, context=context).data,
            "entries": InventoryEntrySerializer(descendants, many=True, context=context).data,
            "truncated": truncated,
        }
    if name == "list_categories":
        return list(ArticleCategory.objects.filter(inventory=inventory).values("uuid", "name", "prefix"))
    if name == "list_tags":
        return list(Tag.objects.filter(inventory=inventory).values("uuid", "name", "color"))
    if name == "get_entry":
        return InventoryEntrySerializer(find_entry(str(args.get("identifier", ""))), context=context).data
    if name == "delete_entry":
        item = find_entry(str(args.get("identifier", "")))
        item_name = item.name
        with entry_changes_by(user):
            delete_entries([item.pk], include_busy=args.get("include_busy") is True)
        return {"deleted": True, "name": item_name}
    if name == "update_entry":
        item = find_entry(str(args.get("identifier", "")))
        data = {key: value for key, value in args.items() if key != "identifier" and value is not None}
        if "parent" in data:
            data["parent"] = find_entry(str(data["parent"])).uuid if data["parent"] else None
        serializer = InventoryEntrySerializer(item, data=data, partial=True, context=context)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get("inventory", inventory) != inventory:
            # As in the view: for the members here, it is as if the entry was deleted.
            require(user, inventory, "delete")
        return InventoryEntrySerializer(serializer.save(), context=context).data
    if name == "change_stock":
        item = find_entry(str(args.get("identifier", "")))
        change = args.get("change")
        # Gemini sends whole numbers as floats.
        if isinstance(change, bool) or not isinstance(change, (int, float)) or change != int(change):
            raise ValueError("change must be a whole number.")
        with entry_changes_by(user), locked_entries([item.pk]) as locked:
            if item.pk not in locked:
                raise ValueError("The entry no longer exists.")
            adjust_stock_as(user, locked[item.pk], int(change))
        return InventoryEntrySerializer(entries.get(pk=item.pk), context=context).data
    if name == "create_entry":
        data = {**args, "inventory": str(inventory.uuid)}
        data["type"] = data.pop("entry_type", "")
        if data.get("parent"):
            data["parent"] = find_entry(str(data["parent"])).uuid
        serializer = InventoryEntrySerializer(data=data, context=context)
        serializer.is_valid(raise_exception=True)
        return InventoryEntrySerializer(serializer.save(), context=context).data
    if name == "create_entries":
        return _create_entries(inventory, user, args.get("entries"))
    raise ValueError("Unknown inventory tool.")
