"""Every route asks for a role, and really refuses whoever has a lower one (see account_auth/roles.py)."""
import importlib
import re
import shutil
import tempfile
from collections import defaultdict
from io import BytesIO
from pathlib import Path
from typing import Any, NamedTuple

from django.conf import settings
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import transaction
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import URLPattern, get_resolver
from PIL import Image
from rest_framework.routers import APIRootView
from rest_framework.test import APIClient

from inventory.models import (
    ArticleAttachment,
    ArticleCategory,
    CategoryField,
    EntryPhoto,
    EntryTemplate,
    Inventory,
    InventoryEntry,
    Label,
    LabelBatch,
    Piece,
    SavedFilter,
    Tag,
)
from modules.registry import get_available_modules
from third_party_providers.models import ThirdPartyProvider

from ..models import (
    CustomUser,
    InstanceSettings,
    InventoryRole,
    InventoryRoleSettings,
    UserAPIKey,
)
from ..role_views import InventoryAccessMixin, declared_action
from ..roles import ACTIONS, ROLE_NAMES, SPECIAL_ACTIONS, SWITCHES, add_member

# Views that need no role, each with the reason.
WITHOUT_ROLE = {
    # Without an account
    "SignupView": "no account yet",
    "LoginView": "no account yet",
    "LoginConfigView": "no account yet",
    "GetCSRFTokenView": "no account yet",
    "OIDCLoginAPIView": "no account yet",
    "OIDCCallbackAPIView": "no account yet",
    # The user's own account
    "LogoutView": "own account",
    "MeView": "own account",
    "SidebarView": "own account, names the roles",
    "MyImageView": "own picture",
    "UserImageView": "instance administrators",
    "CredentialResetView": "own account",
    "APIKeyListView": "own keys",
    "APIKeyDetailView": "own keys",
    "NotificationListView": "own notifications",
    "NotificationDetailView": "own notifications",
    # The instance
    "UserListView": "instance administrators",
    "UserDetailView": "instance administrators",
    "InventoriesWithoutAdminView": "instance administrators",
    "InstanceSettingsView": "instance administrators, and what everybody sees of the instance",
    "InstanceBackupView": "instance administrators",
    "VersionCheckView": "instance administrators",
    "InstanceModuleSettingsView": "instance administrators",
    "ExternalModulesView": "instance administrators",
    "RestartView": "instance administrators",
    "ModuleCatalogView": "instance administrators",
    "InstalledModuleView": "instance administrators",
    "modules_view": "the enabled modules of the instance",
    "APIRootView": "a list of addresses",
    "LabelPrinterOptionsView": "the tapes that OpenInvento knows",
    "QrCodeSettingsView": "a setting of the instance",
    "SheetFormatsView": "the sheets of labels that OpenInvento knows",
    "SheetTestView": "a test page without data of an inventory",
    # Plain functions, which can't declare anything
    "protected_media_view": "asks roles.py itself",
    "health_view": "no data",
    "external_frontends_view": "no data of an inventory",
    "external_file_view": "no data of an inventory",
}
METHODS = ("get", "post", "put", "patch", "delete")


def package_of(view):
    """The name of the module a view belongs to. Empty for core, also for the files directly in modules/."""
    parts = view.__module__.split(".")
    return parts[1] if parts[0] == "modules" and len(parts) > 2 else ""


def module_examples():
    """{module: its tests/role_examples.py}.

    Such a file has set_up(world), cases(world, user) like core_cases(), and WITHOUT_ROLE. Its names have no prefix, but
    here they get the name of the module, since several modules have a SettingsView.
    """
    found = {}
    for module in get_available_modules():
        name = f"modules.{module.name}.tests.role_examples"
        if importlib.util.find_spec(name):
            found[module.name] = importlib.import_module(name)
    return found


def without_role():
    names = dict(WITHOUT_ROLE)
    for module, examples in module_examples().items():
        names.update({f"{module}.{name}": reason for name, reason in examples.WITHOUT_ROLE.items()})
    return names


