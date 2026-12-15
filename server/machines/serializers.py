from datetime import timedelta

from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from .models import Machine, MachineTime, MachineRegistrationRequest, MachineControlKey
from .client_modules import (
    ACCESS_CONTROL_MODULES,
    STATUS_DISPLAY_MODULES,
    ACTOR_MODULES,
)


class MachineSerializer(serializers.ModelSerializer):
    class Meta:
        model = Machine
        fields = "__all__"
        extra_kwargs = {
            "encryption_key": {"write_only": True},
            "api_key": {"write_only": True},
        }

    def validate_parent(self, value):
        if value is not None and self.instance is not None and value.pk == self.instance.pk:
            raise serializers.ValidationError(_("A machine can't be its own parent."))
        return value


class MachineTimeSerializer(serializers.ModelSerializer):
    # The model field is text underneath: without this, "mon" is saved and breaks every read.
    weekdays = serializers.ListField(
        child=serializers.ChoiceField(choices=range(7)), allow_empty=False
    )

    class Meta:
        model = MachineTime
        fields = ["id", "machine", "weekdays", "start_time", "end_time"]

    def validate(self, attrs):
        start = attrs.get("start_time", getattr(self.instance, "start_time", None))
        end = attrs.get("end_time", getattr(self.instance, "end_time", None))
        if start is not None and end is not None and end <= start:
            raise serializers.ValidationError({"end_time": MachineTime.END_BEFORE_START_ERROR})
        return attrs


class MachineRegistrationRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = MachineRegistrationRequest
        fields = ["id", "mac_address", "hostname", "ip_address", "created"]
        read_only_fields = fields


class MachineControlKeySerializer(serializers.ModelSerializer):
    class Meta:
        model = MachineControlKey
        fields = ["key", "machine", "purpose", "last_used", "created"]
        read_only_fields = ["key", "last_used", "created"]


def duration_milliseconds(duration):
    return duration // timedelta(milliseconds=1)


class DurationMillisecondsField(serializers.Field):
    """Output only: the config is sent to machines, never read from them."""

    def to_representation(self, value):
        return duration_milliseconds(value)


class CompartmentConfigSerializer(serializers.Serializer):
    id = serializers.CharField(source="compartment_id")
    name = serializers.CharField()


class MachineConfigSerializer(serializers.Serializer):
    runtimer = DurationMillisecondsField(default=0)
    minPower = serializers.IntegerField(default=0, min_value=0)
    controlParameter = serializers.IntegerField(default=None)
    display_time_countdown = serializers.BooleanField(default=True)
    display_power_consumption = serializers.BooleanField(default=True)
    link_relays = serializers.BooleanField(default=False)

    accessControlModule = serializers.ChoiceField(
        choices=ACCESS_CONTROL_MODULES, default=0
    )
    accessControlModuleSettings = serializers.JSONField(default=dict, required=False)
    statusDisplayModule = serializers.ChoiceField(
        choices=STATUS_DISPLAY_MODULES, default=0
    )
    statusDisplayModuleSettings = serializers.JSONField(default=dict, required=False)
    actorModule = serializers.ChoiceField(choices=ACTOR_MODULES, default=0)
    actorModuleSettings = serializers.JSONField(default=dict, required=False)
    # Only sent to lockers.
    compartments = CompartmentConfigSerializer(many=True, required=False)
