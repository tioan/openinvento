from django.db import connection
from django.test import TestCase
from django.test.utils import CaptureQueriesContext
from rest_framework.exceptions import ValidationError

from account_auth.models import CustomUser
from inventory.models import (
    ArticleCategory,
    ArticleFieldValue,
    CategoryField,
    Inventory,
    InventoryEntry,
    Tag,
)
from modules.ai_assistant.inventory_tools import (
    execute_inventory_tool,
    inventory_tool_specs,
)


class InventoryToolTests(TestCase):
    def setUp(self):
        self.user = CustomUser.objects.create_user(username="inventory-tool-user")
        self.inventory = Inventory.objects.create(name="Tool inventory")
        self.inventory.users.add(self.user)

    def test_list_contents_includes_nested_entries_and_reports_truncation(self):
        garage = InventoryEntry.objects.create(
            inventory=self.inventory,
            name="Garage",
            type="area",
        )
        toolbox = InventoryEntry.objects.create(
            inventory=self.inventory,
            name="Toolbox",
            type="box",
            parent=garage,
        )
        drill = InventoryEntry.objects.create(
            inventory=self.inventory,
            name="Drill",
            type="article",
            parent=toolbox,
        )
        InventoryEntry.objects.filter(pk=drill.pk).update(image="articles/drill.jpg")

        result = execute_inventory_tool(
            self.inventory,
            self.user,
            "list_contents",
            {"identifier": str(garage.uuid)},
        )

        self.assertEqual(result["location"]["uuid"], str(garage.uuid))
        self.assertEqual(
            {entry["uuid"] for entry in result["entries"]},
            {str(toolbox.uuid), str(drill.uuid)},
        )
        self.assertIsNotNone(next(entry for entry in result["entries"] if entry["uuid"] == str(drill.uuid))["image"])
        self.assertFalse(result["truncated"])

        limited_result = execute_inventory_tool(
            self.inventory,
            self.user,
            "list_contents",
            {"identifier": str(garage.uuid), "limit": 1},
        )
        self.assertEqual(len(limited_result["entries"]), 1)
        self.assertTrue(limited_result["truncated"])

    def test_new_entries_get_the_icon_of_their_category(self):
        category = str(ArticleCategory.objects.create(inventory=self.inventory, name="Tools", icon="Hammer").pk)
        for arguments, icon in (({}, "Hammer"), ({"icon": ""}, "Hammer"), ({"icon": "Drill"}, "Drill")):
            with self.subTest(arguments=arguments):
                entry = {"ref": "saw", "name": "Saw", "entry_type": "article", "category": category, **arguments}
                (created,) = execute_inventory_tool(self.inventory, self.user, "create_entries", {"entries": [entry]})
                self.assertEqual(created["icon"], icon)
                del entry["ref"]
                created = execute_inventory_tool(self.inventory, self.user, "create_entry", entry)
                self.assertEqual(created["icon"], icon)
        categories = execute_inventory_tool(self.inventory, self.user, "list_categories", {})
        self.assertIn("Tools", [found["name"] for found in categories])

    def test_create_entries_creates_nested_entries_in_one_batch(self):
        basement = InventoryEntry.objects.create(
            inventory=self.inventory,
            name="Basement",
            type="area",
        )
        shelf = InventoryEntry.objects.create(
            inventory=self.inventory,
            name="Basement shelf",
            type="shelf",
            parent=basement,
        )

        result = execute_inventory_tool(
            self.inventory,
            self.user,
            "create_entries",
            {
                "entries": [
                    {
                        "ref": "decor-box",
                        "name": "Christmas decorations",
                        "entry_type": "box",
                        "parent": str(shelf.uuid),
                    },
                    {
                        "ref": "lights",
                        "name": "String of lights",
                        "entry_type": "article",
                        "parent_ref": "decor-box",
                        "description": "12m string of lights",
                    },
                    {
                        "ref": "snowman",
                        "name": "LED snowman",
                        "entry_type": "article",
                        "parent_ref": "decor-box",
                    },
                    {
                        "ref": "tree",
                        "name": "Christmas tree",
                        "entry_type": "article",
                        "parent_ref": "decor-box",
                        "description": "1.5m Christmas tree",
                    },
                ],
            },
        )

        box = InventoryEntry.objects.get(name="Christmas decorations")
        self.assertEqual(box.parent, shelf)
        self.assertEqual(len(result), 4)
        self.assertEqual(
            set(box.children.values_list("name", flat=True)),
            {"String of lights", "LED snowman", "Christmas tree"},
        )
        self.assertEqual(result[1]["parent"], str(box.uuid))

    def test_tools_create_and_move_areas_inside_areas(self):
        space = InventoryEntry.objects.create(inventory=self.inventory, name="Space", type="area")

        hack = execute_inventory_tool(
            self.inventory,
            self.user,
            "create_entry",
            {"name": "Hack", "entry_type": "area", "parent": space.identifier},
        )
        electronics, bench = execute_inventory_tool(
            self.inventory,
            self.user,
            "create_entries",
            {
                "entries": [
                    {"ref": "electronics", "name": "Electronics", "entry_type": "area", "parent": hack["uuid"]},
                    {"ref": "bench", "name": "Bench", "entry_type": "area", "parent_ref": "electronics"},
                ],
            },
        )

        self.assertEqual(hack["parent"], str(space.uuid))
        self.assertEqual(electronics["parent"], hack["uuid"])
        self.assertEqual(bench["parent"], electronics["uuid"])
        with self.assertRaises(ValidationError):
            execute_inventory_tool(
                self.inventory, self.user, "update_entry", {"identifier": hack["uuid"], "parent": bench["uuid"]},
            )
        moved = execute_inventory_tool(
            self.inventory, self.user, "update_entry", {"identifier": hack["uuid"], "parent": ""},
        )
        self.assertIsNone(moved["parent"])

    def test_tool_descriptions_say_that_areas_can_be_nested(self):
        descriptions = {spec["function"]["name"]: spec["function"]["description"] for spec in inventory_tool_specs()}

        for name in ("create_entry", "create_entries"):
            self.assertIn("inside another area", descriptions[name])

    def test_create_entries_rolls_back_the_batch_when_an_entry_is_invalid(self):
        with self.assertRaises(ValidationError):
            execute_inventory_tool(
                self.inventory,
                self.user,
                "create_entries",
                {
                    "entries": [
                        {"ref": "first", "name": "First", "entry_type": "area"},
                        {"ref": "invalid", "name": "Invalid", "entry_type": "unknown"},
                    ],
                },
            )

        self.assertFalse(InventoryEntry.objects.filter(name="First").exists())

    def test_search_finds_what_the_search_page_finds(self):
        def tool(tool_name, **arguments):
            return execute_inventory_tool(self.inventory, self.user, tool_name, arguments)

        area = tool("create_entry", name="Müllers Keller", entry_type="area")
        drill = tool("create_entry", name="Cordless drill", description="Blue, by Bosch", entry_type="article", parent=area["uuid"])
        other = Inventory.objects.create(name="Other inventory")
        InventoryEntry.objects.create(inventory=other, name="Bosch drill of others", type="article")

        def found(query, **arguments):
            return [entry["name"] for entry in tool("search_entries", query=query, **arguments)]

        self.assertEqual(found("bosch drill"), ["Cordless drill"])
        self.assertEqual(found("mueller"), ["Müllers Keller"])
        self.assertEqual(found(drill["identifier"]), ["Cordless drill"])
        self.assertEqual(found("bosch saw"), [])
        self.assertEqual(found(""), ["Cordless drill", "Müllers Keller"])
        self.assertEqual(found("", limit=1), ["Cordless drill"])
        self.assertEqual(found("", entry_type="area"), ["Müllers Keller"])
        tool("update_entry", identifier=drill["uuid"], name="Impact driver")
        self.assertEqual(found("impact bosch"), ["Impact driver"])
        self.assertEqual([entry["name"] for entry in tool("list_contents", identifier=area["uuid"])["entries"]], ["Impact driver"])

    def test_lists_load_the_field_values_of_all_entries_at_once(self):
        minimum = CategoryField.objects.get(inventory=self.inventory, key="minimum_quantity", category=None)
        area = InventoryEntry.objects.create(inventory=self.inventory, name="Workshop", type="area")
        for number in range(3):
            entry = InventoryEntry.objects.create(
                inventory=self.inventory, name=f"Screws {number}", type="article", parent=area, quantity=1, stock_tracking=True,
            )
            ArticleFieldValue.objects.create(entry=entry, field=minimum, value=5)

        for tool, arguments in (("search_entries", {"query": "screws"}), ("list_contents", {"identifier": str(area.uuid)})):
            with self.subTest(tool=tool):
                with CaptureQueriesContext(connection) as queries:
                    result = execute_inventory_tool(self.inventory, self.user, tool, arguments)
                entries = result if tool == "search_entries" else result["entries"]
                self.assertEqual([entry["low_stock"] for entry in entries], [True] * 3)
                for_one_entry = [query["sql"] for query in queries if 'WHERE "inventory_articlefieldvalue"."entry_id" = ' in query["sql"]]
                self.assertEqual(for_one_entry, [])

    def test_search_filters_by_tag_and_category(self):
        def tool(tool_name, **arguments):
            return execute_inventory_tool(self.inventory, self.user, tool_name, arguments)

        category = ArticleCategory.objects.create(inventory=self.inventory, name="electronics")
        tools, cables = (Tag.objects.create(inventory=self.inventory, name=name) for name in ("Tools", "Cables"))
        other = Inventory.objects.create(name="Other inventory")
        Tag.objects.create(inventory=other, name="Secret")
        for name, tags, of_category in (
            ("Cordless drill", (tools,), None), ("Soldering iron", (tools, cables), category), ("Tools catalog", (), category),
        ):
            InventoryEntry.objects.create(inventory=self.inventory, name=name, type="article", category=of_category).tags.set(tags)

        def found(**arguments):
            return [entry["name"] for entry in tool("search_entries", **arguments)]

        self.assertEqual(found(tags=["Tools"]), ["Cordless drill", "Soldering iron"])
        self.assertEqual(found(tags=[" tools", "CABLES"]), ["Soldering iron"])
        self.assertEqual(found(tags="Tools"), ["Cordless drill", "Soldering iron"])
        self.assertEqual(found(category="Electronics"), ["Soldering iron", "Tools catalog"])
        self.assertEqual(found(query="iron", category="electronics", tags=["Tools"], entry_type="article"), ["Soldering iron"])
        self.assertEqual(len(found(query="", category="", tags=[])), 3)
        self.assertEqual(len(found(query=None, category=None, tags=None, entry_type="article")), 3)
        # "Nothing found" would be a wrong answer to a wrong name.
        for arguments, hint in (({"tags": ["Secret"]}, "list_tags"), ({"category": "Tools"}, "list_categories"), ({"tags": [1]}, "list of names")):
            with self.assertRaisesMessage(ValueError, hint):
                tool("search_entries", **arguments)

    def test_tools_accept_printed_identifiers(self):
        area = InventoryEntry.objects.create(inventory=self.inventory, name="Workshop", type="area")

        def run(tool, **arguments):
            return execute_inventory_tool(self.inventory, self.user, tool, arguments)

        outer = run("create_entry", name="Toolbox", entry_type="box", parent=area.identifier)
        inner = run("create_entry", name="Screws", entry_type="box", parent=area.identifier)
        moved = run("update_entry", identifier=inner["identifier"], parent=outer["identifier"])
        [created] = run("create_entries", entries=[
            {"ref": "drills", "name": "Drills", "entry_type": "box", "parent": outer["identifier"]},
        ])

        self.assertEqual(outer["parent"], str(area.uuid))
        self.assertEqual(moved["parent"], outer["uuid"])
        self.assertEqual(created["parent"], outer["uuid"])
        self.assertEqual(run("get_entry", identifier=outer["identifier"])["uuid"], outer["uuid"])
        self.assertEqual(run("get_entry", identifier=outer["uuid"])["uuid"], outer["uuid"])

    def test_unknown_identifier_is_reported(self):
        with self.assertRaisesMessage(ValueError, "Entry not found in this inventory."):
            execute_inventory_tool(self.inventory, self.user, "get_entry", {"identifier": "NOPE123"})
