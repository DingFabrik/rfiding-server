from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

LOG_TYPE_BOOTED = "booted"
LOG_TYPE_REGISTERED = "registered"
LOG_TYPE_ENABLED = "enabled"
LOG_TYPE_DISABLED = "disabled"
LOG_TYPE_OPENED = "opened"
LOG_TYPE_UNSUCCESSFUL = "unsuccessful"

# Someone successfully used a machine: enabled it, or opened a lock/compartment.
ACCESS_LOG_TYPES = (LOG_TYPE_ENABLED, LOG_TYPE_OPENED)

LOG_TYPES = (
    (LOG_TYPE_BOOTED, _("Booted")),
    (LOG_TYPE_REGISTERED, _("Registered")),
    (LOG_TYPE_ENABLED, _("Enabled")),
    (LOG_TYPE_OPENED, _("Opened")),
    (LOG_TYPE_DISABLED, _("Disabled")),
    (LOG_TYPE_UNSUCCESSFUL, _("Unsuccessful")),
)


class UnsuccessfulReason(models.TextChoices):
    UNKNOWN_TOKEN = "unknown_token", _("Unknown token")
    INACTIVE_TOKEN = "inactive_token", _("Inactive token")
    UNKNOWN_COMPARTMENT = "unknown_compartment", _("Unknown compartment")
    LOCK_GROUP = "lock_group", _("Machine is a lock group")
    SECONDARY = "secondary", _("Machine is a secondary machine")
    HOLIDAY = "holiday", _("Restricted on holidays")
    OUTSIDE_HOURS = "outside_hours", _("Outside of allowed times")
    NOT_QUALIFIED = "not_qualified", _("Not qualified")
    QUALIFICATION_BLOCKED = "qualification_blocked", _("Qualification blocked")
    QUALIFICATION_EXPIRED = "qualification_expired", _("Qualification expired")
    MAINTENANCE = "maintenance", _("Machine in maintenance")
    MACHINE_BLOCKED = "machine_blocked", _("Machine blocked")
    SPACE_CLOSED = "space_closed", _("Space is closed")
    TAG_TYPE_MISMATCH = "tag_type_mismatch", _("Tag type differs from the known one")
    INTERNAL_ERROR = "internal_error", _("Internal error")


class AccessLogQuerySet(models.QuerySet):
    def for_list(self):
        """Only load what the access log tables (cells/access_log_row.html) render."""
        return self.select_related("machine", "token", "user").only(
            "timestamp",
            "type",
            "unsuccessful_reason",
            "remote",
            "machine__name",
            "token__serial",
            "user__name",
            "user__email",
        )


class AccessLog(models.Model):
    objects = AccessLogQuerySet.as_manager()

    class Meta:
        verbose_name = _("Access Log")
        verbose_name_plural = _("Access Logs")
        ordering = ("-timestamp",)
        indexes = [
            models.Index(fields=["-timestamp"], name="accesslog_timestamp_idx"),
            # Latest/duplicate lookups per machine, the machine list's last_used.
            models.Index(
                fields=["machine", "type", "-timestamp"],
                name="accesslog_machine_type_ts_idx",
            ),
            models.Index(fields=["token", "-timestamp"], name="accesslog_token_ts_idx"),
        ]

    # When it happened, not when it was saved: logs are written by a Celery task
    # that can run much later, e.g. after retries.
    timestamp = models.DateTimeField(
        default=timezone.now, editable=False, verbose_name=_("Timestamp")
    )
    token = models.ForeignKey(
        "tokens.Token",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("Token"),
    )
    machine = models.ForeignKey(
        "machines.Machine", on_delete=models.CASCADE, verbose_name=_("Machine")
    )
    enabled_duration = models.DurationField(
        null=True,
        blank=True,
        verbose_name=_("Enabled Duration"),
        help_text=_("Duration the machine was enabled for this access. Only set for 'disabled' events."),
    )
    type = models.CharField(max_length=20, choices=LOG_TYPES, verbose_name=_("Type"))
    unsuccessful_reason = models.CharField(
        max_length=32,
        choices=UnsuccessfulReason.choices,
        null=True,
        blank=True,
        verbose_name=_("Reason"),
        help_text=_("Why access was denied. Only set for 'unsuccessful' events."),
    )
    remote = models.BooleanField(
        default=False,
        verbose_name=_("Remote"),
        help_text=_("Enabled through the web interface or the API instead of with a token."),
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name=_("User"),
        help_text=_("The user account that enabled the machine remotely."),
    )

    def __str__(self):
        return f"{self.timestamp} {self.token} {self.machine}"
