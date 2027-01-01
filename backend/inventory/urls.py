from django.urls import path
from rest_framework.routers import DefaultRouter

from .bulk_views import (
    BulkCategoryView,
    BulkDeleteView,
    BulkExportView,
    BulkFieldView,
    BulkInventoryView,
    BulkMoveView,
    BulkStockView,
    BulkTagsView,
)
from .label_batch_views import (
    AssignLabelView,
    LabelBatchesView,
    LabelBatchSheetView,
    LabelBatchView,
    UnassignLabelView,
)
from .member_views import InventoriesWithoutAdminView, InventoryRoleSettingsView
from .sheet_views import SheetFormatsView, SheetTestView
from .template_views import EntryTemplateViewSet
from .views import (
    ArticleAttachmentsView,
    ArticleCategoryViewSet,
    BarcodeProductLookupView,
    CategoryFieldViewSet,
    CodeLookupView,
    CodePdfView,
    ContentsPdfView,
    DashboardView,
    EntryHistoryView,
    EntryMainPhotoView,
    EntryMoveView,
    EntryPhotosView,
    EntryPhotoView,
    EntryPiecesView,
    EntryStockView,
    ExportInventoryView,
    ImportInventoryView,
    InventoryEntryViewSet,
    InventoryHistoryView,
    InventoryManageView,
    InventoryMembersView,
    InventoryViewSet,
    LabelPrinterOptionsView,
    LabelPrinterView,
    MagicArticleImportView,
    PieceBackView,
    PieceGoneView,
    PieceView,
    QrCodeSettingsView,
    QrCodeView,
    SavedFilterViewSet,
    SearchExportView,
    SearchFiltersView,
    SearchView,
    TagViewSet,
)

router = DefaultRouter()
router.register(r"inventories", InventoryViewSet, basename="inventory")
router.register(r"entries", InventoryEntryViewSet, basename="inventory-entry")
router.register(r"article-categories", ArticleCategoryViewSet, basename="article-category")
router.register(r"category-fields", CategoryFieldViewSet, basename="category-field")
router.register(r"tags", TagViewSet, basename="tag")
router.register(r"entry-templates", EntryTemplateViewSet, basename="entry-template")
router.register(r"saved-filters", SavedFilterViewSet, basename="saved-filter")

urlpatterns = [
    path("entries/bulk/move/", BulkMoveView.as_view(), name="bulk-move"),
    path("entries/bulk/category/", BulkCategoryView.as_view(), name="bulk-category"),
    path("entries/bulk/delete/", BulkDeleteView.as_view(), name="bulk-delete"),
    path("entries/bulk/export/", BulkExportView.as_view(), name="bulk-export"),
    path("entries/bulk/field/", BulkFieldView.as_view(), name="bulk-field"),
    path("entries/bulk/inventory/", BulkInventoryView.as_view(), name="bulk-inventory"),
    path("entries/bulk/stock/", BulkStockView.as_view(), name="bulk-stock"),
    path("entries/bulk/tags/", BulkTagsView.as_view(), name="bulk-tags"),
    path("entries/magic-import/", MagicArticleImportView.as_view(), name="magic-article-import"),
    path("entries/<uuid:entry_uuid>/photos/", EntryPhotosView.as_view(), name="entry-photos"),
    path("entries/<uuid:entry_uuid>/photos/<uuid:photo_uuid>/", EntryPhotoView.as_view(), name="entry-photo"),
    path("entries/<uuid:entry_uuid>/photos/<uuid:photo_uuid>/main/", EntryMainPhotoView.as_view(), name="entry-main-photo"),
    path("entries/<uuid:entry_uuid>/history/", EntryHistoryView.as_view(), name="entry-history"),
    path("entries/<uuid:entry_uuid>/pieces/", EntryPiecesView.as_view(), name="entry-pieces"),
    path("entries/<uuid:entry_uuid>/stock/", EntryStockView.as_view(), name="entry-stock"),
    path("entries/<uuid:entry_uuid>/move/", EntryMoveView.as_view(), name="entry-move"),
    path("pieces/<uuid:piece_uuid>/", PieceView.as_view(), name="piece"),
    path("pieces/<uuid:piece_uuid>/gone/", PieceGoneView.as_view(), name="piece-gone"),
    path("pieces/<uuid:piece_uuid>/back/", PieceBackView.as_view(), name="piece-back"),
    path("entries/<uuid:entry_uuid>/contents-pdf/", ContentsPdfView.as_view(), name="entry-contents-pdf"),
    path("article-attachments/", ArticleAttachmentsView.as_view(), name="article-attachments"),
    path("inventories/<uuid:inventory_uuid>/members/", InventoryMembersView.as_view(), name="inventory-members"),
    path("inventories/<uuid:inventory_uuid>/members/<uuid:user_uuid>/", InventoryMembersView.as_view(), name="inventory-member-delete"),
    path("inventories/<uuid:inventory_uuid>/role-settings/", InventoryRoleSettingsView.as_view(), name="inventory-role-settings"),
    path("inventories-without-admin/", InventoriesWithoutAdminView.as_view(), name="inventories-without-admin"),
    path("inventories-without-admin/<uuid:inventory_uuid>/", InventoriesWithoutAdminView.as_view(), name="inventory-name-admin"),
    path("inventories/<uuid:inventory_uuid>/", InventoryManageView.as_view(), name="inventory-manage"),
    path("inventories/<uuid:inventory_uuid>/export/", ExportInventoryView.as_view(), name="inventory-export"),
    path("inventories/<uuid:inventory_uuid>/history/", InventoryHistoryView.as_view(), name="inventory-history"),
    path("inventories/<uuid:inventory_uuid>/import/", ImportInventoryView.as_view(), name="inventory-import"),
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
    path("search/", SearchView.as_view(), name="search"),
    path("search/export/", SearchExportView.as_view(), name="search-export"),
    path("search/filters/", SearchFiltersView.as_view(), name="search-filters"),
    path("codes/lookup/", CodeLookupView.as_view(), name="code-lookup"),
    path("barcodes/lookup/", BarcodeProductLookupView.as_view(), name="barcode-product-lookup"),
    path("codes/batches/", LabelBatchesView.as_view(), name="label-batches"),
    path("codes/batches/<uuid:batch_uuid>/", LabelBatchView.as_view(), name="label-batch"),
    path("codes/batches/<uuid:batch_uuid>/sheet/", LabelBatchSheetView.as_view(), name="label-batch-sheet"),
    path("codes/labels/<str:code>/assign/", AssignLabelView.as_view(), name="label-assign"),
    path("codes/labels/<str:code>/unassign/", UnassignLabelView.as_view(), name="label-unassign"),
    path("codes/pdf/", CodePdfView.as_view(), name="code-pdf"),
    path("codes/label-printer/", LabelPrinterView.as_view(), name="code-label-printer"),
    path("codes/label-printer/options/", LabelPrinterOptionsView.as_view(), name="code-label-printer-options"),
    path("codes/sheet-formats/", SheetFormatsView.as_view(), name="code-sheet-formats"),
    path("codes/sheet-test/", SheetTestView.as_view(), name="code-sheet-test"),
    path("codes/qr/", QrCodeView.as_view(), name="code-qr"),
    path("codes/qr-settings/", QrCodeSettingsView.as_view(), name="code-qr-settings"),
] + router.urls
