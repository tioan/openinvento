"""API of the settings that modules list in module.json, see module_settings.py."""

from django.db import transaction
from django.http import Http404
from rest_framework.authentication import SessionAuthentication
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from account_auth.models import InstanceSettings
from account_auth.permissions import IsInstanceAdmin
from account_auth.role_views import InventoryAccessMixin
from openinvento.api_errors import invalid_parameter

from .module_settings import (
    clean_value,
    describe_settings,
    get_setting_fields,
    store_values,
)


class ModuleSettingsView(APIView):
    """Only for people who are signed in, never with an API key: settings can decide where data goes."""

    authentication_classes = (SessionAuthentication,)
    scope = None

    def find_inventory(self, request, module, **kwargs):
        return None

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.inventory = self.find_inventory(request, **kwargs)
        self.fields = get_setting_fields(kwargs["module"], self.scope)
        if not self.fields:
            raise Http404

    def answer(self, module):
        return Response({"fields": describe_settings(module, self.fields, self.inventory)})

    def get(self, request, module, **kwargs):
        return self.answer(module)

    def patch(self, request, module, **kwargs):
        """Change the settings that are named. null goes back to the default and removes a secret."""
        fields = {field.key: field for field in self.fields}
        if not isinstance(request.data, dict):
            raise invalid_parameter("settings")
        values = {}
        for key, value in request.data.items():
            if key not in fields:
                raise invalid_parameter(key)
            try:
                values[key] = clean_value(fields[key], value)
            except ValueError:
                raise invalid_parameter(key) from None
        with transaction.atomic():
            store_values(module, values, self.inventory)
        return self.answer(module)


class InstanceModuleSettingsView(ModuleSettingsView):
    """Also for a disabled module, so it can be set up before it is enabled."""

    permission_classes = (IsInstanceAdmin,)
    scope = "instance"


class InventoryModuleSettingsView(InventoryAccessMixin, ModuleSettingsView):
    required_action = "admin"
    permission_classes = (IsAuthenticated,)
    scope = "inventory"

    def find_inventory(self, request, module, inventory_uuid):
        if module not in InstanceSettings.get_solo().enabled_modules:
            raise Http404
        return self.get_inventory(request, inventory_uuid)
