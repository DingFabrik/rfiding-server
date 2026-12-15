from django.contrib import admin
from django.utils.translation import gettext_lazy as _


def set_active(queryset, is_active):
    # save(), not update(): the audit log only records saves.
    for obj in queryset:
        obj.is_active = is_active
        obj.save(update_fields=["is_active", "updated"])


@admin.action(description=_("Mark selected items as active"))
def mark_active(modeladmin, request, queryset):
    set_active(queryset, True)


@admin.action(description=_("Mark selected items as inactive"))
def mark_inactive(modeladmin, request, queryset):
    set_active(queryset, False)