def endpoints():
    """(name of the view, its class or None, HTTP method, action of a ViewSet or None) for every route."""
    def walk(patterns):
        for pattern in patterns:
            if not isinstance(pattern, URLPattern):
                yield from walk(pattern.url_patterns)
                continue
            callback = pattern.callback
            cls = getattr(callback, "cls", None) or getattr(callback, "view_class", None)
            package = package_of(cls or callback)
            name = (f"{package}." if package and cls is not APIRootView else "") + (cls or callback).__name__
            for method, action in (getattr(callback, "actions", None) or {}).items():
                if method not in cls.http_method_names:
                    continue
                yield name, cls, method.upper(), action
            if not getattr(callback, "actions", None):
                for method in METHODS:
                    if cls is None or (hasattr(cls, method) and method in cls.http_method_names):
                        yield name, cls, method.upper(), None
    return sorted(set(walk(get_resolver().url_patterns)), key=lambda found: (found[0], found[2], found[3] or ""))


def png(color="red"):
    output = BytesIO()
    Image.new("RGB", (4, 4), color).save(output, format="PNG")
    return output.getvalue()


class Case(NamedTuple):
    """A request that works for everybody who has the role for the action."""

    action: str
    method: str
    url: str
    data: Any = None
    format: str = "json"
    # A second action it needs, where a switch can make the first one the lower of both.
    also: str = "read"
    # The status it has with the role, if that is an error because of something else that is missing.
    status: int | None = None
    # Somebody who is no member gets an answer too, without anything of the inventory in it.
    for_everybody: bool = False


