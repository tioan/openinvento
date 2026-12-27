"""The formats of sticker sheets, rolls and paper for labels (see sheets.py)."""

from collections.abc import Mapping

from django.http import FileResponse
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.authentication import StandardOrAPIKeyAuthMixin
from openinvento.api_errors import ApiError, api_error, required_parameter

from .sheets import formats_data, read_sheet_options, sheet_test_pdf


class SheetFormatsView(StandardOrAPIKeyAuthMixin, APIView):
    """The formats that labels can be printed on, and the limits of an own format. All measures are in mm."""

    api_key_scope = "read"

    def get(self, request, *args, **kwargs):
        return Response(formats_data())


class SheetTestView(StandardOrAPIKeyAuthMixin, APIView):
    """A test page as PDF for the format and shift in sheet: print it on plain paper and hold it against a sheet."""

    # It only draws the format, so it needs neither an inventory nor a role.
    api_key_scope = "read"

    def post(self, request, *args, **kwargs):
        if not isinstance(request.data, Mapping):
            raise api_error(ApiError.VALIDATION_ERROR)
        if request.data.get("sheet") is None:
            raise required_parameter("sheet")
        response = FileResponse(sheet_test_pdf(read_sheet_options(request.data["sheet"])), content_type="application/pdf")
        response["Content-Disposition"] = 'attachment; filename="openinvento-test-page.pdf"'
        return response
