from copy import copy

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from .models import Token, TokenType, UnknownToken, BlacklistedToken


class TokenTypeSerializer(serializers.ModelSerializer):
    class Meta:
        model = TokenType
        fields = "__all__"


class TokenSerializer(serializers.ModelSerializer):
    class Meta:
        model = Token
        fields = "__all__"
        read_only_fields = ["archived"]

    def validate_serial(self, value):
        # DRF skips the active-serial constraint: `archived` is read-only here.
        token = copy(self.instance) if self.instance else Token()
        token.serial = value.lower()
        try:
            token.validate_constraints()
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.messages) from None
        return token.serial

    def validate_person(self, value):
        token = copy(self.instance) if self.instance else Token()
        token.person = value
        try:
            token.validate_person()
        except DjangoValidationError as e:
            raise serializers.ValidationError(e.messages) from None
        return value


class UnknownTokenSerializer(serializers.ModelSerializer):
    class Meta:
        model = UnknownToken
        fields = ["id", "serial", "machine", "created", "updated"]
        read_only_fields = fields


class BlacklistedTokenSerializer(serializers.ModelSerializer):
    class Meta:
        model = BlacklistedToken
        fields = "__all__"

    def validate_serial(self, value):
        # Saved in lower case; DRF's own unique check compares the serial as sent.
        value = value.lower()
        if BlacklistedToken.objects.filter(serial=value).exists():
            raise serializers.ValidationError(_("This serial is already blacklisted."))
        return value
