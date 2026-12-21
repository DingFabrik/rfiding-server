"""Every dashboard page and REST list without URL arguments, fed hostile query parameters.

Nothing a URL can carry may turn into a server error.
"""
from django.test import TestCase
from django.urls import URLPattern, URLResolver, get_resolver
from rest_framework.test import APIClient

from api.tests import authenticate
from api.urls import router
from machines.models import Machine
from people.models import Person, Qualification
from tokens.models import Token
from users.models import RFIDingUser

HOSTILE = [
    "",
    "abc",
    "-1",
    "0",
    "99999999999999999999999",
    "1.5",
    "%",
    "_",
    "' OR '1'='1",
    "<script>alert(1)</script>",
    "\x00",
    "ü²",
    "a" * 2000,
    "true",
    "all",
    "1,2,abc",
    "__proto__",
    "password",
    "-password",
    "user__password",
]

# Pages whose GET has side effects or isn't a page.
SKIP_PREFIXES = ("api/", "admin/", "silk/", "accounts/logout", "o/", "static/", "media/")


def plain_get_routes(patterns=None, prefix=""):
    """(path, view class) for every route without URL arguments."""
    for pattern in patterns if patterns is not None else get_resolver().url_patterns:
        route = str(pattern.pattern)
        if "<" in route or "(?P" in route:
            continue
        route = route.lstrip("^").rstrip("$").replace("\\Z", "")
        if isinstance(pattern, URLResolver):
            yield from plain_get_routes(pattern.url_patterns, prefix + route)
        elif isinstance(pattern, URLPattern):
            path = prefix + route
            if not path.startswith(SKIP_PREFIXES):
                yield "/" + path, getattr(pattern.callback, "view_class", None)


def params_for(view_class, value):
    params = {"search": value, "sort": value, "page": value, "q": value, "next": value}
    filterset = getattr(view_class, "filterset_class", None)
    for name in getattr(filterset, "declared_filters", {}):
        params[f"{filterset.param_prefix}{name}"] = value
    return params


class HostileQueryParamTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = RFIDingUser.objects.create_superuser(email="admin@example.com", password="pw")
        machine = Machine.objects.create(name="lathe", mac_address="aa:bb:cc:dd:ee:ff")
        person = Person.objects.create(name="Ada", email="ada@example.com")
        Qualification.objects.create(person=person, machine=machine)
        Token.objects.create(serial="04a1b2c3", person=person)

    def assertNoServerError(self, client, path, params):
        response = client.get(path, params)
        self.assertLess(response.status_code, 500, (path, params))

    def test_dashboard_pages(self):
        self.client.force_login(self.admin)
        routes = list(plain_get_routes())
        self.assertGreater(len(routes), 20)
        for path, view_class in routes:
            for value in HOSTILE:
                self.assertNoServerError(self.client, path, params_for(view_class, value))
            # Repeated parameters, as a tampered form would send them.
            self.assertNoServerError(
                self.client, path, {"page": ["1", "abc"], "sort": ["name", "x"], "search": ["a", "b"]}
            )

    def test_rest_lists(self):
        client = APIClient()
        authenticate(client, self.admin)
        for prefix, viewset, _basename in router.registry:
            path = f"/api/rest/v1/{prefix}/"
            for value in HOSTILE:
                params = {
                    **params_for(viewset, value),
                    "ordering": value,
                    "page_size": value,
                    "person": value,
                    "machine": value,
                    "token": value,
                    "content_type": value,
                    "object_id": value,
                    "days": value,
                }
                self.assertNoServerError(client, path, params)

    def test_signed_out_pages(self):
        for path, view_class in plain_get_routes():
            for value in ("abc", "<script>", "a" * 2000):
                self.assertNoServerError(self.client, path, params_for(view_class, value))