def core_cases(world, user):
    inventory, article = world.inventory.pk, world.article.pk
    about = f"/api/inventories/{inventory}/"
    entry = f"/api/entries/{article}/"
    photo = f"{entry}photos/{world.photo.pk}/"
    piece = f"/api/pieces/{world.piece.pk}/"
    attachment = f"/api/article-attachments/?id={world.attachment.pk}"
    new = {"inventory": str(inventory), "name": "New"}
    own_filter = f"/api/saved-filters/{world.filters[user.pk].pk}/" if user.pk in world.filters else "/api/saved-filters/0/"
    provider = f"/api/third-party-providers/{world.provider.pk}/"
    image = lambda: SimpleUploadedFile("photo.png", png(), content_type="image/png")
    codes = {"uuids": [str(article)]}
    selected = {"entries": [str(article)]}
    here = f"?inventory={inventory}"
    return {
        "InventoryViewSet.list": Case("read", "get", "/api/inventories/", for_everybody=True),
        "InventoryViewSet.retrieve": Case("read", "get", about),
        "InventoryViewSet.create": Case("read", "post", "/api/inventories/", {"name": "Mine"}, for_everybody=True),
        "InventoryManageView.GET": Case("read", "get", about),
        "InventoryManageView.PATCH": Case("admin", "patch", about, {"name": "Renamed"}),
        # Some of it is lent out and held, so deleting it has to be confirmed.
        "InventoryManageView.DELETE": Case("admin", "delete", f"{about}?include_busy=true"),
        "InventoryMembersView.GET": Case("read", "get", f"{about}members/"),
        "InventoryMembersView.POST": Case("admin", "post", f"{about}members/", {"user_uuid": str(world.newcomer.uuid)}),
        "InventoryMembersView.PATCH": Case("admin", "patch", f"{about}members/{world.member.uuid}/", {"role": "viewer"}),
        "InventoryRoleSettingsView.GET": Case("admin", "get", f"{about}role-settings/"),
        "InventoryRoleSettingsView.PATCH": Case("admin", "patch", f"{about}role-settings/", {"editors_delete": True}),
        "InventoryMembersView.DELETE": Case("read", "delete", f"{about}members/{user.uuid}/"),
        "InventoryMembersView.DELETE of somebody else": Case("admin", "delete", f"{about}members/{world.member.uuid}/"),
        "ExportInventoryView.GET": Case("edit", "get", f"{about}export/"),
        "ExportInventoryView.GET with names": Case(
            "inventory_history", "get", f"{about}export/?history_names=true", also="edit",
        ),
        "ImportInventoryView.GET": Case("admin", "get", f"{about}import/"),
        "ImportInventoryView.POST": Case("admin", "post", f"{about}import/", {"source": "nothing"}, status=400),
        "InventoryHistoryView.GET": Case("inventory_history", "get", f"{about}history/"),
        "EntryHistoryView.GET": Case("history", "get", f"{entry}history/"),
        "InventoryEntryViewSet.list": Case("read", "get", "/api/entries/", for_everybody=True),
        "InventoryEntryViewSet.retrieve": Case("read", "get", entry),
        "InventoryEntryViewSet.create": Case("edit", "post", "/api/entries/", {**new, "type": "article"}),
        "InventoryEntryViewSet.update": Case("edit", "put", entry, {**new, "type": "article"}),
        "InventoryEntryViewSet.partial_update": Case("edit", "patch", entry, {"name": "Renamed"}),
        "InventoryEntryViewSet.destroy": Case("delete", "delete", entry),
        "InventoryEntryViewSet.duplicate": Case("edit", "post", f"{entry}duplicate/", {}),
        "ContentsPdfView.POST": Case("edit", "post", f"/api/entries/{world.area.pk}/contents-pdf/", {}),
        "EntryPhotosView.GET": Case("read", "get", f"{entry}photos/"),
        "EntryPhotosView.POST": Case("edit", "post", f"{entry}photos/", {"image": image()}, "multipart"),
        "EntryPhotosView.PATCH": Case("edit", "patch", f"{entry}photos/", {"order": [str(world.photo.pk)]}),
        "EntryPhotosView.PATCH public": Case("publish", "patch", f"{entry}photos/", {"is_public": True}),
        "EntryPhotoView.PATCH": Case("edit", "patch", photo, {"is_public": False}),
        "EntryPhotoView.PATCH public": Case("publish", "patch", photo, {"is_public": True}),
        "EntryPhotoView.DELETE": Case("edit", "delete", photo),
        "EntryMainPhotoView.POST": Case("edit", "post", f"{photo}main/"),
        "ArticleAttachmentsView.GET": Case("read", "get", f"/api/article-attachments/?entry={article}"),
        "ArticleAttachmentsView.POST": Case(
            "edit", "post", f"/api/article-attachments/?entry={article}", {"link": "https://example.org/", "name": "Manual"},
        ),
        "ArticleAttachmentsView.PATCH": Case("edit", "patch", attachment, {"name": "Renamed"}),
        "ArticleAttachmentsView.DELETE": Case("edit", "delete", attachment),
        "EntryPiecesView.GET": Case("read", "get", f"{entry}pieces/"),
        "EntryPiecesView.POST": Case("edit", "post", f"{entry}pieces/", {"pieces": [{"serial_number": "SN-2"}]}),
        "PieceView.PATCH": Case("edit", "patch", piece, {"note": "Scratched"}),
        "PieceView.DELETE": Case("edit", "delete", piece),
        "PieceGoneView.POST": Case("edit", "post", f"{piece}gone/", {}),
        "PieceBackView.POST": Case("edit", "post", f"/api/pieces/{world.gone_piece.pk}/back/", {}),
        "EntryStockView.POST": Case("take_stock", "post", f"{entry}stock/", {"change": -1}),
        "EntryStockView.POST adding": Case("edit", "post", f"{entry}stock/", {"change": 1}),
        "EntryStockView.POST with a piece": Case(
            "edit", "post", f"{entry}stock/", {"change": -1, "gone": [str(world.piece.pk)]},
        ),
        "BulkMoveView.POST": Case("edit", "post", "/api/entries/bulk/move/", {**selected, "parent": str(world.area.pk)}),
        "BulkCategoryView.POST": Case("edit", "post", "/api/entries/bulk/category/", {**selected, "category": None}),
        "BulkDeleteView.POST": Case("delete", "post", "/api/entries/bulk/delete/", {**selected, "check_only": True}),
        "BulkExportView.POST": Case("read", "post", "/api/entries/bulk/export/", {**selected, "columns": ["name"]}),
        "BulkFieldView.POST": Case("edit", "post", "/api/entries/bulk/field/", {**selected, "field": str(world.field.pk), "remove": True}),
        # Into the inventory they are in, so an answer other than 403 is this 400. More in tests_bulk_inventory.py.
        "BulkInventoryView.POST": Case(
            "delete", "post", "/api/entries/bulk/inventory/", {**selected, "inventory": str(world.inventory.pk)}, status=400,
        ),
        "BulkStockView.POST": Case("edit", "post", "/api/entries/bulk/stock/", {**selected, "stock_tracking": True}),
        "BulkTagsView.POST": Case("edit", "post", "/api/entries/bulk/tags/", {**selected, "add": [str(world.tag.pk)]}),
        "EntryMoveView.POST": Case("edit", "post", f"{entry}move/", {"parent": str(world.area.pk)}),
        "ArticleCategoryViewSet.list": Case("read", "get", "/api/article-categories/", for_everybody=True),
        "ArticleCategoryViewSet.retrieve": Case("read", "get", f"/api/article-categories/{world.category.pk}/"),
        "ArticleCategoryViewSet.create": Case("admin", "post", "/api/article-categories/", new),
        "ArticleCategoryViewSet.update": Case("admin", "put", f"/api/article-categories/{world.category.pk}/", new),
        "ArticleCategoryViewSet.partial_update": Case(
            "admin", "patch", f"/api/article-categories/{world.category.pk}/", {"name": "Renamed"},
        ),
        "ArticleCategoryViewSet.destroy": Case("admin", "delete", f"/api/article-categories/{world.category.pk}/"),
        "CategoryFieldViewSet.list": Case("read", "get", "/api/category-fields/", for_everybody=True),
        "CategoryFieldViewSet.retrieve": Case("read", "get", f"/api/category-fields/{world.field.pk}/"),
        "CategoryFieldViewSet.create": Case("admin", "post", "/api/category-fields/", {
            "inventory": str(inventory), "label": "Weight", "field_type": "text",
        }),
        "CategoryFieldViewSet.update": Case("admin", "put", f"/api/category-fields/{world.field.pk}/", {
            "inventory": str(inventory), "label": "Weight", "field_type": "text",
        }),
        "CategoryFieldViewSet.partial_update": Case(
            "admin", "patch", f"/api/category-fields/{world.field.pk}/", {"label": "Weight"},
        ),
        "CategoryFieldViewSet.destroy": Case("admin", "delete", f"/api/category-fields/{world.field.pk}/"),
        "EntryTemplateViewSet.list": Case("read", "get", "/api/entry-templates/", for_everybody=True),
        "EntryTemplateViewSet.retrieve": Case("read", "get", f"/api/entry-templates/{world.template.pk}/"),
        "EntryTemplateViewSet.create": Case("edit", "post", "/api/entry-templates/", {**new, "type": "article"}),
        "EntryTemplateViewSet.create from an entry": Case(
            "edit", "post", "/api/entry-templates/", {"from_entry": str(article), "name": "From an entry"},
        ),
        "EntryTemplateViewSet.update": Case(
            "edit", "put", f"/api/entry-templates/{world.template.pk}/", {**new, "type": "article"},
        ),
        "EntryTemplateViewSet.partial_update": Case(
            "edit", "patch", f"/api/entry-templates/{world.template.pk}/", {"name": "Renamed"},
        ),
        "EntryTemplateViewSet.destroy": Case("edit", "delete", f"/api/entry-templates/{world.template.pk}/"),
        "TagViewSet.list": Case("read", "get", "/api/tags/", for_everybody=True),
        "TagViewSet.retrieve": Case("read", "get", f"/api/tags/{world.tag.pk}/"),
        "TagViewSet.create": Case("edit", "post", "/api/tags/", {**new, "color": "#112233"}),
        "TagViewSet.update": Case("admin", "put", f"/api/tags/{world.tag.pk}/", {**new, "color": "#112233"}),
        "TagViewSet.partial_update": Case("admin", "patch", f"/api/tags/{world.tag.pk}/", {"name": "Renamed"}),
        "TagViewSet.destroy": Case("admin", "delete", f"/api/tags/{world.tag.pk}/"),
        "SavedFilterViewSet.list": Case("read", "get", "/api/saved-filters/", for_everybody=True),
        "SavedFilterViewSet.retrieve": Case("read", "get", own_filter),
        "SavedFilterViewSet.create": Case("read", "post", "/api/saved-filters/", {**new, "query": "q=drill"}),
        "SavedFilterViewSet.create shared": Case(
            "edit", "post", "/api/saved-filters/", {**new, "query": "q=drill", "is_shared": True},
        ),
        "SavedFilterViewSet.update": Case("read", "put", own_filter, {**new, "query": "q=saw"}),
        "SavedFilterViewSet.partial_update": Case("read", "patch", own_filter, {"name": "Renamed"}),
        "SavedFilterViewSet.partial_update sharing": Case("edit", "patch", own_filter, {"is_shared": True}),
        "SavedFilterViewSet.destroy": Case("read", "delete", own_filter),
        "SavedFilterViewSet.destroy of somebody who left": Case(
            "edit", "delete", f"/api/saved-filters/{world.orphaned_filter.pk}/",
        ),
        "DashboardView.GET": Case("read", "get", "/api/dashboard/", for_everybody=True),
        "SearchView.GET": Case("read", "get", f"/api/search/{here}&q=drill", for_everybody=True),
        "SearchExportView.GET": Case("read", "get", f"/api/search/export/{here}&q=drill&columns=name", for_everybody=True),
        "SearchFiltersView.GET": Case("read", "get", f"/api/search/filters/{here}", for_everybody=True),
        "CodeLookupView.POST": Case("read", "post", "/api/codes/lookup/", {"identifier": world.article.identifier}),
        "LabelBatchesView.GET": Case("read", "get", f"/api/codes/batches/{here}", for_everybody=True),
        "LabelBatchesView.POST": Case("edit", "post", "/api/codes/batches/", {"inventory": str(inventory), "count": 2}),
        "LabelBatchView.DELETE": Case("edit", "delete", f"/api/codes/batches/{world.label.batch_id}/"),
        "LabelBatchSheetView.POST": Case(
            "edit", "post", f"/api/codes/batches/{world.label.batch_id}/sheet/", {"paper": "tape"},
        ),
        "AssignLabelView.POST": Case("edit", "post", f"/api/codes/labels/{world.label.code}/assign/", {"entry": str(article)}),
        "UnassignLabelView.POST": Case("edit", "post", f"/api/codes/labels/{world.assigned_label.code}/unassign/"),
        "InventoryEntryViewSet.create with a label": Case(
            "edit", "post", "/api/entries/", {**new, "type": "article", "label_code_input": world.label.code},
        ),
        "CodePdfView.POST": Case("edit", "post", "/api/codes/pdf/", codes),
        "LabelPrinterView.POST": Case("edit", "post", "/api/codes/label-printer/", codes),
        "QrCodeView.POST": Case("edit", "post", "/api/codes/qr/", {"uuid": str(article)}),
        "BarcodeProductLookupView.POST": Case(
            "edit", "post", "/api/barcodes/lookup/", {"barcode": "4006381333931", "inventory": str(inventory)}, status=503,
        ),
        "MagicArticleImportView.POST": Case(
            "edit", "post", "/api/entries/magic-import/", {"image": image(), "inventory": str(inventory)}, "multipart",
            status=503,
        ),
        "ThirdPartyProviderViewSet.list": Case("read", "get", "/api/third-party-providers/", for_everybody=True),
        "ThirdPartyProviderViewSet.configurations": Case(
            "read", "get", "/api/third-party-providers/configurations/", for_everybody=True,
        ),
        "ThirdPartyProviderViewSet.retrieve": Case("read", "get", provider),
        "ThirdPartyProviderViewSet.create": Case("admin", "post", "/api/third-party-providers/", {
            **new, "provider": "gemini", "type": "object_detection_llm", "api_key": "abc", "model_name": "gemini-flash",
        }),
        "ThirdPartyProviderViewSet.partial_update": Case("admin", "patch", provider, {"name": "Renamed"}),
        "ThirdPartyProviderViewSet.destroy": Case("admin", "delete", provider),
        "InventoryModuleSettingsView.GET": Case("admin", "get", f"/api/modules/stocktake/settings/{inventory}/"),
        "InventoryModuleSettingsView.PATCH": Case("admin", "patch", f"/api/modules/stocktake/settings/{inventory}/", {}),
    }


