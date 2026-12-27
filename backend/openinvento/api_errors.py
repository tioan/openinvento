"""One error format for the API.

Every error response below ``/api/`` is a JSON object with an English ``detail`` and a stable ``code``. Errors with
parameters carry them in ``params``, errors of single fields carry a code and a text per field in ``fields``.
The code is the only thing a client should rely on. The frontend translates it (``errors.<code>``) and shows
``detail`` as a fallback.

While the frontend is not switched yet, the exception handler repeats ``detail`` as ``error``.

The format comes from the DRF exception handler, plus ``handler404``/``handler500`` for URLs and crashes outside DRF.
Endpoints that still build an error response by hand keep their old body until they are converted.

Every error of the API is a member of ``ApiError``, which holds its HTTP status and its English text. The code is the
lowercase name of the member. A view raises one with ``raise api_error(ApiError.SOME_ERROR)``. Errors without a
member of their own, like a plain 404 or 401, get the name of their HTTP status as code (``not_found``,
``unauthorized``).
"""

from enum import Enum
from http import HTTPStatus

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404, JsonResponse
from django.views import defaults
from django.views.csrf import csrf_failure as django_csrf_failure
from rest_framework import exceptions
from rest_framework.views import exception_handler as drf_exception_handler


class ApiError(Enum):
    """The errors of the API: HTTP status and English default text of each. The code is the lowercase name.

    Every member needs a text of its own: two members with the same status and text would become aliases.
    """

    VALIDATION_ERROR = (400, "The request contains invalid data.")
    CSRF_FAILED = (403, "The CSRF check failed.")

    # Instance administration
    INSTANCE_ADMIN_REQUIRED = (403, "Administrator access is required.")
    CANNOT_REMOVE_OWN_ADMIN = (400, "You cannot remove your own administrator access.")
    CANNOT_DELETE_OWN_ACCOUNT = (400, "You cannot delete your own account.")
    LAST_ADMIN_REQUIRED = (400, "The instance must keep at least one administrator.")
    INVALID_MODULE_LIST = (400, "Provide a list of module names.")
    MODULE_UNAVAILABLE = (400, "One or more modules are unavailable.")
    MODULE_INCOMPATIBLE = (400, "One or more modules don't fit this version of OpenInvento.")
    MODULE_CATALOG_NOT_CONFIGURED = (404, "This instance has no module catalog.")
    MODULE_CATALOG_INVALID = (502, "The module catalog can't be trusted.")
    MODULE_CATALOG_OUTDATED = (502, "The module catalog is older than the one seen before.")
    MODULE_DOWNLOAD_FAILED = (502, "The module catalog or a module could not be downloaded.")
    MODULE_PACKAGE_INVALID = (400, "The file of the module can't be installed.")
    MODULE_NOT_IN_CATALOG = (404, "The catalog doesn't have this version.")
    MODULE_OLDER_VERSION = (400, "A newer version of the module is installed.")
    MODULE_TRIAL_FAILED = (400, "The module doesn't run on this instance.")
    MODULE_BUSY = (409, "Another module is being installed.")
    MODULE_RESTART_UNAVAILABLE = (409, "OpenInvento can't restart itself here. Restart it yourself.")
    MODULE_STILL_ENABLED = (400, "Disable the module first.")
    MODULE_NOT_LOADED = (400, "The data can only be deleted while the module is loaded.")
    RELEASE_INFO_UNAVAILABLE = (503, "Could not fetch release information.")

    # Requests of the inventory API
    PARAMETER_REQUIRED = (400, "A required parameter is missing.")
    INVALID_PARAMETER = (400, "A parameter has an invalid value.")
    FILE_REQUIRED = (400, "A file is required.")
    INVALID_IMAGE = (400, "Upload a valid JPEG or PNG image.")
    INVENTORY_NOT_ACCESSIBLE = (400, "Select an inventory you can access.")
    INACCESSIBLE_ITEMS = (400, "Some selected items are invalid or inaccessible.")
    CONTENTS_CANNOT_BE_KEPT = (400, "The contents can't be kept: shelves and boxes can't be at the top level.")
    CODE_NOT_FOUND = (404, "No inventory item was found for this code.")
    PRODUCT_NOT_FOUND = (404, "No product was found for this barcode.")
    PROVIDER_NOT_CONFIGURED = (503, "No suitable provider is configured in the inventory settings.")
    PROVIDER_API_KEY_MISSING = (503, "The provider of this inventory has no API key.")
    UPSTREAM_UNREACHABLE = (502, "An external service could not be reached.")
    IMAGE_ANALYSIS_FAILED = (502, "Image analysis failed.")

    # Login
    CREDENTIALS_REQUIRED = (400, "Credentials are required.")
    INVALID_CREDENTIALS = (401, "Invalid credentials.")
    EMAIL_LOGIN_DISABLED = (403, "Email login is disabled for this instance.")
    SIGNUP_DISABLED = (403, "Public signup is disabled for this instance.")

    # Labels. The text names what is in the way, like characters the label font cannot print.
    LABEL_NOT_PRINTABLE = (400, "The label cannot be printed.")
    LABEL_NAME_UNPRINTABLE = (400, "The label font cannot print some characters of the name.")

    # API keys
    INVALID_API_KEY_SCOPE = (400, "The scope must be one of: read, write, admin.")
    API_KEY_SCOPE_INSUFFICIENT = (403, "The scope of this API key does not allow the request.")

    # Roles of the members of an inventory
    ROLE_INSUFFICIENT = (403, "Your role in this inventory does not allow this.")
    LAST_INVENTORY_ADMIN = (400, "The inventory must keep at least one administrator while it has other members.")
    INVENTORY_HAS_ADMIN = (409, "This inventory has an administrator.")

    # Pieces with their own serial number
    PIECE_NOT_FOUND = (400, "This article has no such piece.")
    PIECE_ALREADY_GONE = (400, "This piece is no longer in stock already.")
    PIECE_ALREADY_IN_STOCK = (400, "This piece is in stock already.")
    PIECE_INCOMPLETE = (400, "A piece needs a serial number or a note.")
    PIECES_ONLY_FOR_ARTICLES = (400, "Only articles can have pieces.")
    MORE_PIECES_THAN_STOCK = (400, "There would be more pieces than the article has in stock.")
    SERIAL_NUMBER_EXISTS = (400, "This article already has a piece with this serial number.")
    SERIAL_NUMBER_TOO_LONG = (400, "The serial number in the category field is too long for a piece. Shorten it first.")
    SERIAL_NUMBER_IN_FIELD = (400, "The article has a serial number in its category field, which has to be taken over.")
    SERIAL_NUMBER_IN_PIECES = (400, "The serial numbers of this article belong to its pieces.")

    # Taking, adding and moving after a scan
    STOCK_ONLY_FOR_ARTICLES = (400, "Only articles have a stock.")
    NOT_ENOUGH_STOCK = (409, "There are not that many in stock.")
    PARENT_NOT_ALLOWED = (400, "This entry can't be put there.")
    ENTRIES_NOT_ALLOWED_THERE = (400, "Some of the entries can't be put there.")
    ENTRIES_WITHOUT_FIELD = (400, "Some of the entries don't have this field.")
    ENTRIES_OF_SEVERAL_INVENTORIES = (400, "All entries have to be in the same inventory.")
    ENTRY_MOVED_MEANWHILE = (409, "The entry is somewhere else by now.")

    # Copies and templates
    TOO_MANY_NEW_ENTRIES = (400, "That would create too many entries at once.")
    TEMPLATE_NAME_TAKEN = (400, "This inventory already has a template with this name.")

    # Inventories and uploads
    INVITES_DISABLED = (403, "Inventory user invites are disabled.")
    MANAGED_MEMBERS_FORBIDDEN = (403, "Members of this inventory are managed by single sign-on.")
    MANAGED_ROLE_FORBIDDEN = (403, "The role of this member comes from a single sign-on group.")
    FILE_TOO_LARGE = (400, "The file is too large.")
    # With the names in params["uses"], see inventory/deleting.py.
    ENTRIES_CHANGED_MEANWHILE = (409, "Something was put there or taken away in the meantime. Nothing was deleted.")
    ENTRY_ARCHIVED = (409, "That isn't possible with an archived entry. Set it to active first.")
    # With uuid, name and inventory in params, and can_restore.
    ENTRY_IN_TRASH = (404, "This was deleted. It is in the trash and can be restored from there.")
    # With uuid and name in params.
    IDENTIFIER_IN_TRASH = (409, "An entry in the trash has this identifier. Restore it, or remove it for good.")
    ENTRIES_NEED_PLACE = (409, "The place of these entries is archived or deleted, so they need another one.")
    ENTRIES_PROMISED = (409, "Nothing was changed, because this is promised to somebody. Cancel that first.")
    ENTRIES_IN_USE_CANT_ARCHIVE = (409, "Nothing was changed, because this is still in use.")
    ENTRIES_IN_USE = (409, "Nothing was deleted, because this is still in use.")
    ENTRY_IN_USE_CANT_MOVE = (409, "This can't move to another inventory, because it is still in use.")
    ENTRIES_IDENTIFIER_TAKEN = (409, "The other inventory has entries with the same identifiers already.")
    # With what it is in params["lost"], see inventory/bulk_inventory.py.
    ENTRIES_WOULD_LOSE_VALUES = (409, "Some values have no place in the other inventory and would be lost.")

    # Loans and reservations
    ENTRY_NOT_AVAILABLE = (409, "The item is not available in this period.")
    ENTRIES_NOT_AVAILABLE = (409, "Some of the items are not available in this period.")
    ENTRY_RESERVED = (409, "The item is reserved in this period.")
    RESERVATION_NOT_DUE = (409, "The reservation has not started yet.")
    RESERVATION_CLOSED = (409, "The reservation was cancelled, already lent out or is over.")
    KIT_ITEM_NOT_AVAILABLE = (409, "An item of the kit is not available in this period.")
    KIT_EMPTY = (409, "The kit has no items.")
    ENTRY_HELD = (409, "The item was returned with a problem that is not resolved yet.")
    ENTRY_HELD_FOR_BUYER = (409, "The item is held for a buyer.")
    LOAN_HAS_PROBLEM = (409, "The loan has a problem that is not resolved yet.")
    CHECKLIST_INCOMPLETE = (409, "Required items of the checklist are open.")
    CHECKLIST_CHANGED = (409, "The checklist was changed in the meantime.")
    CHECKLIST_EXISTS = (409, "There already is a checklist for this.")
    LOAN_ENTRY_FIXED = (409, "The item of this loan can't be changed because of a checklist or a return note.")
    LOAN_NOT_RETURNED = (409, "The loan is not returned yet.")
    LOAN_TOO_MANY_PHOTOS = (409, "The loan has the highest number of photos already.")
    LOAN_REQUESTS_DISABLED = (409, "Members can't ask for something in this inventory.")
    LOAN_REQUESTS_FULL = (409, "You have too many open requests in this inventory.")
    LOAN_REQUEST_CLOSED = (409, "The request was already decided or its days are over.")
    LOAN_REQUEST_ALL_OR_NOTHING = (409, "The member needs everything together.")
    LOAN_REQUEST_NOT_BOOKABLE = (409, "Something in the request is no longer in this inventory.")

    # Targets of outgoing requests
    TARGET_NOT_ALLOWED = (400, "The target address is not allowed.")
    TARGET_UNRESOLVABLE = (400, "The host name of the target cannot be resolved.")

    # Collections module
    COLLECTION_OWNER_ONLY = (403, "Only the owner of the collection can do this.")
    COLLECTION_READ_ONLY = (
        403,
        "Only the owner can change this collection. Without an owner, a member has to take it over first.",
    )
    COLLECTION_ENTRY_NOT_FOUND = (400, "One of the entries doesn't exist or isn't accessible.")
    COLLECTION_KIT_NOT_FOUND = (400, "One of the kits doesn't exist, is empty or belongs to another inventory.")
    COLLECTION_ENTRY_WRONG_INVENTORY = (400, "Entries must belong to the collection's inventory.")
    COLLECTION_ENTRY_TYPE = (400, "Only articles and boxes can be in a collection.")
    COLLECTION_OWNER_NOT_MEMBER = (400, "The new owner must be a member of the inventory.")
    COLLECTION_HAS_OWNER = (409, "The collection already has an owner.")
    COLLECTION_DECIDERS_ONLY = (403, "Only the people who decide on requests can do this.")
    COLLECTION_REQUESTS_UNAVAILABLE = (409, "Requests need a public collection and the loans module.")
    COLLECTION_REQUESTS_FULL = (409, "This collection can't take any more requests at the moment.")
    COLLECTION_REQUEST_PERIOD_TAKEN = (409, "Not free in this period.")
    COLLECTION_REQUEST_ALL_OR_NOTHING = (409, "The visitor needs everything together.")
    COLLECTION_REQUEST_CLOSED = (409, "The request was already decided or is over.")
    COLLECTION_REQUEST_NOT_BOOKABLE = (409, "The entry is no longer in the inventory, or the loans module is disabled.")
    COLLECTION_REQUEST_NOT_FINISHED = (409, "Only finished requests can be deleted.")
    COLLECTION_PARENT_WRONG_INVENTORY = (400, "A collection can only be part of one from the same inventory.")
    COLLECTION_PARENT_READ_ONLY = (403, "You can't change the collection that this one should be part of.")
    COLLECTION_PARENT_LOOP = (400, "A collection can't be part of itself or of a collection below it.")
    COLLECTION_TOO_DEEP = (400, "Collections can be nested at most 5 levels deep.")
    COLLECTION_TAG_WRONG_INVENTORY = (400, "The tags of the rule must belong to the collection's inventory.")
    COLLECTION_ENTRIES_BY_RULE = (409, "Some of the entries are in the collection because of their tags.")
    COLLECTION_ENTRY_BY_RULE = (409, "The entry is in the collection because of its tag. Remove the tag from the entry instead.")

    # Sales module
    SALES_ARTICLES_ONLY = (400, "Only articles can be for sale.")
    SALES_CURRENCY_REQUIRED = (400, "Choose a currency for the prices of this inventory first.")
    SALES_NOT_OFFERED = (409, "This article is not for sale.")
    SALES_NOT_ENOUGH_PIECES = (409, "Not that many pieces are for sale.")
    SALES_PIECES_LENT_OUT = (409, "Some of these pieces are lent out or reserved.")
    SALES_PIECES_HELD = (409, "Some of these pieces are held for someone else.")
    SALES_TOO_MANY_PIECES_CHOSEN = (400, "More recorded pieces were chosen than sold.")
    SALES_OFFER_HAS_HOLDS = (409, "Some of it is still held for buyers.")
    SALES_ONLY_IN_KITS = (409, "This article is only for sale as part of a kit.")
    SALES_OWNER_ONLY = (403, "Only the owner of the sales page can do this.")
    SALES_MEMBERS_CANT_OFFER = (403, "Only the owner of the sales page offers and sells here.")
    SALES_HAS_OWNER = (409, "The sales page has an owner, or never had one.")
    SALES_OWNER_NOT_MEMBER = (400, "The new owner of the sales page must be a member of the inventory.")
    SALES_DECIDERS_ONLY = (403, "You can't see or answer the requests of buyers.")
    SALES_REQUESTS_UNAVAILABLE = (409, "Requests need a public sales page.")
    SALES_REQUESTS_FULL = (409, "This page can't take any more requests at the moment.")
    SALES_REQUEST_OFFER_GONE = (409, "Some of it is no longer for sale.")
    SALES_AMOUNT_REQUIRED = (400, "Name an amount for everything without a price.")
    SALES_REQUEST_ALL_OR_NOTHING = (409, "The buyer needs everything together.")
    SALES_REQUEST_CLOSED = (409, "The request was already answered or has expired.")
    SALES_REQUEST_NOT_AVAILABLE = (409, "Not everything can be held for this buyer.")
    SALES_REQUEST_NOT_FINISHED = (409, "Only a finished request of a buyer can be deleted.")
    SALES_COSTS_HIDDEN = (403, "You can't see what things had cost in this inventory.")
    SALES_COST_ARTICLE_GONE = (409, "The article is no longer in this inventory, so its cost can't be calculated again.")
    SALES_KIT_HAS_BOX = (400, "A kit with a box in it can't be for sale.")

    # Purchases module
    PURCHASES_ACCESS_REQUIRED = (403, "You can't see the purchases of this inventory.")
    PURCHASES_RECORD_REQUIRED = (403, "You can't record or change purchases of this inventory.")
    PURCHASES_OWNER_REQUIRED = (403, "Only the owner of the purchases can do this.")
    PURCHASES_ALREADY_SET_UP = (409, "Someone else has set up purchases for this inventory already.")
    PURCHASES_CANNOT_TAKE_OVER = (409, "The purchases of this inventory have an owner.")
    PURCHASES_ARTICLE_UNAVAILABLE = (400, "An article isn't in this inventory any more.")
    PURCHASES_DISCOUNT_TOO_HIGH = (400, "The discount is higher than the prices and the postage together.")
    PURCHASES_RETURN_TOO_MANY = (400, "More pieces than this purchase still has can't be returned.")
    PURCHASES_REFUND_TOO_HIGH = (400, "The refunds are higher than the total of the purchase.")
    PURCHASES_PIECES_TAKEN = (409, "Some of these pieces are lent out, reserved or held for a buyer.")
    PURCHASES_TOO_MANY_PIECES = (400, "These are more recorded pieces than the number they belong to.")
    PURCHASES_PIECE_LISTED = (400, "This piece is in the purchase already.")
    PURCHASES_PIECE_RETURNED = (400, "This piece was returned to the shop. Delete the return first.")
    PURCHASES_PIECE_DISPOSED = (400, "This piece is in another disposal already.")
    PURCHASES_PIECE_SOLD = (400, "This piece was sold. Undo the sale first.")
    PURCHASES_ARTICLE_GONE = (409, "The article isn't in this inventory any more.")
    PURCHASES_CANCELLED = (409, "This purchase is cancelled and can't be changed any more.")
    PURCHASES_CANCEL_INSTEAD = (409, "A commercial purchase can't be deleted. Cancel it instead.")
    PURCHASES_NOT_COMMERCIAL = (409, "This is only for purchases of a commercial inventory.")
    PURCHASES_RECEIPT_KEPT = (409, "A receipt of a commercial purchase can't be deleted. Mark it as replaced instead.")
    PURCHASES_INVENTORY_KEPT = (
        409,
        "This inventory has commercial purchases, so it can't be deleted. Their owner can switch the purchases to private first.",
    )

    # Stocktake module
    STOCKTAKE_FINISHED = (409, "This stocktake is finished.")
    STOCKTAKE_OVERLAPS = (409, "Another stocktake is running for this place or a part of it.")
    STOCKTAKE_ENTRY_NOT_FOUND = (400, "This isn't in the inventory of the stocktake.")
    STOCKTAKE_UNDO_FIRST = (409, "It was moved, counted or marked as lost. Undo that first.")
    STOCKTAKE_LOSS_RECORDED = (409, "Only somebody who may record losses can take this one back.")
    STOCKTAKE_COUNTED_MEANWHILE = (409, "Somebody else has counted this meanwhile.")
    STOCKTAKE_STOCK_CHANGED = (409, "The stock has changed meanwhile.")

    # Notifications outside the app
    EMAIL_NOT_CONFIGURED = (400, "This instance has no mail server.")
    ACCOUNT_WITHOUT_EMAIL = (400, "Your account has no email address.")
    CHANNEL_EXISTS = (400, "You already get notifications by email.")
    UNKNOWN_SERVICE = (400, "This is not the URL of a supported service.")
    SENDER_NOT_RUNNING = (503, "Nothing is sent at the moment, because the task scheduler isn't running.")
    TOO_MANY_TESTS = (429, "Wait a minute before the next test.")
    INVALID_WEBHOOK_URL = (400, "Enter an address that starts with https:// or http://.")
    TOO_MANY_WEBHOOKS = (400, "You can't add more webhooks to this inventory.")
    TOO_MANY_CHANNELS = (400, "You can't add more channels.")
    OWN_TARGETS_DISABLED = (403, "Adding services and webhooks is switched off on this instance.")

    # Label printers module
    PRINTING_NOT_RUNNING = (503, "Nothing is printed at the moment, because the task scheduler isn't running.")
    PRINTER_QUEUE_FULL = (409, "Too many print jobs are waiting for this printer.")
    PRINTER_ADDRESS_REFUSED = (400, "Printers need an address in the own network, without a port.")
    PRINT_JOB_NOT_WAITING = (409, "This print job doesn't wait any more.")
    PRINT_JOB_RUNNING = (409, "This print job isn't finished yet.")

    def __init__(self, status, detail):
        self.status = status
        self.detail = detail

    @property
    def code(self):
        return self.name.lower()


