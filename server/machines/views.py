from django.contrib.auth.mixins import PermissionRequiredMixin
from django.views.generic import (
    DetailView,
    RedirectView,
    CreateView,
    UpdateView,
    DeleteView,
    TemplateView,
    FormView,
)
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404
from django.db.models import F, Max, OuterRef, Q, Subquery
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from access_log.models import ACCESS_LOG_TYPES, AccessLog
from access_log.views import SubjectStatisticsView
from base.utils import get_int, get_int_list, parse_id
from base.views import BaseListView, PartialMixin, TitleMixin
from machines.esphome import bridge
from comments.forms import CommentForm
from comments.services import comments_for
from comments.views import CommentCreateView
from .availability import get_availability, get_usage_rows, weekday_name
from .models import Machine, MachineConnection, MachineRegistrationRequest, MachineTime
from .forms import MachineForm, MachineLinkForm, MachineTimeFormset
from people.models import Qualification, Person
from people.forms import BulkQualifyForm
from people.services import bulk_qualify
from .filters import MachineFilterSet
from .utils import public_machine_pages_enabled

MACHINE_SORT_CHOICES = (
    ("name", _("Name")),
    ("hostname", _("Hostname")),
    ("ip_address", _("IP-Address")),
    ("mac_address", _("MAC Address")),
    ("-updated", _("Last Modified")),
    ("-last_used", _("Last Used")),
)
MACHINE_SORT_CHOICES_KEYS = [choice[0] for choice in MACHINE_SORT_CHOICES]