class World(TestCase):
    """An inventory with one of everything, and a member with each role."""

    @classmethod
    def setUpClass(cls):
        cls.media = tempfile.mkdtemp()
        cls.enterClassContext(override_settings(MEDIA_ROOT=cls.media))
        cls.addClassCleanup(shutil.rmtree, cls.media, ignore_errors=True)
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        cls.inventory = Inventory.objects.create(name="Workshop")
        cls.users, cls.filters = {}, {}
        for role in InventoryRole:
            user = CustomUser.objects.create_user(username=ROLE_NAMES[role])
            add_member(cls.inventory, user, role)
            cls.users[role] = user
            cls.filters[user.pk] = SavedFilter.objects.create(
                inventory=cls.inventory, owner=user, name="Own", query="q=drill",
            )
        # Keeps the inventory when the only Admin leaves.
        cls.member = CustomUser.objects.create_user(username="member")
        add_member(cls.inventory, cls.member, InventoryRole.ADMIN)
        cls.newcomer = CustomUser.objects.create_user(username="newcomer")
        cls.stranger = CustomUser.objects.create_user(username="stranger")
        cls.orphaned_filter = SavedFilter.objects.create(
            inventory=cls.inventory, owner=cls.stranger, name="Left", query="q=drill", is_shared=True,
        )
        create = InventoryEntry.objects.create
        cls.area = create(inventory=cls.inventory, type="area", name="Shed")
        cls.article = create(inventory=cls.inventory, type="article", name="Drill", quantity=5, stock_tracking=True)
        batch = LabelBatch.objects.create(inventory=cls.inventory, count=2)
        cls.label = Label.objects.create(batch=batch, code="G65JJKSJ")
        cls.assigned_label = Label.objects.create(batch=batch, code="7GQ2MX43", entry=cls.area)
        cls.piece = Piece.objects.create(entry=cls.article, serial_number="SN-1")
        cls.gone_piece = Piece.objects.create(entry=cls.article, serial_number="SN-0", gone_at="2026-01-01T00:00Z")
        cls.photo = EntryPhoto(entry=cls.article, image=ContentFile(png(), name="photo.png"), position=0)
        cls.photo.save()
        cls.attachment = ArticleAttachment.objects.create(entry=cls.article, link="https://example.org/", name="Manual")
        cls.category = ArticleCategory.objects.create(inventory=cls.inventory, name="Tools")
        cls.field = CategoryField.objects.create(inventory=cls.inventory, label="Colour", key="colour", field_type="text")
        cls.template = EntryTemplate.objects.create(inventory=cls.inventory, name="Drills", type="article")
        cls.tag = Tag.objects.create(inventory=cls.inventory, name="Loud", color="#112233")
        cls.provider = ThirdPartyProvider(
            inventory=cls.inventory, provider="gemini", type="object_detection_llm", name="Gemini",
            model_name="gemini-flash",
        )
        cls.provider.api_key = "abc"
        cls.provider.save()

    def setUp(self):
        # So many requests come close to the rate limit, together with those of other tests before or after.
        cache.clear()
        self.addCleanup(cache.clear)

    @staticmethod
    def send(user, case):
        """The response to the request, without keeping what it changed."""
        client = APIClient()
        client.force_login(user)
        with transaction.atomic():
            response = getattr(client, case.method)(case.url, case.data, format=case.format)
            transaction.set_rollback(True)
        return response


