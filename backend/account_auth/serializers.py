from django.conf import settings
from django.contrib.auth import password_validation
from django.db import transaction
from rest_framework import serializers

from openinvento.changed_fields import ChangedFieldsMixin

from .models import CustomUser, InstanceSettings, Notification
from .oidc import changes_break_glass_username
from .profile_images import images_in
from .services import create_user_inventory

BREAK_GLASS_RENAME_ERROR = 'This username is a break-glass login (LOCAL_LOGIN_USERS) and cannot be changed.'


class ProfileImageField(serializers.Field):
    """The address of a user's picture, or None. Needs ``request`` in the context, for who is asking."""

    def __init__(self, **kwargs):
        super().__init__(source="pk", read_only=True, **kwargs)

    def to_representation(self, user_id):
        return images_in(self.context).address(user_id)


class UserSerializer(serializers.ModelSerializer):
    image = ProfileImageField()
    # False for accounts created by single sign-on, which have no local password.
    has_password = serializers.SerializerMethodField()

    class Meta:
        model = CustomUser
        fields = ('uuid', 'username', 'email', 'name', 'is_superuser', 'require_reset', 'has_password', 'image')

    def get_has_password(self, obj):
        return obj.has_usable_password()


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ('uuid', 'kind', 'title', 'message', 'link', 'metadata', 'read', 'created_at')
        read_only_fields = fields


def users_have_email():
    """Whether administrators can enter the email addresses of users: to sign in or to get notifications."""
    return InstanceSettings.get_solo().allow_email_login or settings.EMAIL_CONFIGURED


class AdminUserSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    """ AdminUserSerializer is used for admin operations on CustomUser instances. It allows for the creation and updating of users, including setting passwords and superuser status. The serializer also handles validation for unique usernames and emails, as well as password strength requirements."""
    name = serializers.CharField(max_length=35, required=False)
    password = serializers.CharField(write_only=True, required=False, min_length=8)
    image = ProfileImageField()

    class Meta:
        model = CustomUser
        fields = ('uuid', 'username', 'email', 'name', 'is_superuser', 'require_reset', 'password', 'image')
        read_only_fields = ('uuid', 'require_reset')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not users_have_email():
            self.fields.pop('email', None)

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value

    def validate_email(self, value):
        if not value:
            return None

        queryset = CustomUser.objects.filter(email__iexact=value)
        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError('A user with that email already exists.')
        return value

    def validate_username(self, value):
        queryset = CustomUser.objects.filter(username__iexact=value)
        if self.instance:
            queryset = queryset.exclude(pk=self.instance.pk)
        if queryset.exists():
            raise serializers.ValidationError('A user with that username already exists.')
        if self.instance and changes_break_glass_username(self.instance.username, value):
            raise serializers.ValidationError(BREAK_GLASS_RENAME_ERROR)
        return value

    def create(self, validated_data):
        password = validated_data.pop('password')
        validated_data['email'] = validated_data.get('email') or None
        # Use the username as the default (display) name
        validated_data.setdefault('name', validated_data['username'])
        # The Django admin portal needs is_staff, so it is set together with is_superuser.
        validated_data['is_staff'] = bool(validated_data.get('is_superuser'))
        user = CustomUser.objects.create_user(password=password, **validated_data)
        if not user.email:
            user.email = None
            user.save(update_fields=['email'])
        user.require_reset = True
        user.save(update_fields=['require_reset'])
        create_user_inventory(user)
        return user

    def update(self, instance, validated_data):
        password = validated_data.pop('password', None)
        if 'email' in validated_data:
            validated_data['email'] = validated_data['email'] or None
        if 'is_superuser' in validated_data:
            validated_data['is_staff'] = validated_data['is_superuser']
        if password:
            instance.set_password(password)
            validated_data |= {'password': instance.password, 'require_reset': True}
        return super().update(instance, validated_data)


class SignupSerializer(serializers.ModelSerializer):
    """Validiert die Eingabe und erstellt den User"""
    name = serializers.CharField(max_length=35, required=False)
    password = serializers.CharField(write_only=True)

    class Meta:
        model = CustomUser
        fields = ('username', 'email', 'name', 'password')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not InstanceSettings.get_solo().allow_email_login:
            self.fields.pop('email', None)

    def validate_password(self, value):
        password_validation.validate_password(value)
        return value

    def create(self, validated_data):
        validated_data['email'] = validated_data.get('email') or None
        validated_data.setdefault('name', validated_data['username'])
        user = CustomUser.objects.create_user(**validated_data)
        # When no email is provided, set it to None to avoid empty string issues
        if not user.email:
            user.email = None
            user.save(update_fields=['email'])

        create_user_inventory(user)
        return user


class CredentialResetSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    name = serializers.CharField(max_length=35, required=False)
    password = serializers.CharField(write_only=True, required=False, min_length=8)

    def validate_username(self, value):
        user = self.context['request'].user
        if CustomUser.objects.exclude(pk=user.pk).filter(username=value).exists():
            raise serializers.ValidationError('A user with that username already exists.')
        if changes_break_glass_username(user.username, value):
            raise serializers.ValidationError(BREAK_GLASS_RENAME_ERROR)
        return value

    def validate_password(self, value):
        user = self.context['request'].user
        if not user.has_usable_password():
            raise serializers.ValidationError('Password login is not available for single sign-on accounts.')
        password_validation.validate_password(value, user)
        return value

    def validate(self, attrs):
        # Otherwise the initial password would stay, and with it the reason for the reset.
        user = self.context['request'].user
        if user.require_reset and user.has_usable_password():
            if 'password' not in attrs:
                raise serializers.ValidationError({'password': 'A new password is required.'})  # nosec B105
            if user.check_password(attrs['password']):
                raise serializers.ValidationError({'password': 'The new password must not be the current one.'})  # nosec B105
        return attrs

    def save(self, **kwargs):
        user = self.context['request'].user
        user.username = self.validated_data['username']
        if 'name' in self.validated_data:
            user.name = self.validated_data['name']
        if 'password' in self.validated_data:
            user.set_password(self.validated_data['password'])
        user.require_reset = False
        update_fields = ['username', 'name', 'require_reset']
        if 'password' in self.validated_data:
            update_fields.append('password')
        user.save(update_fields=update_fields)
        return user


class InstanceSettingsSerializer(ChangedFieldsMixin, serializers.ModelSerializer):
    class Meta:
        model = InstanceSettings
        fields = ('allow_email_login', 'qr_codes_include_url', 'entry_history', 'history_keeps_names',
            'history_keeps_attachment_names')

    def update(self, instance, validated_data):
        from inventory.history import forget_attachment_names, forget_names

        kept_attachment_names = instance.history_keeps_attachment_names
        with transaction.atomic():
            instance = super().update(instance, validated_data)
            if not instance.history_keeps_names:
                forget_names()
            if kept_attachment_names and not instance.history_keeps_attachment_names:
                forget_attachment_names()
        return instance
