import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.translation import gettext_lazy as _
from django.utils.translation import gettext
from django.urls import reverse
from auditlog.registry import auditlog
from django.contrib.contenttypes.fields import GenericRelation

from base.models import TimestampedModel

from machines.models import Machine, PERMISSION_LEVELS
from .conf import (
    PERSON_DEFAULT_LANGUAGE,
    PERSON_DETAIL_KEY_VALID_HOURS,
    PERSON_LOGIN_CODE_MAX_ATTEMPTS,
    PERSON_LOGIN_CODE_RESEND_SECONDS,
    PERSON_LOGIN_CODE_VALID_MINUTES,
)

QUALIFICATION_EXPIRY_WARNING_DAYS = getattr(
    settings, "QUALIFICATION_EXPIRY_WARNING_DAYS", 7
)

class Person(TimestampedModel):
    name = models.CharField(max_length=100, verbose_name=_("Name"))
    email = models.EmailField(unique=True, null=True, verbose_name=_("E-Mail address"))
    slack_email = models.CharField(max_length=100, unique=True, verbose_name=_("Slack e-mail"),
                                    null=True, blank=True,
                                    help_text=_("Slack account e-mail for sending notifications."))
    slack_conversation_id = models.CharField(max_length=100, unique=True, verbose_name=_("Slack conversation ID"),
                                             null=True, blank=True)
    language = models.CharField(
        _("Language"), max_length=10, default=PERSON_DEFAULT_LANGUAGE, choices=settings.LANGUAGES,
        help_text=_("Preferred language for notifications and emails.")
    )
    notes = models.TextField(null=True, blank=True, verbose_name=_("Notes"))
    member_id = models.IntegerField(
        null=True, blank=True, unique=True, verbose_name=_("Member ID")
    )
    is_active = models.BooleanField(default=True, verbose_name=_("Is Active"))
    is_system_maintainer = models.BooleanField(
        default=False,
        help_text=_(
            "System maintainers have access to all machines in maintenance mode."
        ),
        verbose_name=_("Is System Maintainer"),
    )
    
    detail_key = models.CharField(
        max_length=64,
        null=True,
        blank=True,
        unique=True,
        verbose_name=_("Detail Key"),
        help_text=_(
            "Random key granting access to this person's self-service detail page. "
            "Valid until Detail Key Expires At."
        ),
    )
    detail_key_expires_at = models.DateTimeField(
        null=True, blank=True, verbose_name=_("Detail Key Expires At")
    )
    login_code_hash = models.CharField(
        max_length=128, null=True, blank=True, editable=False
    )
    login_code_issued_at = models.DateTimeField(null=True, blank=True, editable=False)
    login_code_attempts = models.PositiveSmallIntegerField(default=0, editable=False)

    comments = GenericRelation("comments.Comment")

    class Meta:
        verbose_name = _("Person")
        verbose_name_plural = _("People")
        ordering = ["member_id"]
        indexes = [
            models.Index(fields=["name"]),
        ]
        constraints = [
            # Sign-in matches emails ignoring case, so two of them may not differ only by case.
            models.UniqueConstraint(
                Lower("email"),
                name="unique_person_email_ignoring_case",
                violation_error_message=_("A person with this e-mail address already exists."),
            ),
        ]
        permissions = (
            ("change_instructor", _("Can manage instructors")),
            ("comment_person", _("Can comment on people")),
        )

    def get_absolute_url(self):
        return reverse("people:detail", kwargs={"pk": self.pk})

    def generate_detail_key(self):
        """Generate a new self-service detail page key, valid for PERSON_DETAIL_KEY_VALID_HOURS."""
        self.detail_key = secrets.token_urlsafe(32)
        self.detail_key_expires_at = timezone.now() + timedelta(
            hours=PERSON_DETAIL_KEY_VALID_HOURS
        )
        self.save(update_fields=["detail_key", "detail_key_expires_at"])
        return self.detail_key

    def _hash_login_code(self, code):
        # Bound to the detail key, so a code is only valid with the link it was sent with.
        return salted_hmac(
            "people.Person.login_code", f"{self.detail_key}:{code}"
        ).hexdigest()

    @property
    def can_send_login_code(self):
        return self.login_code_issued_at is None or (
            timezone.now() - self.login_code_issued_at
            >= timedelta(seconds=PERSON_LOGIN_CODE_RESEND_SECONDS)
        )

    def generate_login_code(self):
        """Generate a new detail key and a 6-digit login code, both valid for
        PERSON_LOGIN_CODE_VALID_MINUTES. Returns the plain code."""
        now = timezone.now()
        code = f"{secrets.randbelow(10**6):06d}"
        self.detail_key = secrets.token_urlsafe(32)
        self.detail_key_expires_at = now + timedelta(
            minutes=PERSON_LOGIN_CODE_VALID_MINUTES
        )
        self.login_code_hash = self._hash_login_code(code)
        self.login_code_issued_at = now
        self.login_code_attempts = 0
        self.save(
            update_fields=[
                "detail_key",
                "detail_key_expires_at",
                "login_code_hash",
                "login_code_issued_at",
                "login_code_attempts",
            ]
        )
        return code

    def check_login_code(self, code):
        """Whether `code` is the current, unexpired login code. A correct code is
        consumed; too many wrong attempts invalidate it.

        The attempt is counted in the database before comparing, so parallel
        requests can't exceed PERSON_LOGIN_CODE_MAX_ATTEMPTS."""
        people = Person.objects.filter(pk=self.pk, login_code_hash__isnull=False)
        if not people.filter(
            login_code_attempts__lt=PERSON_LOGIN_CODE_MAX_ATTEMPTS
        ).update(login_code_attempts=models.F("login_code_attempts") + 1):
            return False
        self.refresh_from_db(
            fields=[
                "detail_key",
                "detail_key_expires_at",
                "login_code_hash",
                "login_code_attempts",
            ]
        )
        if not self.login_code_hash or not self.detail_key_valid:
            return False
        if constant_time_compare(self._hash_login_code(code), self.login_code_hash):
            # Only one request can consume the code.
            consumed = people.filter(login_code_hash=self.login_code_hash).update(
                login_code_hash=None
            )
            self.login_code_hash = None
            return bool(consumed)
        if self.login_code_attempts >= PERSON_LOGIN_CODE_MAX_ATTEMPTS:
            people.update(login_code_hash=None)
            self.login_code_hash = None
        return False

    def expire_detail_key(self):
        self.detail_key_expires_at = timezone.now()
        self.login_code_hash = None
        self.save(update_fields=["detail_key_expires_at", "login_code_hash"])

    def get_detail_url(self):
        return reverse("people:public-detail", kwargs={"key": self.detail_key})

    @property
    def detail_key_valid(self):
        return (
            bool(self.detail_key)
            and self.detail_key_expires_at is not None
            and self.detail_key_expires_at > timezone.now()
        )

    def __str__(self):
        if self.member_id is None:
            return f"{self.name}"
        return f"{self.name} (#{self.member_id})"


