from django import forms
from django.conf import settings
from django.db.models import Prefetch
from django.utils.translation import gettext_lazy as _

from base.utils import parse_id

from .models import Person, Qualification, PERMISSION_LEVELS
from .services import instructing_qualifications
from .conf import PERSON_ENABLE_SLACK_EMAIL, PERSON_ENABLE_EMAIL

def make_person_fields():
    fields = ["member_id", "name", "language", "notes", "is_active"]
    if PERSON_ENABLE_SLACK_EMAIL:
        fields.insert(1, "slack_email")
    if PERSON_ENABLE_EMAIL:
        fields.insert(1, "email")
    return fields
class PersonForm(forms.ModelForm):
    # Members' names and addresses must not end up in the browser's autofill,
    # where they'd be suggested on other forms, e.g. the login page.
    no_autocomplete_fields = ("name", "email", "slack_email")

    class Meta:
        model = Person
        fields = make_person_fields()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name in self.no_autocomplete_fields:
            if name in self.fields:
                self.fields[name].widget.attrs["autocomplete"] = "off"


class InstructorFieldsMixin:
    """Only users with `people.change_instructor` may appoint instructors and maintainers.

    Without it the fields are disabled, so submitted values are ignored and the
    stored (or default) value is kept.
    """

    instructor_fields = ("is_instructor", "is_maintainer")

    def restrict_instructor_fields(self, user):
        if user is None or not user.has_perm("people.change_instructor"):
            for field_name in self.instructor_fields:
                self.fields[field_name].disabled = True


class QualifyPersonForm(InstructorFieldsMixin, forms.ModelForm):
    class Meta:
        model = Qualification
        fields = [
            "machine",
            "person",
            "instructed_by",
            "permission_level",
            "is_instructor",
            "is_maintainer",
            "comment",
            "last_used",
            "expires_at",
            "expired",
            "notified_at",
        ]
        widgets = {
            "person": forms.HiddenInput(),
            "machine": forms.HiddenInput(),
            "comment": forms.Textarea(attrs={"rows": 4}),
        }

    read_only_expiration_fields = ("last_used", "expires_at", "expired")
    editable_expiration_fields = ("notified_at",)

    def __init__(self, *args, user=None, **kwargs):
        super(QualifyPersonForm, self).__init__(*args, **kwargs)
        self.restrict_instructor_fields(user)

        if self.instance.pk:
            # An existing qualification can't be moved to another person or
            # machine - disabled fields ignore submitted values.
            self.fields["person"].disabled = True
            self.fields["machine"].disabled = True

            instructors = list(
                self.instance.machine.instructors.select_related("person")
                .order_by("person__name")
                .values_list("person__pk", "person__name")
                .all()
            )
            # Keep the stored instructor selectable even if they are no longer
            # an instructor, otherwise saving would silently clear it.
            instructed_by = self.instance.instructed_by
            if instructed_by is not None and instructed_by.pk not in (
                pk for pk, _name in instructors
            ):
                instructors.append((instructed_by.pk, instructed_by.name))
            instructors.insert(0, ("", "---------"))
            self.fields["instructed_by"].choices = instructors
            self.fields["instructed_by"].widget.choices = instructors
            for field_name in self.read_only_expiration_fields:
                self.fields[field_name].disabled = True
        else:
            for field_name in (
                self.read_only_expiration_fields + self.editable_expiration_fields
            ):
                del self.fields[field_name]


class BulkQualifyForm(InstructorFieldsMixin, forms.Form):
    instructor_fields = (*InstructorFieldsMixin.instructor_fields, "promote_instructor")

    instructed_by = forms.ModelChoiceField(
        label=_("Instructed By"),
        queryset=Person.objects.filter(is_active=True),
        required=False,
        widget=forms.HiddenInput(),
    )
    promote_instructor = forms.BooleanField(
        label=_("Give this person the instructor role"),
        help_text=_(
            "Applies to the person selected as instructor, not to the new qualification."
        ),
        required=False,
    )
    permission_level = forms.ChoiceField(
        label=_("Permission Level"), choices=PERMISSION_LEVELS
    )
    is_instructor = forms.BooleanField(label=_("Is Instructor"), required=False)
    is_maintainer = forms.BooleanField(label=_("Is Maintainer"), required=False)
    comment = forms.CharField(
        label=_("Comment"), required=False, widget=forms.Textarea(attrs={"rows": 4})
    )

    def __init__(self, *args, machine=None, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.restrict_instructor_fields(user)
        if machine is not None:
            self.fields["instructed_by"].queryset = Person.objects.filter(
                pk__in=instructing_qualifications()
                .filter(machine=machine)
                .values("person")
            )

    def selected_instructor(self):
        """The submitted instructor, to show their name again after an error."""
        return (
            self.fields["instructed_by"]
            .queryset.filter(pk=parse_id(self["instructed_by"].value()))
            .prefetch_related(
                Prefetch("qualifications", queryset=instructing_qualifications())
            )
            .first()
        )


class SelfServiceLoginForm(forms.Form):
    email = forms.EmailField(label=_("E-Mail address"))
    member_id = forms.IntegerField(label=_("Member ID"))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        required = getattr(settings, "PERSON_LOGIN_FIELDS", "email")
        if required != "both":
            self.fields = {required: self.fields[required]}


class SelfServiceCodeForm(forms.Form):
    code = forms.RegexField(
        label=_("Code"),
        regex=r"^\s*\d{6}\s*$",
        error_messages={"invalid": _("Enter the 6-digit code from the e-mail.")},
    )

    def clean_code(self):
        return self.cleaned_data["code"].strip()