def is_refused(response):
    return response.status_code == 403 and response.json().get("code") == "role_insufficient"


class RouteTests(World):
    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        settings = InstanceSettings.get_solo()
        settings.enabled_modules = [module.name for module in get_available_modules()]
        settings.save()
        for examples in module_examples().values():
            examples.set_up(cls)

    def cases(self, user):
        cases = core_cases(self, user)
        for module, examples in module_examples().items():
            cases.update({f"{module}.{name}": case for name, case in examples.cases(self, user).items()})
        return cases

    def test_every_route_has_an_example(self):
        names = {f"{name}.{action or method}" for name, _cls, method, action in endpoints() if name not in without_role()}
        examples = {name.split(" ")[0] for name in self.cases(self.newcomer)}
        self.assertEqual(sorted(names - examples), [], "without an example here or in tests/role_examples.py of its module")
        self.assertEqual(sorted(examples - names), [], "there is no such route")

    def test_every_route_refuses_whoever_has_a_lower_role(self):
        self.check_all_roles({**ACTIONS, **{name: action.role for name, action in SPECIAL_ACTIONS.items()}})

    def test_every_route_follows_the_switches(self):
        """All of them on. One by one, they are tested without the routes in tests_role_settings.py."""
        InventoryRoleSettings.objects.create(inventory=self.inventory, **dict.fromkeys(SWITCHES, True))
        self.check_all_roles({**ACTIONS, **{name: action.switched for name, action in SPECIAL_ACTIONS.items()}})

    def check_all_roles(self, levels):
        for role, user in self.users.items():
            for name, case in self.cases(user).items():
                with self.subTest(role=ROLE_NAMES[role], request=name):
                    response = self.send(user, case)
                    if role < max(levels[case.action], levels[case.also]):
                        self.assertTrue(is_refused(response), response.status_code)
                    elif case.status:
                        self.assertEqual(response.status_code, case.status)
                    else:
                        self.assertLess(response.status_code, 400, getattr(response, "data", None))

    def test_nobody_else_gets_anything(self):
        for name, case in self.cases(self.stranger).items():
            with self.subTest(request=name):
                response = self.send(self.stranger, case)
                self.assertFalse(is_refused(response), "would say that there is such an inventory")
                if not case.for_everybody:
                    self.assertIn(response.status_code, (400, 404))
                elif case.method == "get":
                    content = b"".join(response) if response.streaming else response.content
                    self.assertNotIn(str(self.inventory.pk).encode(), content)

    def test_the_declaration_says_what_the_route_needs(self):
        cases = self.cases(self.newcomer)
        for name, cls, method, action in endpoints():
            if name in without_role():
                continue
            with self.subTest(view=name, method=method, action=action):
                example = f"{name}.{action or method}"
                # An action of a ViewSet can have several methods.
                case = cases.get(f"{example} {method}") or cases[example]
                self.assertEqual(declared_action(cls, method, action), case.action)