class Qualification(TimestampedModel):
    person = models.ForeignKey(
        Person,
        on_delete=models.CASCADE,
        related_name="qualifications",
        verbose_name=_("Person"),
    )
    machine = models.ForeignKey(
        Machine,
        on_delete=models.CASCADE,
        related_name="qualified_people",
        verbose_name=_("Machine"),
    )
    permission_level = models.CharField(
        max_length=20,
        choices=PERMISSION_LEVELS,
        default="if_space_open",
        verbose_name=_("Permission Level"),
    )
    comment = models.TextField(null=True, blank=True, verbose_name=_("Comment"))
    instructed_by = models.ForeignKey(
        Person,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="instructed_qualifications",
        verbose_name=_("Instructed By"),
    )

    is_instructor = models.BooleanField(
        default=False,
        help_text=_(
            "Give safety briefings and qualify other people on this machine."
        ),
        verbose_name=_("Is Instructor"),
    )
    is_maintainer = models.BooleanField(
        default=False,
        help_text=_(
            "Perform maintenance on this machine and activate it in maintenance state."
        ),
        verbose_name=_("Is Maintainer"),
    )

    last_used = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Last Used"),
        help_text=_("When this qualification was last used to access the machine."),
    )
    expires_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Expires At"),
        help_text=_(
            "When this qualification will expire if it is not used again. Empty if "
            "expiration is disabled for this machine."
        ),
    )
    expired = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Expired"),
        help_text=_("When this qualification expired."),
    )
    notified_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name=_("Notified At"),
        help_text=_(
            "When the person was last notified of the upcoming expiration. Clear to "
            "send a notification again."
        ),
    )

    def compute_expires_at(self):
        """Return when this qualification would expire if not used again, or None if disabled."""
        if self.last_used is None:
            days = self.machine.qualification_expiry_unused_days
            # `created` is only set on the first save - fall back to now so the
            # expiry can be computed before a new qualification is stored.
            base = self.created or timezone.now()
        else:
            days = self.machine.qualification_expiry_used_days
            base = self.last_used
        if not days:
            return None
        return base + timedelta(days=days)

    def save(self, *args, **kwargs):
        # Set the expiry right away instead of waiting for the next
        # `expire_qualifications` run, so it shows up as soon as it's created.
        if self._state.adding and self.expires_at is None and self.expired is None:
            self.expires_at = self.compute_expires_at()
        super().save(*args, **kwargs)

    def mark_used(self):
        self.last_used = timezone.now()
        self.expires_at = self.compute_expires_at()
        self.notified_at = None
        Qualification.objects.filter(pk=self.pk).update(
            last_used=self.last_used,
            expires_at=self.expires_at,
            notified_at=None,
        )

    def is_expired(self, now=None):
        """Expired, or past its expiry: `expired` is only set by the next expire_qualifications run."""
        if self.expired is not None:
            return True
        return self.expires_at is not None and self.expires_at <= (now or timezone.now())

    @property
    def expires_soon(self):
        if self.expires_at is None or self.is_expired():
            return False
        return self.expires_at <= timezone.now() + timedelta(
            days=QUALIFICATION_EXPIRY_WARNING_DAYS
        )

    def __str__(self):
        return gettext(f"{self.person} qualified on {self.machine}")

    class Meta:
        verbose_name = _("Qualification")
        verbose_name_plural = _("Qualifications")
        permissions = (("qualify_person", _("Can manage qualifications")),)
        ordering = ["machine", "person__name"]
        constraints = [
            models.UniqueConstraint(
                fields=["person", "machine"], name="unique_qualification_person_machine"
            ),
        ]


auditlog.register(
    Person,
    mask_fields=["email"],
    exclude_fields=[
        "created",
        "updated",
        "detail_key",
        "detail_key_expires_at",
        "login_code_hash",
        "login_code_issued_at",
        "login_code_attempts",
    ],
)
auditlog.register(Qualification, exclude_fields=["created", "updated"])
