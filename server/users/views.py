import json

from django.forms.forms import BaseForm
from django.http import HttpResponse, HttpResponseBadRequest
from django.views import View
from django.views.generic import (
    TemplateView,
    UpdateView,
    CreateView,
    DeleteView,
    DetailView,
    FormView,
)
from django.contrib.auth.decorators import login_required
from django.utils.decorators import method_decorator
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.contrib.auth.forms import PasswordChangeForm, AdminPasswordChangeForm
from django.contrib.auth.views import PasswordChangeView
from django.contrib.auth.models import Group
from django.urls import reverse_lazy
from django.utils.translation import gettext_lazy as _
from django.shortcuts import render, get_object_or_404

from base.utils import get_int
from base.views import TitleMixin, BaseListView, PartialMixin
from .widgets import WidgetDataProvider
from users.models import RFIDingUser, UserWidget, WIDGET_PERMISSIONS
from .forms import UserForm, GroupForm, ProfileForm, UserWidgetForm
from .permissions import check_can_modify_group, check_can_modify_user


class RequestingUserFormMixin:
    """Pass request.user to forms that restrict what it may grant."""

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["requesting_user"] = self.request.user
        return kwargs


class ModifiableUserMixin:
    """403 for users more privileged than request.user (takeover via password/email)."""

    def get_object(self, queryset=None):
        user = super().get_object(queryset)
        check_can_modify_user(self.request.user, user)
        return user


class ModifiableGroupMixin:
    """403 for groups with permissions request.user doesn't hold."""

    def get_object(self, queryset=None):
        group = super().get_object(queryset)
        check_can_modify_group(self.request.user, group)
        return group


@method_decorator(login_required, name="dispatch")
class ProfileView(TitleMixin, UpdateView):
    title = _("Profile")
    model = RFIDingUser
    template_name = "profile.html"
    form_class = ProfileForm
    success_url = reverse_lazy("users:profile")

    def get_object(self):
        return self.request.user

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["user"] = self.request.user
        return context


def _visible_widgets(request, widgets):
    for permission_key, permission in WIDGET_PERMISSIONS.items():
        if not request.user.has_perm(permission):
            widgets = widgets.exclude(widget=permission_key)
    return widgets


@method_decorator(login_required, name="dispatch")
class HomeView(TitleMixin, TemplateView):
    template_name = "home.html"
    title = _("Home")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["widgets"] = _visible_widgets(self.request, self.request.user.widgets.all())
        return context

@method_decorator(login_required, name="dispatch")
class HomeWidgetsView(TemplateView):
    template_name = "home_widgets.html"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        widgets = self.request.user.widgets.all()
        if "widget_id" in self.request.GET:
            widget_id = get_int(self.request.GET, "widget_id")
            widgets = widgets.none() if widget_id is None else widgets.filter(pk=widget_id)
        widgets = _visible_widgets(self.request, widgets)
        data_provider = WidgetDataProvider()
        data_provider.provide_for_widgets(widgets)
        context["widgets"] = widgets
        return context


class ChangePasswordView(TitleMixin, PasswordChangeView):
    title = _("Change Password")
    form_class = PasswordChangeForm
    success_url = reverse_lazy("home")
    template_name = "change_password.html"


class UserListView(BaseListView):
    permission_required = "users.view_rfidinguser"

    model = RFIDingUser
    template_name = "user_list.html"
    context_object_name = "users"


class UserCreateView(TitleMixin, PermissionRequiredMixin, RequestingUserFormMixin, CreateView):
    title = _("Create User")
    permission_required = "users.add_rfidinguser"

    model = RFIDingUser
    form_class = UserForm
    template_name = "user_form.html"
    success_url = reverse_lazy("users:list")


class UserUpdateView(
    TitleMixin, PermissionRequiredMixin, ModifiableUserMixin, RequestingUserFormMixin, UpdateView
):
    permission_required = "users.change_rfidinguser"

    model = RFIDingUser
    form_class = UserForm
    template_name = "user_form.html"
    success_url = reverse_lazy("users:list")

    def get_title(self):
        return _(f"Edit {self.object.name}")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_delete"] = self.request.user.has_perm("users.delete_rfidinguser")
        return context


class UserDetailView(TitleMixin, PermissionRequiredMixin, DetailView):
    permission_required = "users.change_rfidinguser"
    model = RFIDingUser
    template_name = "user_detail.html"

    def get_title(self):
        return self.object.name

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_edit"] = self.request.user.has_perm("users.change_rfidinguser")
        context["can_delete"] = self.request.user.has_perm("users.delete_rfidinguser")
        return context


class UserDeleteView(TitleMixin, PermissionRequiredMixin, ModifiableUserMixin, DeleteView):
    permission_required = "users.delete_rfidinguser"

    def get_title(self):
        return _(f"Delete {self.object.name}")

    model = RFIDingUser
    template_name = "delete_confirm.html"
    success_url = reverse_lazy("users:list")


