import datetime
from types import SimpleNamespace

from django.http import QueryDict
from django.template import Context, Template
from django.template.loader import render_to_string
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone, translation

from auditlog.models import LogEntry
from base import changelog
from base.app_icons import DEFAULT_ICON, app_icon
from base.templatetags import base_extra
from base.websocket import AllowedHostsOriginValidator
from machines.models import Machine
from users.models import RFIDingUser


class FilterTests(SimpleTestCase):
    def test_verbose_names_of_models_and_other_objects(self):
        self.assertEqual(base_extra.verbose_name(Machine()), "Machine")
        self.assertEqual(base_extra.verbose_name("x"), "str")
        self.assertEqual(base_extra.verbose_name_plural(Machine()), "Machines")
        self.assertEqual(base_extra.verbose_name_plural(1), "int")
        self.assertEqual(base_extra.get_verbose_name_plural(Machine), "Machines")
        self.assertEqual(base_extra.get_verbose_name_plural("Rows"), "Rows")
        self.assertEqual(base_extra.verbose_name_adaptive(Machine, 1), "Machine")
        for count in (0, 2):
            self.assertEqual(base_extra.verbose_name_adaptive(Machine, count), "Machines")
        self.assertEqual(base_extra.verbose_name_adaptive(None, 1), "NoneType")

    def test_ranges_and_limits(self):
        self.assertEqual(list(base_extra.make_range(1, 3)), [1, 2, 3])
        self.assertEqual(list(base_extra.make_range_excl(1, 3)), [1, 2])
        self.assertEqual(list(base_extra.make_range(3, 1)), [])
        self.assertEqual(base_extra.limit_to([1, 2, 3], 2), [1, 2])
        self.assertEqual(base_extra.limit_to_last([1, 2, 3], 2), [2, 3])

    def test_build_url_params(self):
        self.assertEqual(base_extra.build_url_params({}), "")
        self.assertEqual(base_extra.build_url_params({"a": "1"}, page=2), "?a=1&page=2")
        # Values are encoded, so a crafted filter value can't add parameters.
        self.assertEqual(base_extra.build_url_params({}, q="x&admin=1"), "?q=x%26admin%3D1")
        params = QueryDict("type=a&type=b", mutable=False)
        self.assertEqual(base_extra.build_url_params(params, page=3), "?type=a&type=b&page=3")
        self.assertEqual(params.urlencode(), "type=a&type=b")

    def test_translate(self):
        self.assertEqual(base_extra.translate("Machines"), "Machines")
        with translation.override("de"):
            self.assertEqual(str(base_extra.translate("Machines")), "Maschinen")

    def test_app_icons(self):
        self.assertEqual(app_icon("machines"), "hard-drive")
        self.assertEqual(app_icon("rest:v1:machines"), "hard-drive")
        for name in (None, "", "unknown", ":"):
            self.assertEqual(app_icon(name), DEFAULT_ICON)
        self.assertEqual(Template("{% load base_extra %}{{ 'tokens'|app_icon }}").render(Context()), "radio-tower")


class UserDateTests(TestCase):
    def render(self, date, user, format="DATE_FORMAT", context=None):
        context = context if context is not None else {}
        context["request"] = SimpleNamespace(user=user)
        return base_extra.user_date(context, date, format)

    def test_empty_and_text_values(self):
        user = RFIDingUser(date_format="Y-m-d")
        self.assertIsNone(self.render(None, user))
        self.assertEqual(self.render("never", user), "never")

    def test_user_formats(self):
        moment = datetime.datetime(2026, 3, 4, 17, 5)
        user = RFIDingUser(date_format="d.m.Y", time_format=RFIDingUser.TimeFormat.H24)
        self.assertEqual(self.render(moment, user, "DATETIME_FORMAT"), "04.03.2026 17:05")
        user.time_format = RFIDingUser.TimeFormat.H12
        self.assertEqual(self.render(moment, user, "DATETIME_FORMAT"), "04.03.2026 05:05 PM")

    def test_month_day_format_has_no_year(self):
        expected = {
            "locale": "March 4", "d.m.Y": "04.03.", "d.m.y": "04.03.", "m/d/Y": "03/04",
            "m/d/y": "03/04", "Y-m-d": "03-04", "y-m-d": "03-04", "M d, Y": "Mar 04", "d M Y": "04 Mar",
        }
        self.assertEqual(set(expected), set(RFIDingUser.DateFormat.values))
        for date_format, text in expected.items():
            with self.subTest(date_format=date_format):
                user = RFIDingUser(date_format=date_format)
                self.assertEqual(self.render(datetime.date(2026, 3, 4), user, "MONTH_DAY_FORMAT"), text)

    def test_locale_formats(self):
        moment = datetime.datetime(2026, 3, 4, 17, 5)
        user = RFIDingUser(
            date_format=RFIDingUser.DateFormat.LOCALE, time_format=RFIDingUser.TimeFormat.LOCALE, language="de"
        )
        with translation.override("de"):
            self.assertEqual(self.render(moment, user, "DATETIME_FORMAT"), "4. März 2026 17:05")

    @override_settings(TIME_ZONE="Europe/Berlin")
    def test_aware_datetimes_are_shown_in_local_time(self):
        moment = datetime.datetime(2026, 3, 4, 23, 5, tzinfo=datetime.UTC)
        user = RFIDingUser(date_format="Y-m-d", time_format=RFIDingUser.TimeFormat.H24)
        self.assertEqual(self.render(moment, user, "DATETIME_FORMAT"), "2026-03-05 00:05")

    def test_timestamp_follows_date_display(self):
        moment = timezone.now() - datetime.timedelta(hours=3, minutes=1)
        user = RFIDingUser(date_format="Y-m-d", time_format=RFIDingUser.TimeFormat.H24)
        absolute = timezone.localtime(moment).strftime("%Y-%m-%d %H:%M")
        relative = "3\xa0hours ago"
        for display, text, tip in (("relative", relative, absolute), ("absolute", absolute, relative)):
            user.date_display = display
            html = render_to_string("snippets/timestamp.html", {"timestamp": moment, "user": user})
            self.assertInHTML(f'<span class="tooltip tooltip-right" data-tip="{tip}">{text}</span>', html)

    def test_format_is_looked_up_once_per_page(self):
        context = {}
        user = RFIDingUser(date_format="Y-m-d")
        self.render(datetime.date(2026, 1, 1), user, context=context)
        user.date_format = "d.m.Y"
        self.assertEqual(self.render(datetime.date(2026, 1, 2), user, context=context), "2026-01-02")


