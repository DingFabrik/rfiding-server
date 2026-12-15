import importlib
import logging
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings
from django.urls import clear_url_caches

import rfiding.urls
from rfiding import celery as celery_app
from rfiding.base_settings import filter_unknown_token


class LoggingFilterTests(SimpleTestCase):
    def record(self, msg):
        return logging.LogRecord("tokens", logging.INFO, "", 0, msg, None, None)

    def test_only_unknown_token_messages(self):
        self.assertTrue(filter_unknown_token(self.record("Unknown token used\nToken ID: ff")))
        self.assertFalse(filter_unknown_token(self.record("Something else")))
        # Messages need not be strings.
        self.assertFalse(filter_unknown_token(self.record(ValueError("x"))))


class ApiVersionSwitchTests(SimpleTestCase):
    def tearDown(self):
        importlib.reload(rfiding.urls)
        clear_url_caches()

    def api_paths(self):
        module = importlib.reload(rfiding.urls)
        return [str(pattern.pattern) for pattern in module.api_urls]

    def test_both_versions(self):
        self.assertIn("v1/", self.api_paths())
        self.assertIn("v2/", self.api_paths())

    @override_settings(ENABLE_API_V1=False, ENABLE_API_V2=False)
    def test_disabled_versions_are_not_routed(self):
        self.assertEqual(self.api_paths(), [])


class CeleryHookTests(SimpleTestCase):
    def test_worker_init_enables_slow_query_logging(self):
        with patch("base.slow_queries.enable_slow_query_logging") as enable:
            celery_app.enable_slow_query_logging()
        enable.assert_called_once()

    def test_version_inspect_command(self):
        with patch("base.build.running_version", return_value="1.1 (abc)"):
            self.assertEqual(celery_app.rfiding_version(None), {"version": "1.1 (abc)"})