def _api_error(error):
    """Only ``ApiError`` members are accepted, so a mistyped error fails early."""
    if not isinstance(error, ApiError):
        raise TypeError(f"Expected an ApiError, got {error!r}.")
    return error


def status_for(status):
    """The HTTP status of an error without a member of its own. Unknown statuses count as 400 or 500."""
    try:
        return HTTPStatus(status)
    except ValueError:
        return HTTPStatus.INTERNAL_SERVER_ERROR if status >= 500 else HTTPStatus.BAD_REQUEST


class ApiException(exceptions.APIException):
    """An exception for a member of ``ApiError``, with optional parameters and optional field errors."""

    def __init__(self, error, detail=None, params=None, fields=None):
        self.error = _api_error(error)
        self.status_code = error.status
        self.params = params
        self.fields = fields
        self.detail_text = detail if detail is not None else error.detail
        super().__init__(detail=self.detail_text, code=error.code)


def api_error(error, detail=None, params=None, fields=None):
    """Build an exception for ``raise api_error(ApiError.SOME_ERROR)``. Anything but an ``ApiError`` raises a TypeError."""
    return ApiException(error, detail, params, fields)


def field_error(error):
    """The ``fields`` entry of one field with this error."""
    _api_error(error)
    return [{"code": error.code, "detail": error.detail}]