class DeclarationTests(SimpleTestCase):
    def test_every_view_declares_its_action_or_says_why_not(self):
        found = {name: cls for name, cls, _method, _action in endpoints()}
        self.assertGreaterEqual(len(found), 50, "the walk over the routes found too few views")
        for name, cls in found.items():
            with self.subTest(view=name):
                if name in without_role():
                    self.assertFalse(getattr(cls, "required_action", None), "is in WITHOUT_ROLE and declares an action")
                    continue
                self.assertTrue(cls and issubclass(cls, InventoryAccessMixin), "neither uses the mixin nor is in WITHOUT_ROLE")
                self.assertIsNotNone(cls.required_action, "declares no action")
                names = cls.required_action.values() if isinstance(cls.required_action, dict) else [cls.required_action]
                self.assertLessEqual(set(names), {*ACTIONS, *SPECIAL_ACTIONS})

    def test_a_view_without_a_declaration_needs_admin(self):
        class Forgotten(InventoryAccessMixin):
            pass

        class Partly(InventoryAccessMixin):
            required_action = {"GET": "read", "lend": "borrow"}  # noqa: RUF012

        self.assertEqual(declared_action(Forgotten, "GET"), "admin")
        self.assertEqual(declared_action(Partly, "HEAD"), "read")
        self.assertEqual(declared_action(Partly, "POST", "lend"), "borrow")
        self.assertEqual(declared_action(Partly, "POST"), "admin")
        self.assertEqual(declared_action(Partly, "OPTIONS"), "read")

    def test_every_module_has_examples(self):
        """Without the file, a module without views of its own would go unnoticed, and so would its first view."""
        self.assertEqual(set(module_examples()), {module.name for module in get_available_modules()})

    # Whoever goes around roles.py forgets the role, both for the inventories of a user and for the members of one.
    AROUND = re.compile(
        r"[uU]ser\.inventories\b|inventor(y|ies)__users|memberships__|\.filter\(users=|, users=|\binventories="
        r"|\.users\.(all|filter|exclude|values|values_list|get|iterator)\("
    )
    # What stays, and why: (file, part of the line).
    ALLOWED = (
        ("account_auth/models.py", "The columns and the table are those that Django created for"),  # only a description
        ("inventory/views.py", "CustomUser.objects.exclude(inventories=inventory)"),  # who can still be invited
        ("modules/loans/access.py", "entry.inventory.users.values_list("),  # who has left
        ("modules/purchases/signals.py", "sender=CustomUser.inventories.through"),  # somebody leaves
        ("modules/purchases/signals.py", "inventory.users.exclude(pk__in=leaving)"),  # the last member leaves
    )

    def test_nobody_looks_up_the_inventories_of_a_user_without_roles_py(self):
        root = Path(settings.BASE_DIR)
        found, allowed = defaultdict(list), set()
        for path in root.rglob("*.py"):
            relative = path.relative_to(root)
            if {"tests", "migrations", ".venv"} & set(relative.parts) or path.name == "roles.py":
                continue
            for number, line in enumerate(path.read_text().splitlines(), 1):
                if not self.AROUND.search(line) or line.lstrip().startswith("#"):
                    continue
                reasons = {(name, part) for name, part in self.ALLOWED if name == str(relative) and part in line}
                allowed |= reasons
                if not reasons:
                    found[str(relative)].append(number)
        self.assertEqual(dict(found), {}, "use account_auth/roles.py")
        self.assertEqual(set(self.ALLOWED) - allowed, set(), "isn't there any more")


