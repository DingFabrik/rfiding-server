from django.views.generic import TemplateView, ListView, View
import platform
import django
from django.contrib.auth.mixins import LoginRequiredMixin, PermissionRequiredMixin
from auditlog.models import LogEntry
from django.utils.translation import gettext_lazy as _
from django.core.cache import cache
from django.http import Http404, HttpRequest, JsonResponse
from django.shortcuts import get_object_or_404
from django.utils.cache import get_cache_key

from django.conf import settings
from machines.models import Machine
from people.models import Person
from tokens.models import Token
from base import build, changelog
from base.services import toggle_active
class PartialMixin:
    full_base_template = "base.html"
    partial_base_template = "partial_base.html"

    @property
    def is_partial(self):
        return self.request.headers.get("HX-Request") == "true"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["base_template"] = (
            self.partial_base_template if self.is_partial else self.full_base_template
        )
        context["is_partial"] = self.is_partial
        return context


class PartialListMixin(PartialMixin):
    full_base_template = "base_list.html"
    partial_base_template = "partial_base_list.html"


class TitleMixin:
    title = None

    def get_title(self):
        return self.title

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["html_title"] = self.get_title()
        return context


class AboutView(TitleMixin, TemplateView):
    title = _("About")
    template_name = "about.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["version"] = settings.VERSION
        context["python_version"] = platform.python_version()
        context["django_version"] = django.get_version()
        return context


class ChangelogView(TitleMixin, ListView):
    title = _("Changelog")
    template_name = "changelog.html"
    context_object_name = "releases"
    paginate_by = 5

    def get_queryset(self):
        return changelog.load_releases()


class ChangelogDetailView(TitleMixin, TemplateView):
    template_name = "changelog_detail.html"

    def get_title(self):
        return _("Version %(version)s") % {"version": self.release.version}

    def get(self, request, *args, **kwargs):
        self.release = changelog.load_release(kwargs["version"])
        if self.release is None:
            raise Http404
        return super().get(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["release"] = self.release
        return context


class ResultCountMixin:
    def get_result_count(self, context):
        paginator = context.get("paginator")
        if paginator is not None:
            return paginator.count
        return len(context["object_list"])


class BaseListView(ResultCountMixin, PartialListMixin, TitleMixin, PermissionRequiredMixin, ListView):
    search_field = "name"
    sort_fields = []
    filterset_class = None

    def get_title(self):
        return self.model._meta.verbose_name_plural

    def sort_queryset(self, queryset):
        sort = self.request.GET.get("sort")
        if sort in self.sort_fields:
            return queryset.order_by(sort)
        return queryset

    def get_filterset(self, queryset):
        return self.filterset_class(self.request.GET, queryset, request=self.request)

    def get_queryset(self):
        queryset = super().get_queryset()
        if "search" in self.request.GET:
            queryset = queryset.filter(
                **{f"{self.search_field}__icontains": self.request.GET["search"]}
            )
        if self.filterset_class:
            self.filterset = self.get_filterset(queryset)
            queryset = self.filterset.qs
        return self.sort_queryset(queryset)

    def get_paginate_by(self, queryset):
        return self.request.user.page_length

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["model"] = self.model
        context["can_create"] = self.request.user.has_perm(
            f"{self.model._meta.app_label}.add_{self.model._meta.model_name}"
        )
        context["can_edit"] = self.request.user.has_perm(
            f"{self.model._meta.app_label}.change_{self.model._meta.model_name}"
        )
        context["model_count"] = self.get_result_count(context)
        if self.filterset_class:
            context["filter_choices"] = self.filterset.get_filter_choices()
            context["filter_defaults"] = self.filterset.get_filter_defaults()
        return context


class BaseToggleActiveView(PermissionRequiredMixin, TemplateView):
    template_name = "snippets/active_toggle.html"
    http_method_names = ["post"]

    def post(self, request, *args, **kwargs):
        object = get_object_or_404(self.model, pk=self.kwargs["pk"])
        self.object = toggle_active(object)
        return self.render_to_response(self.get_context_data(**kwargs))

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["object"] = self.object
        return context


class AuditlogView(TitleMixin, PartialListMixin, PermissionRequiredMixin, ListView):
    title = _("Audit Log")
    model = LogEntry
    queryset = (
        LogEntry.objects.all().select_related("content_type").order_by("-timestamp")
    )
    permission_required = "auditlog.view_logentry"

    def get_queryset(self):
        queryset = super().get_queryset()
        if "search" in self.request.GET:
            queryset = queryset.filter(
                object_repr__icontains=self.request.GET["search"]
            )
        return queryset

    def get_paginate_by(self, queryset):
        return self.request.user.page_length

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["model"] = self.model
        return context


def expire_page(path):
    request = HttpRequest()
    request.path = path
    key = get_cache_key(request)
    if cache.has_key(key):
        cache.delete(key)

class UniversalSearchView(LoginRequiredMixin, TitleMixin, TemplateView):
    title = _("Search")
    template_name = "search_universal_results.html"

    # Each result group is only searched if the user may view that model.
    search_groups = (
        (Machine, "machines.view_machine", "name__icontains"),
        (Person, "people.view_person", "name__icontains"),
        (Token, "tokens.view_token", "serial__icontains"),
    )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        term = self.request.GET.get("search", "").strip()
        objects = []
        if term:
            for model, permission, lookup in self.search_groups:
                if self.request.user.has_perm(permission):
                    objects += list(model.objects.filter(**{lookup: term})[:10])
        context["objects"] = objects
        return context


class VersionView(View):
    def get(self, request):
        if not build.is_valid_health_token(request.headers.get("X-Health-Token")):
            raise Http404
        return JsonResponse({"version": build.running_version()})