class AdminChangePasswordView(TitleMixin, PermissionRequiredMixin, FormView):
    permission_required = "users.change_rfidinguser"

    title = _("Change Password")
    form_class = AdminPasswordChangeForm
    template_name = "change_password.html"
    success_url = reverse_lazy("users:list")

    def get_object(self):
        user = get_object_or_404(RFIDingUser, pk=self.kwargs["pk"])
        check_can_modify_user(self.request.user, user)
        return user

    def get_form(self) -> BaseForm:
        if self.request.POST:
            return AdminPasswordChangeForm(
                user=self.get_object(), data=self.request.POST
            )
        return AdminPasswordChangeForm(user=self.get_object())

    def form_valid(self, form):
        form.save()
        return super().form_valid(form)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["object"] = self.get_object()
        return context


class GroupListView(BaseListView):
    permission_required = "auth.view_group"
    title = _("Groups")

    model = Group
    template_name = "group_list.html"
    context_object_name = "groups"


class GroupCreateView(TitleMixin, PermissionRequiredMixin, RequestingUserFormMixin, CreateView):
    permission_required = "auth.add_group"
    title = _("Create Group")

    model = Group
    form_class = GroupForm
    template_name = "group_form.html"
    success_url = reverse_lazy("users:groups:list")


class GroupUpdateView(
    TitleMixin, PermissionRequiredMixin, ModifiableGroupMixin, RequestingUserFormMixin, UpdateView
):
    permission_required = "auth.change_group"

    model = Group
    form_class = GroupForm
    template_name = "group_form.html"
    success_url = reverse_lazy("users:groups:list")

    def get_title(self):
        return _(f"Edit {self.object.name}")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["can_delete"] = self.request.user.has_perm("auth.delete_group")
        return context


class GroupDeleteView(TitleMixin, PermissionRequiredMixin, ModifiableGroupMixin, DeleteView):
    permission_required = "auth.delete_group"

    model = Group
    template_name = "delete_confirm.html"
    success_url = reverse_lazy("users:groups:list")

    def get_title(self):
        return _(f"Delete {self.object.name}")
    
@method_decorator(login_required, name="dispatch")
class WidgetCreateView(TitleMixin, PartialMixin, CreateView):
    title = _("Add Widget")

    model = UserWidget
    form_class = UserWidgetForm
    template_name = "widget_form.html"
    success_url = reverse_lazy("home")
    partial_base_template = "partial_base_form.html"
    full_base_template = "base_form.html"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def form_valid(self, form):
        form.instance.user = self.request.user
        form.instance.position = self.request.user.widgets.count()
        redirect = super().form_valid(form)
        widget = self.object
        if self.is_partial:
            context = {}
            context["widget"] = widget
            provider = WidgetDataProvider()
            provider.provide_for_widgets([widget])

            response = render(self.request, widget.template, context)
            response["HX-Reswap"] = "beforeend"
            return response
        return redirect

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form_url"] = reverse_lazy("users:widgets:create")
        return context

@method_decorator(login_required, name="dispatch")
class WidgetUpdateView(TitleMixin, PartialMixin, UpdateView):
    title = _("Add Widget")

    model = UserWidget
    form_class = UserWidgetForm
    template_name = "widget_form.html"
    success_url = reverse_lazy("home")
    partial_base_template = "partial_base_form.html"
    full_base_template = "base_form.html"

    def get_queryset(self):
        # Renders the widget with its data: only the ones the user may see.
        return _visible_widgets(self.request, self.request.user.widgets.all())

    def form_valid(self, form):
        redirect = super().form_valid(form)
        widget = self.object
        if self.is_partial:
            context = {}
            provider = WidgetDataProvider()
            provider.provide_for_widgets([widget])
            context["widget"] = widget

            response = render(self.request, widget.template, context)
            response["HX-Retarget"] = "#widget-" + str(widget.pk)
            response["HX-Reswap"] = "outerHTML"
            return response
        return redirect

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["form_url"] = reverse_lazy("users:widgets:update", kwargs={"pk": self.kwargs["pk"]})
        return context

@method_decorator(login_required, name="dispatch")
class WidgetDeleteView(TitleMixin, DeleteView):
    model = UserWidget
    template_name = "delete_confirm.html"
    success_url = reverse_lazy("home")

    def get_queryset(self):
        return self.request.user.widgets.all()

    def get_title(self):
        return _(f"Delete {self.object.title}")
    
    def delete(self, request, *args, **kwargs):
        self.object = self.get_object()
        return self.form_valid(self.get_form())
    
    def form_valid(self, form):
        self.object.delete()
        return HttpResponse(status=200)


@method_decorator(login_required, name="dispatch")
class WidgetReorderView(View):
    def post(self, request, *args, **kwargs):
        try:
            order = json.loads(request.POST.get("order", "[]"))
        except json.JSONDecodeError:
            return HttpResponseBadRequest()
        if not isinstance(order, list):
            return HttpResponseBadRequest()

        widgets_by_pk = {str(widget.pk): widget for widget in request.user.widgets.all()}
        updated = []
        for position, pk in enumerate(order):
            widget = widgets_by_pk.get(str(pk))
            if widget is not None:
                widget.position = position
                updated.append(widget)
        UserWidget.objects.bulk_update(updated, ["position"])
        return HttpResponse(status=204)