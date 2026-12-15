from django.utils.translation import gettext_lazy as _
from rest_framework import serializers

from .models import Person, Qualification


class PersonSerializer(serializers.ModelSerializer):
    detail_key_valid = serializers.BooleanField(read_only=True)

    class Meta:
        model = Person
        # The detail key and login code are the person's self-service credentials:
        # whoever holds them can open the person's public detail page.
        exclude = ["detail_key", "login_code_hash", "login_code_issued_at", "login_code_attempts"]
        # slack_conversation_id is managed by the Slack integration, not by users.
        read_only_fields = ["detail_key_expires_at", "slack_conversation_id"]

    # System maintainers can unlock every machine in maintenance mode, so like in
    # the dashboard (where only Django admin exposes it) only superusers may set it.
    SUPERUSER_ONLY_FIELDS = ["is_system_maintainer"]

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        if request is None or not request.user.is_superuser:
            for name in self.SUPERUSER_ONLY_FIELDS:
                fields[name].read_only = True
        return fields

    def validate_email(self, value):
        # The model rule ignores case; DRF's own unique check doesn't.
        others = Person.objects.filter(email__iexact=value)
        if self.instance is not None:
            others = others.exclude(pk=self.instance.pk)
        if value and others.exists():
            raise serializers.ValidationError(_("A person with this e-mail address already exists."))
        return value


class QualificationSerializer(serializers.ModelSerializer):
    expires_soon = serializers.BooleanField(read_only=True)

    class Meta:
        model = Qualification
        fields = "__all__"
        read_only_fields = ["last_used", "expires_at", "expired"]

    # Appointing instructors and maintainers needs more than `qualify_person`.
    INSTRUCTOR_FIELDS = ["is_instructor", "is_maintainer"]

    def get_fields(self):
        fields = super().get_fields()
        request = self.context.get("request")
        if request is None or not request.user.has_perm("people.change_instructor"):
            for name in self.INSTRUCTOR_FIELDS:
                fields[name].read_only = True
        # Like the dashboard form: an existing qualification can't be moved.
        if isinstance(self.instance, Qualification):
            fields["person"].read_only = True
            fields["machine"].read_only = True
        return fields
