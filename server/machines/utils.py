from django.conf import settings
from django.utils.translation import gettext_lazy as _


def public_machine_pages_enabled():
    return getattr(settings, "ENABLE_PUBLIC_MACHINE_PAGES", True)


DAY_CHOICES = (
    ("0", _("Monday")),
    ("1", _("Tuesday")),
    ("2", _("Wednesday")),
    ("3", _("Thursday")),
    ("4", _("Friday")),
    ("5", _("Saturday")),
    ("6", _("Sunday")),
)
