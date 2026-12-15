from django.contrib import admin
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from .models import Person, Qualification
from base.admin import mark_active, mark_inactive
from .conf import PERSON_ENABLE_SLACK_EMAIL, PERSON_ENABLE_EMAIL


@admin.action(description=_("Generate a new self-service detail page key"))
def generate_detail_key(modeladmin, request, queryset):
    for person in queryset:
        person.generate_detail_key()


class PersonAdmin(admin.ModelAdmin):
    list_display = ("member_id", "name", "email", "is_system_maintainer", "is_active")
    search_fields = ("name", "email")
    list_filter = ("is_active", "language", "is_system_maintainer")
    readonly_fields = ("detail_key", "detail_key_expires_at")

    actions = [mark_active, mark_inactive, generate_detail_key]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.exclude = []
        if not PERSON_ENABLE_SLACK_EMAIL:
            self.exclude.append("slack_email")
            self.exclude.append("slack_conversation_id")
        if not PERSON_ENABLE_EMAIL:
            self.exclude.append("email")

@admin.action(description=_("Mark selected qualifications as expired"))
def mark_expired(modeladmin, request, queryset):
    now = timezone.now()
    # save(), not update(): the audit log only records saves.
    for qualification in queryset:
        qualification.expired = now
        qualification.expires_at = now
        qualification.save(update_fields=["expired", "expires_at", "updated"])
    
@admin.action(description=_("Mark selected qualifications as unexpired"))
def mark_unexpired(modeladmin, request, queryset):
    now = timezone.now()
    for qualification in queryset.select_related("machine"):
        # A fresh period from today: from the old dates, the next
        # expire_qualifications run would expire it again.
        qualification.expired = None
        qualification.last_used = now
        qualification.expires_at = qualification.compute_expires_at()
        qualification.notified_at = None
        qualification.save(
            update_fields=["expired", "last_used", "expires_at", "notified_at", "updated"]
        )

class ExpiredListFilter(admin.SimpleListFilter):
    title = _("Qualification Expired")
    parameter_name = "expired"

    def lookups(self, request, model_admin):
        return [
            ("yes", _("Yes")),
            ("no", _("No")),
        ]

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(expired__isnull=False)
        if self.value() == "no":
            return queryset.filter(expired__isnull=True)


class QualificationAdmin(admin.ModelAdmin):
    search_fields = ("person__name", "machine__name", "machine__hostname")
    list_display = ("person", "machine", "permission_level", "is_instructor", "is_maintainer", "last_used", "expired")
    list_filter = (ExpiredListFilter, "permission_level", "is_instructor", "is_maintainer")
    
    list_select_related = ("person", "machine")
    actions = [mark_expired, mark_unexpired]

admin.site.register(Person, PersonAdmin)
admin.site.register(Qualification, QualificationAdmin)