class RoleAndKeyTests(World):
    def key_client(self, role, scope):
        _, secret = UserAPIKey.objects.create_key(name="script", user=self.users[role], scope=scope)
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f"Api-Key {secret}")
        return client

    def test_the_lower_one_of_role_and_scope_counts(self):
        url = f"/api/entries/{self.article.pk}/"
        for role, scope, code in (
            (InventoryRole.EDITOR, "write", None),
            (InventoryRole.EDITOR, "read", "api_key_scope_insufficient"),
            (InventoryRole.VIEWER, "admin", "role_insufficient"),
        ):
            with self.subTest(role=role.name, scope=scope):
                response = self.key_client(role, scope).patch(url, {"name": "Saw"}, format="json")
                self.assertEqual(response.status_code, 403 if code else 200)
                self.assertEqual(response.json().get("code"), code)

    def test_a_key_shrinks_with_its_owner(self):
        client = self.key_client(InventoryRole.EDITOR, "admin")
        url = f"/api/entries/{self.article.pk}/"
        self.assertEqual(client.patch(url, {"name": "Saw"}, format="json").status_code, 200)
        self.users[InventoryRole.EDITOR].memberships.update(role=InventoryRole.VIEWER)
        self.assertTrue(is_refused(client.patch(url, {"name": "Drill"}, format="json")))


