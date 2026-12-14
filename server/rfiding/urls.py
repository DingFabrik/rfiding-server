"""
URL configuration for rfiding project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""

from django.contrib import admin
from django.urls import include, path, re_path
from django.contrib.auth.views import (
    LoginView,
    LogoutView,
    PasswordChangeView,
    PasswordChangeDoneView,
)
from django.conf import settings

from base.changelog import VERSION_PATTERN
from base.views import AboutView, AuditlogView, ChangelogDetailView, ChangelogView, UniversalSearchView, VersionView
from users.views import HomeView
from access_log.views import StatisticsView
from machines.api import v1, v2
from space.api import APISpaceStatusView

api_v1_urls = [
    path("machine/check", v1.CheckMachineAccessView.as_view(), name="machine_check"),
    path("machine/config", v1.MachineConfigView.as_view(), name="machine_config"),
    path("space/status", APISpaceStatusView.as_view(), name="space_status"),
]

api_v2_urls = [
    path("machine/check", v2.CheckMachineAccessView.as_view(), name="machine_check"),
    path("machine/config", v2.MachineConfigView.as_view(), name="machine_config"),
    path("machine/disable", v2.MachineDisableView.as_view(), name="machine_disable"),
    path("machine/register", v2.MachineRegisterView.as_view(), name="machine_register"),
    path("machine/connect", v2.MachineConnectView.as_view(), name="machine_connect"),
    path("machine/control", v2.MachineControlView.as_view(), name="machine_control"),
    path("space/status", APISpaceStatusView.as_view(), name="space_status"),
]

api_urls = []

ENABLE_API_V1 = getattr(settings, "ENABLE_API_V1", True)
ENABLE_API_V2 = getattr(settings, "ENABLE_API_V2", True)

if ENABLE_API_V1:
    api_urls += api_v1_urls
    api_urls.append(path("v1/", include((api_v1_urls, "v1"), namespace="v1")))

if ENABLE_API_V2:
    api_urls.append(path("v2/", include((api_v2_urls, "v2"), namespace="v2")))

urlpatterns = [
    path("", HomeView.as_view(), name="home"),
    path("search", UniversalSearchView.as_view(), name="search-universal"),
    path("health/version", VersionView.as_view(), name="health-version"),
    path("admin/", admin.site.urls),
    path(
        "accounts/login/",
        LoginView.as_view(redirect_authenticated_user=True),
        name="login",
    ),
    path("accounts/logout/", LogoutView.as_view(), name="logout"),
    path(
        "accounts/change-password/",
        PasswordChangeView.as_view(),
        name="password_change",
    ),
    path(
        "accounts/change-password-done/",
        PasswordChangeDoneView.as_view(),
        name="password_change_done",
    ),
    path("access_log/", include("access_log.urls", namespace="access_log")),
    path("holidays/", include("holidays.urls", namespace="holidays")),
    path("locations/", include("locations.urls", namespace="locations")),
    path("machines/", include("machines.urls", namespace="machines")),
    path("people/", include("people.urls", namespace="people")),
    path("space/", include("space.urls", namespace="space")),
    path("tokens/", include("tokens.urls", namespace="tokens")),
    path("users/", include("users.urls", namespace="users")),
    path("firmware/", include("firmware.urls", namespace="firmware")),
    path("api/", include((api_urls, "api"), namespace="api")),
    path("api/rest/", include("api.urls", namespace="rest")),
    path("statistics/", StatisticsView.as_view(), name="statistics"),
    path("about/", AboutView.as_view(), name="about"),
    path("about/changelog/", ChangelogView.as_view(), name="changelog"),
    re_path(
        rf"^about/changelog/(?P<version>{VERSION_PATTERN})/$",
        ChangelogDetailView.as_view(),
        name="changelog-detail",
    ),
    path("auditlog/", AuditlogView.as_view(), name="auditlog"),

]

if "silk" in settings.INSTALLED_APPS:
    urlpatterns.append(path("silk/", include("silk.urls", namespace="silk")))

if settings.DEBUG and "debug_toolbar" in settings.INSTALLED_APPS:
    from debug_toolbar.toolbar import debug_toolbar_urls

    urlpatterns += debug_toolbar_urls()