class ChangelogEdgeCaseTests(SimpleTestCase):
    def test_unterminated_front_matter_is_text(self):
        release = changelog.parse("1.0", "---\ndate: 2026-01-01\n## Features\n- x")
        self.assertIsNone(release.date)
        self.assertEqual(release.sections[0].items, ["x"])

    def test_other_front_matter_keys_are_ignored(self):
        release = changelog.parse("1.0", "---\nauthor: me\nnot a pair\n---\n## Fixes\n- y")
        self.assertIsNone(release.date)

    def test_intro_is_escaped(self):
        release = changelog.parse("1.0", "<script>alert(1)</script> **new**")
        self.assertEqual(release.intro_html, "&lt;script&gt;alert(1)&lt;/script&gt; <strong>new</strong>")

    def test_unknown_section_style(self):
        self.assertEqual(changelog.Section("Security").style, "neutral")


class WebsocketHostsTests(SimpleTestCase):
    @override_settings(DEBUG=True, ALLOWED_HOSTS=[])
    def test_debug_without_hosts_allows_localhost(self):
        self.assertEqual(AllowedHostsOriginValidator(None).allowed_origins, ["localhost", "127.0.0.1", "[::1]"])

    @override_settings(DEBUG=False, ALLOWED_HOSTS=[])
    def test_production_without_hosts_allows_nothing(self):
        self.assertEqual(AllowedHostsOriginValidator(None).allowed_origins, [])


class ListViewTests(TestCase):
    def setUp(self):
        self.user = RFIDingUser.objects.create_superuser("admin@example.com", "pw")
        self.client.force_login(self.user)
        for name in ("b", "a", "c"):
            Machine.objects.create(name=name)

    def names(self, response):
        return [machine.name for machine in response.context["object_list"]]

    def test_sorting_only_by_allowed_fields(self):
        url = reverse("machines:list")
        self.assertEqual(self.names(self.client.get(url, {"sort": "name"})), ["a", "b", "c"])
        # Sorting by other fields would leak them through the order (e.g. a secret).
        default = self.names(self.client.get(url))
        for sort in ("-name", "encryption_key", "api_key", "name)", "?"):
            self.assertEqual(self.names(self.client.get(url, {"sort": sort})), default, sort)

    def test_search_input(self):
        url = reverse("machines:list")
        self.assertEqual(self.names(self.client.get(url, {"search": "a"})), ["a"])
        for search in ("%", "_", "'; DROP TABLE machines_machine; --", "\x00", "ä" * 5000):
            self.assertEqual(self.client.get(url, {"search": search}).status_code, 200)
        self.assertEqual(Machine.objects.count(), 3)

    def test_page_length_stored_out_of_range(self):
        # Validators only run in forms: a value set elsewhere must not break the lists.
        RFIDingUser.objects.filter(pk=self.user.pk).update(page_length=0)
        response = self.client.get(reverse("machines:list"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["model_count"], 3)

    def test_audit_log_search(self):
        Machine.objects.create(name="Laser")
        self.assertTrue(LogEntry.objects.filter(object_repr="Laser").exists())
        response = self.client.get(reverse("auditlog"), {"search": "lase"})
        self.assertEqual([entry.object_repr for entry in response.context["object_list"]], ["Laser"])

    def test_result_count_without_paginator(self):
        from base.views import ResultCountMixin

        self.assertEqual(ResultCountMixin().get_result_count({"paginator": None, "object_list": [1, 2]}), 2)