class MovingToAnotherInventoryTests(World):
    """It takes the entry out of the inventory, so it needs what deleting needs there."""

    def test_it_needs_deleting_here_and_editing_there(self):
        other = Inventory.objects.create(name="Attic")
        url = f"/api/entries/{self.article.pk}/"
        InventoryEntry.objects.filter(pk=self.article.pk).update(category=None)
        for role, there, allowed in (
            (InventoryRole.EDITOR, InventoryRole.ADMIN, False),
            (InventoryRole.ADMIN, InventoryRole.BORROWER, False),
            (InventoryRole.ADMIN, InventoryRole.EDITOR, True),
        ):
            with self.subTest(here=role.name, there=there.name), transaction.atomic():
                add_member(other, self.users[role], there)
                response = self.send(self.users[role], Case("edit", "patch", url, {"inventory": str(other.pk)}))
                self.assertEqual(is_refused(response), not allowed, response.data)
                self.assertEqual(response.status_code, 200 if allowed else 403)
                transaction.set_rollback(True)

    def test_an_inventory_of_others_is_no_target(self):
        other = Inventory.objects.create(name="Attic")
        response = self.send(
            self.users[InventoryRole.ADMIN],
            Case("edit", "patch", f"/api/entries/{self.article.pk}/", {"inventory": str(other.pk)}),
        )
        self.assertEqual(response.status_code, 400)


class WhatEachRoleSeesTests(World):
    def members(self, role):
        return self.send(self.users[role], Case("read", "get", f"/api/inventories/{self.inventory.pk}/members/")).json()

    def test_only_admins_see_all_accounts_and_addresses(self):
        CustomUser.objects.filter(pk=self.member.pk).update(email="member@example.org")
        for role in InventoryRole:
            with self.subTest(role=role.name):
                data = self.members(role)
                self.assertEqual(len(data["members"]), 5)
                is_admin = role == InventoryRole.ADMIN
                self.assertEqual("newcomer" in str(data), is_admin)
                self.assertEqual("member@example.org" in str(data), is_admin)
                self.assertEqual(data["can_invite"], is_admin)
                self.assertEqual({member["role"] for member in data["members"]}, set(ROLE_NAMES.values()))

    def test_the_history_only_shows_rows_of_inventories_where_the_role_allows_it(self):
        other = Inventory.objects.create(name="Attic")
        editor = self.users[InventoryRole.EDITOR]
        add_member(other, editor, InventoryRole.VIEWER)
        admin = self.users[InventoryRole.ADMIN]
        add_member(other, admin, InventoryRole.ADMIN)
        client = APIClient()
        client.force_login(admin)
        url = f"/api/entries/{self.article.pk}/"
        self.assertEqual(client.patch(url, {"name": "Moved"}, format="json").status_code, 200)
        InventoryEntry.objects.filter(pk=self.article.pk).update(inventory=other)
        self.assertTrue(client.get(f"{url}history/").json()["results"])
        self.assertTrue(is_refused(self.send(editor, Case("history", "get", f"{url}history/"))))

    def test_media_is_only_for_members(self):
        path = f"/media/{self.photo.image.name}"
        self.assertEqual(self.send(self.users[InventoryRole.VIEWER], Case("read", "get", path)).status_code, 200)
        self.assertEqual(self.send(self.stranger, Case("read", "get", path)).status_code, 404)
