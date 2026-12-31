import logging
from typing import Any
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.db.models import F
from django.db.models.base import Model as Model
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect
from django.views.generic import (
    DetailView,
    CreateView,
    UpdateView,
    DeleteView,
    TemplateView,
    FormView,
    View,
)
from django.urls import reverse_lazy
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils import translation
from django.utils.translation import gettext_lazy as _

from access_log.models import ACCESS_LOG_TYPES, LOG_TYPE_UNSUCCESSFUL, AccessLog
from access_log.views import SubjectStatisticsView
from base.utils import get_int, get_int_list
from base.views import BaseToggleActiveView, BaseListView, PartialMixin, TitleMixin
from comments.views import CommentCreateView
from comments.forms import CommentForm
from comments.services import comments_for
from machines.models import Machine
from .models import Person, Qualification
from .conf import PERSON_LOGIN_CODE_VALID_MINUTES, SELF_SERVICE_ACCESS_LOG_COUNT
from .forms import (
    PersonForm,
    QualifyPersonForm,
    BulkQualifyForm,
    SelfServiceCodeForm,
    SelfServiceLoginForm,
)
from .self_service import (
    PENDING_LOGIN_SESSION_KEY,
    build_qualification_rows,
    disable_token,
    find_person,
    get_logged_in_person,
    get_open_machines,
    login_person,
    logout_person,
    self_service_enabled,
    send_login_code,
)
from .services import bulk_qualify, instructing_qualifications
from .filters import PersonFilterSet

logger = logging.getLogger(__name__)


PEOPLE_SORT_CHOICES = (
    ("member_id", _("Member ID")),
    ("name", _("Name")),
    ("email", _("E-Email")),
    ("-updated", _("Last Modified")),
    ("-created", _("Created")),
)

PEOPLE_SORT_CHOICES_KEYS = [choice[0] for choice in PEOPLE_SORT_CHOICES]


class PersonListView(BaseListView):
    permission_required = "people.view_person"

    model = Person
    queryset = Person.objects.values("pk", "name", "is_active", "member_id")
    template_name = "person_list.html"
    context_object_name = "people"
    sort_fields = PEOPLE_SORT_CHOICES_KEYS
    filterset_class = PersonFilterSet

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["sort_choices"] = PEOPLE_SORT_CHOICES
        return context


class PersonDetailView(TitleMixin, PermissionRequiredMixin, DetailView):
    permission_required = "people.view_person"

    model = Person
    template_name = "person_detail.html"
    context_object_name = "person"

    def get_title(self):
        return self.object.name

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_edit"] = self.request.user.has_perm("people.change_person")
        context["can_delete"] = self.request.user.has_perm("people.delete_person")
        context["comment_form"] = CommentForm()
        context["comments"] = comments_for(self.object)
        # Archived tokens last, the most recently archived of them first.
        context["tokens"] = list(
            self.object.token_set.select_related("type").order_by(
                F("archived").desc(nulls_first=True), "serial"
            )
        )
        qualifications = (
            self.object.qualifications.select_related("machine")
            .select_related("instructed_by")
            .all()
        )
        qualifications_paginator = Paginator(
            qualifications, self.request.user.page_length
        )
        context["qualifications"] = qualifications_paginator.get_page(1)
        return context


class PersonStatisticsView(SubjectStatisticsView):
    permission_required = ("people.view_person", "access_log.view_accesslog")

    model = Person
    statistics_scope = "person"


class SelfServiceEnabledMixin:
    def dispatch(self, request, *args, **kwargs):
        if not self_service_enabled():
            raise Http404
        return super().dispatch(request, *args, **kwargs)


class PersonPublicDetailView(SelfServiceEnabledMixin, View):
    """The link from the sign-in e-mail: signs the person in and shows their page."""

    def get(self, request, *args, **kwargs):
        person = get_object_or_404(Person, detail_key=self.kwargs["key"], is_active=True)
        if not person.detail_key_valid:
            raise PermissionDenied(_("This link has expired."))
        login_person(request, person)
        return redirect("people:me")


class SelfServiceMixin(SelfServiceEnabledMixin, TitleMixin):
    def dispatch(self, request, *args, **kwargs):
        self.person = get_logged_in_person(request)
        return super().dispatch(request, *args, **kwargs)


