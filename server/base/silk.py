"""Which requests Silk records (SILKY_INTERCEPT_FUNC)."""

import importlib.util
import random

from django.conf import settings

# Silk never masks response bodies, so these would store OAuth access tokens and
# client secrets.
NOT_RECORDED_PATH_PREFIXES = ("/api/rest/v1/oauth/",)


def should_record(request):
    """Records SILKY_INTERCEPT_PERCENT of requests, except for NOT_RECORDED_PATH_PREFIXES.

    Silk ignores SILKY_INTERCEPT_PERCENT once SILKY_INTERCEPT_FUNC is set, so the
    sampling is done here.
    """
    if request.path_info.startswith(NOT_RECORDED_PATH_PREFIXES):
        return False
    return random.random() * 100 < settings.SILKY_INTERCEPT_PERCENT


def enable_silk(installed_apps, middleware):
    """Adds Silk to the settings' INSTALLED_APPS and MIDDLEWARE, if it is installed."""
    if importlib.util.find_spec("silk") is None:
        return
    installed_apps.append("silk")
    # Early, so the requests' time and queries include the other middleware.
    security = middleware.index("django.middleware.security.SecurityMiddleware")
    middleware.insert(security + 1, "silk.middleware.SilkyMiddleware")


def silk_profile(name):
    """Silk's silk_profile decorator, or a no-op when Silk is not enabled."""
    if "silk" not in settings.INSTALLED_APPS:
        return lambda func: func
    from silk.profiling.profiler import silk_profile as profile

    return profile(name)