def required_parameter(name):
    """A required parameter, query parameter or field of the request is missing."""
    return api_error(
        ApiError.PARAMETER_REQUIRED,
        params={"parameter": name},
        fields={name: field_error(ApiError.PARAMETER_REQUIRED)},
    )


def invalid_parameter(name, **params):
    """A parameter has a value the endpoint does not accept. Further parameters name the limits."""
    return api_error(
        ApiError.INVALID_PARAMETER,
        params={"parameter": name, **params},
        fields={name: field_error(ApiError.INVALID_PARAMETER)},
    )


def _body(code, detail, params, fields):
    body = {"detail": detail, "code": code}
    if params:
        body["params"] = params
    if fields:
        body["fields"] = fields
    return body


def error_body(error, detail=None, params=None, fields=None):
    """The JSON body of an error response for a member of ``ApiError``."""
    _api_error(error)
    return _body(error.code, detail if detail is not None else error.detail, params, fields)


def status_body(status, detail=None, params=None, fields=None):
    """The JSON body of an error response without a member of its own. The code is the name of the HTTP status."""
    http_status = status_for(status)
    return _body(http_status.name.lower(), detail if detail is not None else http_status.phrase, params, fields)


def _field_errors(value):
    """Turn the full details of a DRF validation error into ``{"code": ..., "detail": ...}`` items."""
    if isinstance(value, dict) and set(value) == {"message", "code"} and all(isinstance(item, str) for item in value.values()):
        return {"code": str(value["code"]), "detail": str(value["message"])}
    if isinstance(value, dict):
        return {key: _field_errors(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_field_errors(item) for item in value]
    return {"code": "invalid", "detail": str(value)}


def _validation_body(exc):
    details = exc.get_full_details()
    if isinstance(details, dict):
        fields = {key: item if isinstance(item, list) else [item] for key, item in _field_errors(details).items()}
    else:
        fields = {"non_field_errors": _field_errors(details if isinstance(details, list) else [details])}
    return error_body(ApiError.VALIDATION_ERROR, fields=fields)


def _body_from_exception(exc):
    if isinstance(exc, ApiException):
        return error_body(exc.error, exc.detail_text, exc.params, exc.fields)
    if isinstance(exc, exceptions.ValidationError):
        return _validation_body(exc)
    if isinstance(exc, exceptions.Throttled):
        wait = int(exc.wait) if exc.wait else None
        return status_body(exc.status_code, params={"retry_after": wait} if wait else None)
    if isinstance(exc, exceptions.PermissionDenied) and str(exc.detail).startswith("CSRF Failed"):
        # The text names the reason, for example a rejected origin. The frontend reads it.
        return error_body(ApiError.CSRF_FAILED, str(exc.detail))
    return status_body(exc.status_code, exc.detail if isinstance(exc.detail, str) else None)


def exception_handler(exc, context):
    """DRF exception handler: the default handling with the body of the format above."""
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()
    response = drf_exception_handler(exc, context)
    if response is None:
        return None
    body = _body_from_exception(exc)
    # The frontend reads "error" until it reads the code. This is the only place that adds it.
    body["error"] = body["detail"]
    response.data = body
    return response


def csrf_failure(request, reason=""):
    """View for a failed CSRF check of Django: JSON below /api/, Django's page elsewhere."""
    if request.path.startswith("/api/"):
        # The frontend recognises "CSRF verification failed" and retries once with a new token.
        detail = f"CSRF verification failed. {reason}".strip()
        return JsonResponse(error_body(ApiError.CSRF_FAILED, detail), status=403)
    return django_csrf_failure(request, reason=reason)


def handler404(request, exception=None):
    """404 of Django, for URLs no view answers: JSON below /api/, Django's page elsewhere."""
    if request.path.startswith("/api/"):
        return JsonResponse(status_body(404), status=404)
    return defaults.page_not_found(request, exception)


def handler500(request):
    """500 of Django, for crashes outside DRF: JSON below /api/, Django's page elsewhere."""
    if request.path.startswith("/api/"):
        return JsonResponse(status_body(500), status=500)
    return defaults.server_error(request)
