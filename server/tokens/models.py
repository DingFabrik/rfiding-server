from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from base.models import TimestampedModel
from base.services import toggle_active
from django.utils.translation import gettext_lazy as _
from auditlog.registry import auditlog
from django.db.models.signals import post_save
from django.dispatch import receiver
from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync
import logging
from django.contrib.contenttypes.fields import GenericRelation

from machines.models import Machine
from people.models import Person

TOKEN_STATUS = (
    ("unknown", _("Unknown")),
    ("archived", _("Archived")),
    ("assigned", _("Assigned")),
)

logger = logging.getLogger(__name__)


class TokenType(TimestampedModel):
    name = models.CharField(max_length=100, verbose_name=_("Name"))
    label_prefix = models.CharField(max_length=10, blank=True, verbose_name=_("Label Prefix"))
    # A negative padding makes formatting the label fail.
    label_id_padding = models.IntegerField(
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(20)],
        verbose_name=_("Label ID Padding"),
    )
    description = models.TextField(null=True, blank=True, verbose_name=_("Description"))
    is_active = models.BooleanField(default=True, verbose_name=_("Is Active"))

    def __str__(self):
        return f"{self.name}"

    def format_label_id(self, label_id):
        if not label_id:
            return None
        return f"{self.label_prefix}{label_id:0{self.label_id_padding}d}"

    class Meta:
        verbose_name = _("Token Type")
        verbose_name_plural = _("Token Types")
        ordering = ["name"]


class Token(TimestampedModel):
    serial = models.CharField(max_length=20, db_index=True, verbose_name=_("Serial"))
    person = models.ForeignKey(Person, on_delete=models.CASCADE, verbose_name=_("Person"))
    purpose = models.CharField(max_length=100, verbose_name=_("Purpose"))
    type = models.ForeignKey(TokenType, on_delete=models.CASCADE, null=True, verbose_name=_("Type"))
    label_id = models.IntegerField(null=True, blank=True, verbose_name=_("Label ID"))
    # Reported by the reader, e.g. "mifare_classic". Learned on the first access check
    # that reports it; a tag reported as another type is refused. Clear it after
    # replacing a tag with one of another type that has the same UID.
    tag_type = models.CharField(
        max_length=30,
        blank=True,
        verbose_name=_("Tag Type"),
        help_text=_(
            "Set by the first access check. Tags of another type are refused; "
            "clear it when the tag is replaced."
        ),
    )
    notes = models.TextField(null=True, blank=True, verbose_name=_("Notes"))
    is_active = models.BooleanField(default=True, verbose_name=_("Is Active"))
    archived = models.DateTimeField(null=True, blank=True, verbose_name=_("Archived"))
    comments = GenericRelation("comments.Comment")

    def __str__(self):
        return f"{self.serial}"

    def get_absolute_url(self):
        return reverse("tokens:detail", kwargs={"pk": self.pk})

    def format_label(self):
        if self.type and self.label_id:
            return self.type.format_label_id(self.label_id)
        return self.label_id or self.purpose

    def archive(self):
        self.is_active = False
        self.archived = timezone.now()
        self.save()
        return self

    def toggle_active(self):
        return toggle_active(self)

    def clean(self):
        # Machines send serials in lower case; also runs before the form checks uniqueness.
        self.serial = self.serial.lower()
        self.validate_person()

    def validate_person(self):
        # Access logs only know the token, so its new person would see the accesses of
        # the previous one. `token__person` is the saved person, not the changed one.
        if self.pk and self.accesslog_set.exclude(token__person=self.person_id).exists():
            raise ValidationError({
                "person": _(
                    "This token has already been used, so its person can't be changed. "
                    "Archive it and create a new token with the same serial instead."
                )
            })

    def validate_constraints(self, exclude=None):
        # `archived` is never a form field, but it decides whether the serial must be unique.
        super().validate_constraints(exclude=set(exclude or ()) - {"archived"})

    def save(self, *args, **kwargs):
        self.serial = self.serial.lower()
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = _("Token")
        verbose_name_plural = _("Tokens")
        ordering = ["serial"]
        constraints = [
            # A NULL `archived` never collides in SQL, so unique_together can't do this.
            models.UniqueConstraint(
                fields=["serial"],
                condition=models.Q(archived__isnull=True),
                name="unique_active_token_serial",
                violation_error_message=_("An active token with this serial already exists."),
            ),
        ]


class UnknownToken(TimestampedModel):
    serial = models.CharField(max_length=20, blank=False, verbose_name=_("Serial"))
    machine = models.ForeignKey(Machine, on_delete=models.CASCADE, verbose_name=_("Machine"))

    def __str__(self):
        return f"{self.serial}"

    class Meta:
        verbose_name = _("Unknown Token")
        verbose_name_plural = _("Unknown Tokens")
        ordering = ["-created"]
        constraints = [
            # Lets get_or_create survive two checks of the same tag at once.
            models.UniqueConstraint(
                fields=["serial", "machine"], name="unique_unknown_token_per_machine"
            ),
        ]


class BlacklistedToken(TimestampedModel):
    serial = models.CharField(max_length=20, verbose_name=_("Serial"))

    def __str__(self):
        return f"{self.serial}"

    def save(self, *args, **kwargs):
        self.serial = self.serial.lower()
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = _("Blacklisted Token")
        verbose_name_plural = _("Blacklisted Tokens")
        ordering = ["serial"]
        constraints = [
            models.UniqueConstraint(fields=["serial"], name="unique_blacklisted_token_serial"),
        ]


channel_layer = get_channel_layer()


@receiver(post_save, sender=UnknownToken)
def signal_unknowntoken_saved(sender, instance, created, **kwargs):
    logger.info(
        "Unknown token used\nToken ID: %s\nMachine: %s",
        instance.serial,
        instance.machine,
    )
    if created:
        async_to_sync(channel_layer.group_send)(
            "unknown_tokens", {"type": "unknown_token_list_changed"}
        )


auditlog.register(Token, exclude_fields=["created", "updated"])
auditlog.register(TokenType, exclude_fields=["created", "updated"])