class SelfServiceLoginView(SelfServiceMixin, FormView):
    title = _("Sign in")
    template_name = "self_service_login.html"
    form_class = SelfServiceLoginForm

    def get(self, request, *args, **kwargs):
        if self.person is not None:
            return redirect("people:me")
        return super().get(request, *args, **kwargs)

    def form_valid(self, form):
        person = find_person(form.cleaned_data)
        # Same response whether or not the details are known, so this can't be
        # used to find out who is a member.
        if person is not None and person.email and person.can_send_login_code:
            try:
                send_login_code(self.request, person)
            except Exception:
                logger.exception("Failed to send login code to %s", person)
        self.request.session[PENDING_LOGIN_SESSION_KEY] = form.cleaned_data
        return redirect("people:me-verify")


class SelfServiceVerifyView(SelfServiceMixin, FormView):
    title = _("Enter code")
    template_name = "self_service_verify.html"
    form_class = SelfServiceCodeForm

    def dispatch(self, request, *args, **kwargs):
        self.login = request.session.get(PENDING_LOGIN_SESSION_KEY)
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        if not self.login:
            return redirect("people:me-login")
        return super().get(request, *args, **kwargs)

    def post(self, request, *args, **kwargs):
        if not self.login:
            return redirect("people:me-login")
        return super().post(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["login"] = self.login
        context["valid_minutes"] = PERSON_LOGIN_CODE_VALID_MINUTES
        return context

    def form_valid(self, form):
        person = find_person(self.login)
        if person is None or not person.check_login_code(form.cleaned_data["code"]):
            form.add_error(
                "code",
                _("This code is wrong or has expired. Check the e-mail or request a new code."),
            )
            return self.form_invalid(form)
        login_person(self.request, person)
        return redirect("people:me")


class SelfServiceLogoutView(SelfServiceEnabledMixin, View):
    def post(self, request, *args, **kwargs):
        person = get_logged_in_person(request)
        if person is not None:
            # Also invalidate the e-mailed link, so it can't sign in again.
            person.expire_detail_key()
        logout_person(request)
        return redirect("people:me-login")


class MyQualificationsView(SelfServiceMixin, TemplateView):
    template_name = "self_service_qualifications.html"

    def get(self, request, *args, **kwargs):
        if self.person is None:
            return redirect("people:me-login")
        # Show the page in the person's language rather than the site default.
        translation.activate(self.person.language)
        return super().get(request, *args, **kwargs)

    def get_title(self):
        return self.person.name

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["person"] = self.person
        context["rows"] = build_qualification_rows(self.person)
        context["open_machines"] = get_open_machines()
        context["tokens"] = self.person.token_set.filter(
            archived=None
        ).select_related("type")
        context["access_logs"] = AccessLog.objects.select_related("machine", "token__type").filter(
            token__person=self.person,
            type__in=(*ACCESS_LOG_TYPES, LOG_TYPE_UNSUCCESSFUL),
        )[:SELF_SERVICE_ACCESS_LOG_COUNT]
        return context


class SelfServiceDisableTokenView(SelfServiceMixin, View):
    def post(self, request, *args, **kwargs):
        if self.person is None:
            return redirect("people:me-login")
        token = get_object_or_404(
            self.person.token_set.filter(archived=None), pk=self.kwargs["pk"]
        )
        if token.is_active:
            disable_token(request, self.person, token)
        return redirect("people:me")


class PersonCreateView(TitleMixin, PermissionRequiredMixin, CreateView):
    title = _("Create Person")
    permission_required = "people.add_person"

    model = Person
    template_name = "base_form.html"
    form_class = PersonForm


class PersonUpdateView(TitleMixin, PermissionRequiredMixin, UpdateView):
    permission_required = "people.change_person"

    model = Person
    template_name = "base_form.html"
    form_class = PersonForm
    context_object_name = "person"

    def get_title(self):
        return _(f"Edit {self.object.name}")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_delete"] = self.request.user.has_perm("people.delete_person")
        return context


class PersonDeleteView(TitleMixin, PermissionRequiredMixin, DeleteView):
    permission_required = "people.delete_person"

    model = Person
    template_name = "delete_confirm.html"
    success_url = reverse_lazy("people:list")

    def get_title(self):
        return _(f"Delete {self.object.name}")


class PersonToggleActiveView(BaseToggleActiveView):
    permission_required = "people.change_person"
    model = Person


class QualifyPersonView(TitleMixin, PartialMixin, PermissionRequiredMixin, FormView):
    permission_required = "people.qualify_person"

    template_name = "qualify_bulk.html"
    form_class = BulkQualifyForm
    full_base_template = "base_slim.html"
    partial_base_template = "partial_base_modal.html"

    object = None

    def get_object(self):
        if self.object is None:
            self.object = get_object_or_404(Person, pk=self.kwargs["pk"])
        return self.object

    def get_title(self):
        return _(f"Qualify {self.get_object().name}")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context["person"] = self.get_object()
        if self.request.method == "POST":
            context["selected_machines"] = Machine.objects.filter(
                pk__in=get_int_list(self.request.POST, "machine_ids")
            )
        return context

    def form_valid(self, form):
        if not self.get_object().is_active:
            form.add_error(None, _("Inactive people cannot be qualified."))
            return self.form_invalid(form)
        machines = Machine.objects.filter(
            pk__in=get_int_list(self.request.POST, "machine_ids"),
            needs_qualification=True,
            state=Machine.MachineStatus.ACTIVE,
        ).exclude(type=Machine.MachineType.LOCK_GROUP)
        if not machines:
            form.add_error(None, _("Select at least one machine."))
            return self.form_invalid(form)
        # The form only offers people who are qualified for one of the machines.
        instructed_by = form.cleaned_data.get("instructed_by")
        if (
            instructed_by is not None
            and not instructing_qualifications()
            .filter(person=instructed_by, machine__in=machines)
            .exists()
        ):
            form.add_error(
                "instructed_by",
                _("This person is not qualified for any of the selected machines."),
            )
            return self.form_invalid(form)
        bulk_qualify(person=self.get_object(), machines=machines, **form.cleaned_data)
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy("people:detail", kwargs={"pk": self.kwargs["pk"]})


class RevokeQualificationPersonView(
    TitleMixin, PartialMixin, PermissionRequiredMixin, DeleteView
):
    permission_required = "people.qualify_person"

    model = Qualification
    full_base_template = "base_slim.html"
    partial_base_template = "partial_base_modal.html"
    template_name = "revoke_qualification_confirm.html"

    def get_title(self):
        return _(f"Revoke Qualification for {self.object.person.name}")

    def get_object(self, queryset=None):
        return get_object_or_404(
            self.model, person=self.kwargs["pk"], pk=self.kwargs["qualification"]
        )

    def get_success_url(self):
        next_url = self.request.GET.get("next")
        if next_url and url_has_allowed_host_and_scheme(
            next_url,
            allowed_hosts={self.request.get_host()},
            require_https=self.request.is_secure(),
        ):
            return next_url
        return reverse_lazy("people:detail", kwargs={"pk": self.kwargs["pk"]})


class EditQualificationPersonView(TitleMixin, PartialMixin, PermissionRequiredMixin, UpdateView):
    permission_required = "people.qualify_person"

    model = Qualification
    form_class = QualifyPersonForm
    template_name = "qualify_person.html"
    full_base_template = "base_slim.html"
    partial_base_template = "partial_base_modal.html"

    person = None

    def get_person(self):
        if self.person is None:
            self.person = get_object_or_404(Person, pk=self.kwargs["pk"])
        return self.person

    def get_title(self):
        return _(f"Edit Qualification for {self.get_person().name}")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_object(self, queryset=None):
        return get_object_or_404(
            self.model, person=self.kwargs["pk"], pk=self.kwargs["qualification"]
        )

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context["person"] = self.get_person()
        context["machine"] = context["form"].instance.machine
        return context

    def get_success_url(self):
        return reverse_lazy("people:detail", kwargs={"pk": self.kwargs["pk"]})


class PersonQualificationsListView(BaseListView):
    permission_required = "people.view_qualification"
    model = Qualification
    template_name = "person_qualifications_list.html"

    object = None

    def get_object(self):
        if self.object is None:
            self.object = get_object_or_404(Person, pk=self.kwargs["pk"])
        return self.object

    def get_title(self):
        return _(f"Qualifications for {self.get_object().name}")

    def get_queryset(self):
        queryset = (
            Qualification.objects.filter(person=self.kwargs["pk"])
            .select_related("machine", "instructed_by")
            .all()
        )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["person"] = self.get_object()
        context["qualifications"] = context["page_obj"]
        return context

class PersonPopoverView(PermissionRequiredMixin, TemplateView):
    permission_required = "people.view_person"
    template_name = "person_popover.html"
    model = Person

    def get_context_data(self, **kwargs: Any) -> dict[str, Any]:
        context = super().get_context_data(**kwargs)
        context["object"] = get_object_or_404(Person, pk=get_int(self.request.GET, "person_pk"))
        return context
    
class PersonCommentCreateView(CommentCreateView):
    permission_required = "people.comment_person"
    content_model = Person