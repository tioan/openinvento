from rest_framework import serializers

from inventory.serializers import InventoryField
from openinvento.changed_fields import ChangedFieldsMixin

from .catalog import get_provider_configuration
from .models import ThirdPartyProvider


class ThirdPartyProviderSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    provider = serializers.CharField(max_length=40)
    type = serializers.CharField(max_length=40)
    api_key = serializers.CharField(write_only=True, required=False, allow_blank=False)
    model_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    api_url = serializers.URLField(max_length=500, required=False, allow_blank=True, write_only=True)
    inventory = InventoryField()
    has_api_key = serializers.SerializerMethodField()

    class Meta:
        model = ThirdPartyProvider
        fields = ("uuid", "inventory", "provider", "type", "name", "api_key", "model_name", "api_url", "has_api_key", "created_at", "updated_at")
        read_only_fields = ("uuid", "has_api_key", "created_at", "updated_at")

    def get_has_api_key(self, obj):
        return bool(obj.encrypted_api_key)

    def validate(self, attrs):
        if attrs.get("api_url"):
            raise serializers.ValidationError({"api_url": "Ollama's server URL is configured by the deployment."})
        provider = attrs.get("provider", getattr(self.instance, "provider", None))
        provider_type = attrs.get("type", getattr(self.instance, "type", None))
        configuration = get_provider_configuration(provider, provider_type)
        if configuration is None:
            raise serializers.ValidationError({"provider": "This provider configuration is not available."})
        if self.instance is None and "model_name" not in attrs and configuration.get("default_model"):
            attrs["model_name"] = configuration["default_model"]
        key_value = attrs.get("api_key", None)
        has_existing_key = self.instance is not None and bool(self.instance.encrypted_api_key)
        if configuration["requires_api_key"] and not (key_value or has_existing_key):
            raise serializers.ValidationError({"api_key": "An API key is required."})
        if configuration.get("requires_model") and not (attrs.get("model_name", getattr(self.instance, "model_name", "")).strip()):
            raise serializers.ValidationError({"model_name": "A model name is required."})
        if self.instance is not None and "inventory" in attrs and attrs["inventory"].pk != self.instance.inventory_id:
            raise serializers.ValidationError({"inventory": "A provider cannot be moved to another inventory."})
        return attrs

    def create(self, validated_data):
        api_key = validated_data.pop("api_key", "")
        instance = ThirdPartyProvider(**validated_data)
        if api_key:
            instance.api_key = api_key
            # the api_key setter will handle encryption and saving to the encrypted_api_key field
        instance.save()
        return instance

    def update(self, instance, validated_data):
        api_key = validated_data.pop("api_key", None)
        if api_key is not None:
            instance.api_key = api_key
            validated_data["encrypted_api_key"] = instance.encrypted_api_key
        return super().update(instance, validated_data)