class MachineListView(BaseListView):
    permission_required = "machines.view_machine"
    title = _("Machines")

    model = Machine
    # Latest successful access; a correlated subquery, so it only runs for the
    # machines on the current page.
    queryset = Machine.objects.only("name", "type", "state").annotate(
        last_used=Subquery(
            AccessLog.objects.filter(machine=OuterRef("pk"), type__in=ACCESS_LOG_TYPES)
            .order_by("-timestamp")
            .values("timestamp")[:1]
        )
    )
    template_name = "machine_list.html"
    context_object_name = "machines"
    sort_fields = MACHINE_SORT_CHOICES_KEYS
    filterset_class = MachineFilterSet

    def sort_queryset(self, queryset):
        if self.request.GET.get("sort") == "-last_used":
            # Never-used machines last on every database backend.
            return queryset.order_by(F("last_used").desc(nulls_last=True))
        return super().sort_queryset(queryset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["sort_choices"] = MACHINE_SORT_CHOICES
        return context


class MachinePublicDetailView(TitleMixin, DetailView):
    model = Machine
    template_name = "machine_public_detail.html"
    context_object_name = "machine"

    def get_queryset(self):
        return Machine.objects.select_related(
            "location__parent", "parent__location__parent"
        ).prefetch_related("times")

    def get_title(self):
        return self.object.name

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        machine = self.object
        now = timezone.localtime()
        if machine.needs_qualification:
            context["instructors"] = list(
                machine.qualified_people.filter(is_instructor=True, person__is_active=True)
                .select_related("person")
                .order_by("person__name")
            )
        else:
            context["instructors"] = None
        context["location"] = machine.location or (
            machine.parent.location if machine.parent else None
        )
        context["availability"] = get_availability(machine, now)
        context["usage_rows"] = get_usage_rows(machine, now)
        context["weekday"] = weekday_name(now)
        return context


def compartment_sort_key(compartment):
    """Numeric compartment IDs by value (2 before 10), then other IDs, then missing ones."""
    number = parse_id(compartment.compartment_id)
    if number is not None:
        return (0, number, "")
    return (1 if compartment.compartment_id else 2, 0, compartment.compartment_id or "")


class MachineDetailView(TitleMixin, PermissionRequiredMixin, DetailView):
    permission_required = "machines.view_machine"

    model = Machine
    template_name = "machine_detail.html"
    context_object_name = "machine"
    queryset = Machine.objects.select_related("location", "parent__location")

    def dispatch(self, request, *args, **kwargs):
        if public_machine_pages_enabled() and (
            not request.user.is_authenticated
            or not request.user.has_perm("machines.view_machine")
            or request.GET.get("public", "false").lower() == "true"
        ):
            return MachinePublicDetailView.as_view()(request, *args, **kwargs)
        return super().dispatch(request, *args, **kwargs)

    def get_title(self):
        return self.object.name

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_edit"] = self.request.user.has_perm("machines.change_machine")
        context["can_delete"] = self.request.user.has_perm("machines.delete_machine")
        context["comment_form"] = CommentForm()
        context["comments"] = comments_for(self.object)
        try:
            access = AccessLog.objects.filter(machine=self.object).latest("timestamp")
            context["last_access"] = access.timestamp
        except AccessLog.DoesNotExist:
            context["last_access"] = None
        if self.object.needs_qualification:
            qualifications = (
                self.object.qualified_people.select_related("person")
                .select_related("instructed_by")
                .all()
            )
            qualifications_paginator = Paginator(
                qualifications, self.request.user.page_length
            )
            context["qualifications"] = qualifications_paginator.get_page(1)
            context["qualifications_count"] = qualifications_paginator.count
        if self.object.type == Machine.MachineType.SECONDARY:
            links = self.object.as_secondary_machine.select_related("primary_machine")
            context["links"] = [(link, link.primary_machine) for link in links]
        elif self.object.type == Machine.MachineType.PRIMARY:
            links = self.object.as_primary_machine.select_related("secondary_machine")
            context["links"] = [(link, link.secondary_machine) for link in links]
        if self.object.type == Machine.MachineType.LOCK_GROUP:
            compartments = self.object.children.annotate(
                last_opened=Max(
                    "accesslog__timestamp",
                    filter=Q(accesslog__type__in=ACCESS_LOG_TYPES),
                )
            )
            context["compartments"] = sorted(compartments, key=compartment_sort_key)
        return context


class MachineSettingsFormMixin:
    """Combined machine settings form: the machine form plus its active times formset."""

    template_name = "machine_form.html"
    form_class = MachineForm

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        form.fields["parent"].queryset = Machine.objects.filter(type="lock_group")
        return form

    def get_formset(self):
        queryset = self.object.times.all() if self.object else MachineTime.objects.none()
        data = self.request.POST if self.request.method == "POST" else None
        return MachineTimeFormset(prefix="times", data=data, queryset=queryset)

    def get_sections(self, form, formset):
        sections = []
        for key, label, icon, fields in MachineForm.SECTIONS:
            has_errors = any(form[field].errors for field in fields)
            if key == "schedule" and formset.is_bound:
                has_errors = has_errors or not formset.is_valid()
            sections.append(
                {"key": key, "label": label, "icon": icon, "has_errors": has_errors}
            )
        return sections

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        formset = kwargs.get("formset") or self.get_formset()
        sections = self.get_sections(context["form"], formset)
        context["formset"] = formset
        context["sections"] = sections
        context["active_section"] = next(
            (section["key"] for section in sections if section["has_errors"]),
            "general",
        )
        return context

    def post(self, request, *args, **kwargs):
        self.object = self.get_object() if "pk" in kwargs else None
        form = self.get_form()
        formset = self.get_formset()
        # Validate both, so errors from every section are shown at once.
        if all([form.is_valid(), formset.is_valid()]):
            return self.form_valid(form, formset)
        return self.render_to_response(self.get_context_data(form=form, formset=formset))

    def form_valid(self, form, formset):
        response = super().form_valid(form)
        for instance in formset.save(commit=False):
            instance.machine = self.object
            instance.save()
        for instance in formset.deleted_objects:
            instance.delete()
        return response


def next_compartment_id(locker):
    """Suggests the compartment ID following the highest numeric one of the locker."""
    ids = (parse_id(c) for c in locker.children.values_list("compartment_id", flat=True))
    numeric_ids = [compartment_id for compartment_id in ids if compartment_id is not None]
    return str(max(numeric_ids, default=0) + 1)


class MachineCreateView(
    TitleMixin, PermissionRequiredMixin, MachineSettingsFormMixin, CreateView
):
    permission_required = "machines.add_machine"

    def get_title(self):
        return _("Create Machine")

    model = Machine

    def get_initial(self):
        initial = super().get_initial()
        # Gone if another admin handled it already: then start with an empty form.
        request = MachineRegistrationRequest.objects.filter(
            pk=get_int(self.request.GET, "request")
        ).first()
        if request is not None:
            initial["mac_address"] = request.mac_address
            initial["ip_address"] = request.ip_address
            initial["hostname"] = request.hostname
        locker = self.get_locker()
        if locker is not None:
            initial["type"] = Machine.MachineType.COMPARTMENT
            initial["parent"] = locker
            initial["compartment_id"] = next_compartment_id(locker)
        return initial

    def get_locker(self):
        """The locker a new compartment is added to, passed as ?parent=<pk>."""
        parent = get_int(self.request.GET, "parent")
        if parent is None:
            return None
        return Machine.objects.filter(
            pk=parent, type=Machine.MachineType.LOCK_GROUP
        ).first()

    def form_valid(self, form, formset):
        MachineRegistrationRequest.objects.filter(
            mac_address=form.cleaned_data["mac_address"]
        ).delete()
        return super().form_valid(form, formset)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if "request" not in self.request.GET and self.get_locker() is None:
            context["registration_requests"] = MachineRegistrationRequest.objects.all()
        return context


class MachineUpdateView(
    TitleMixin, PermissionRequiredMixin, MachineSettingsFormMixin, UpdateView
):
    permission_required = "machines.change_machine"

    def get_title(self):
        return _(f"Edit {self.object.name}")

    model = Machine
    context_object_name = "machine"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_delete"] = self.request.user.has_perm("machines.delete_machine")
        return context


class MachineConfigureView(PermissionRequiredMixin, RedirectView):
    """The configure page was merged into the edit form."""

    permission_required = "machines.change_machine"

    def get_redirect_url(self, *args, **kwargs):
        return reverse("machines:update", kwargs={"pk": kwargs["pk"]}) + "#schedule"


class MachineDeleteView(TitleMixin, PermissionRequiredMixin, DeleteView):
    permission_required = "machines.delete_machine"

    model = Machine
    template_name = "delete_confirm.html"
    success_url = reverse_lazy("machines:list")

    def get_title(self):
        return _(f"Delete {self.object.name}")

class MachinePopoverView(PermissionRequiredMixin, TemplateView):
    permission_required = "machines.view_machine"
    template_name = "machine_popover.html"
    model = Machine
    
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["object"] = get_object_or_404(
            Machine.objects.select_related("location"),
            pk=get_int(self.request.GET, "machine_pk"),
        )
        try:
            context["last_access"] = AccessLog.objects.filter(machine=context["object"]).latest("timestamp")
        except AccessLog.DoesNotExist:
            context["last_access"] = None
        return context

class MachineStatusPartialView(PermissionRequiredMixin, DetailView):
    permission_required = "machines.view_machine"

    model = Machine
    template_name = "machine_status_partial.html"
    context_object_name = "machine"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        status = bridge.get_status(self.object.pk)
        context["status"] = status["state"]
        context["verified"] = status["verified"]
        context["compartments"] = status.get("compartments", [])
        context["machine_type"] = self.object.type
        return context


class MachineLogView(PartialMixin, PermissionRequiredMixin, DetailView):
    permission_required = ("machines.view_machine", "machines.view_machine_logs")

    model = Machine
    template_name = "machine_log_modal.html"
    context_object_name = "machine"

class MachineQualificationsListView(BaseListView):
    permission_required = "people.view_qualification"
    model = Qualification
    template_name = "machine_qualifications_list.html"

    object = None

    def get_object(self):
        if self.object is None:
            self.object = get_object_or_404(Machine, pk=self.kwargs["pk"])
        return self.object

    def get_title(self):
        return _(f"Qualifications for {self.get_object().name}")

    def get_queryset(self):
        queryset = (
            Qualification.objects.filter(machine=self.kwargs["pk"])
            .select_related("person", "instructed_by")
            .all()
        )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["machine"] = self.get_object()
        context["qualifications"] = context["page_obj"]
        return context


class MachineInstructorListView(BaseListView):
    permission_required = "people.view_qualification"
    model = Qualification
    template_name = "machine_instructor_list.html"
    context_object_name = "instructors"

    object = None

    def get_object(self):
        if self.object is None:
            self.object = get_object_or_404(Machine, pk=self.kwargs["pk"])
        return self.object

    def get_title(self):
        return _(f"Instructors for {self.get_object().name}")

    def get_queryset(self):
        queryset = (
            Qualification.objects.filter(machine=self.kwargs["pk"], is_instructor=True)
            .select_related("person")
            .all()
        )
        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["model"] = self.model
        context["machine"] = self.get_object()
        context["instructors"] = context["page_obj"]
        return context


class MachineStatisticsView(SubjectStatisticsView):
    permission_required = "machines.view_machine"

    model = Machine
    statistics_scope = "machine"


class QualifyMachineView(TitleMixin, PartialMixin, PermissionRequiredMixin, FormView):
    permission_required = "people.qualify_person"

    template_name = "qualify_bulk.html"
    form_class = BulkQualifyForm
    full_base_template = "base_slim.html"
    partial_base_template = "partial_base_modal.html"

    object = None

    def get_object(self):
        if self.object is None:
            # Only machines that people can be qualified for - lockers and
            # machines without `needs_qualification` have no qualifications.
            self.object = get_object_or_404(
                Machine.objects.filter(needs_qualification=True).exclude(
                    type=Machine.MachineType.LOCK_GROUP
                ),
                pk=self.kwargs["pk"],
            )
        return self.object

    def get_title(self):
        return _(f"Qualify for {self.get_object().name}")

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["machine"] = self.get_object()
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["machine"] = self.get_object()
        if self.request.method == "POST":
            context["selected_people"] = Person.objects.filter(
                pk__in=get_int_list(self.request.POST, "person_ids")
            )
        return context

    def form_valid(self, form):
        people = Person.objects.filter(
            pk__in=get_int_list(self.request.POST, "person_ids"), is_active=True
        )
        if not people:
            form.add_error(None, _("Select at least one person."))
            return self.form_invalid(form)
        bulk_qualify(machine=self.get_object(), people=people, **form.cleaned_data)
        return super().form_valid(form)

    def get_success_url(self):
        return reverse_lazy("machines:detail", kwargs={"pk": self.kwargs["pk"]})

class MachineRegistrationRequestDeleteView(
    TitleMixin, PermissionRequiredMixin, DeleteView
):
    permission_required = "machines.delete_machineregistrationrequest"

    model = MachineRegistrationRequest
    template_name = "delete_confirm.html"
    success_url = reverse_lazy("machines:create")

    def get_title(self):
        return _(f"Delete {self.object.mac_address}")

class MachineCommentCreateView(CommentCreateView):
    permission_required = "machines.comment_machine"
    content_model = Machine

class MachineLinkMixin(TitleMixin, PartialMixin, PermissionRequiredMixin):
    permission_required = "machines.change_machine"

    model = MachineConnection
    full_base_template = "base_slim.html"
    partial_base_template = "partial_base_modal.html"

    def get_object(self, queryset=None):
        return get_object_or_404(
            MachineConnection.objects.select_related("primary_machine", "secondary_machine"),
            secondary_machine=self.kwargs["pk"],
            pk=self.kwargs["link"],
        )

    def get_success_url(self):
        return reverse("machines:detail", kwargs={"pk": self.kwargs["pk"]})


class MachineLinkCreateView(MachineLinkMixin, CreateView):
    form_class = MachineLinkForm
    template_name = "machine_link_form.html"

    def get_title(self):
        return _("Link Machine")

    def get_form_kwargs(self):
        secondary = get_object_or_404(
            Machine, pk=self.kwargs["pk"], type=Machine.MachineType.SECONDARY
        )
        return {**super().get_form_kwargs(), "instance": MachineConnection(secondary_machine=secondary)}


class MachineLinkUpdateView(MachineLinkMixin, UpdateView):
    form_class = MachineLinkForm
    template_name = "machine_link_form.html"

    def get_title(self):
        return _("Edit Link")


class MachineLinkDeleteView(MachineLinkMixin, DeleteView):
    template_name = "machine_link_confirm_delete.html"

    def get_title(self):
        return _("Remove Link")
