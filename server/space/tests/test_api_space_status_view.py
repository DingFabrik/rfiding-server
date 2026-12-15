from unittest.mock import MagicMock, patch

from django.core.cache import cache
from django.test import override_settings
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase
from ..models import SpaceState


@override_settings(SPACE_STATE_SECRET="test-secret")
class APISpaceStatusViewTests(APITestCase):
    url = reverse("api:v1:space_status")

    def setUp(self):
        # Wrong secrets are counted per client in the cache.
        cache.clear()

    def test_wrong_secrets_are_throttled(self):
        for _ in range(10):
            response = self.client.post(self.url, {"secret": "wrong", "state": "1"})
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        # Over the limit, even the right secret is refused, so guessing stops.
        response = self.client.post(self.url, {"secret": "test-secret", "state": "1"})
        self.assertEqual(response.status_code, status.HTTP_429_TOO_MANY_REQUESTS)
        self.assertFalse(SpaceState.objects.exists())

    def test_right_secret_is_not_throttled(self):
        for state in ["1", "0"] * 10:
            response = self.client.post(self.url, {"secret": "test-secret", "state": state})
            self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_reading_is_not_throttled(self):
        for _ in range(10):
            self.client.post(self.url, {"secret": "wrong", "state": "1"})
        self.assertEqual(self.client.get(self.url).status_code, status.HTTP_200_OK)

    def test_wrong_secret_is_rejected(self):
        response = self.client.get(self.url, {"secret": "wrong", "state": "1"})
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(SpaceState.objects.exists())

    def test_missing_state_is_bad_request(self):
        response = self.client.get(self.url, {"secret": "test-secret"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(SpaceState.objects.exists())

    def test_unknown_state_is_bad_request(self):
        response = self.client.get(self.url, {"secret": "test-secret", "state": "maybe"})
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(SpaceState.objects.exists())

    def test_valid_secret_persists_state(self):
        response = self.client.get(self.url, {"secret": "test-secret", "state": "open"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["open"])
        state = SpaceState.objects.first()
        self.assertIsNotNone(state)
        self.assertTrue(state.is_open)

    def test_failing_reporter_does_not_fail_the_change(self):
        failing, working = MagicMock(), MagicMock()
        failing.report.side_effect = TimeoutError
        with patch("space.common.state_reporters", [failing, working]):
            with self.assertLogs("space.common", "ERROR"):
                response = self.client.post(
                    self.url, {"state": "open"}, HTTP_X_SPACE_SECRET="test-secret"
                )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(SpaceState.objects.get().is_open)
        working.report.assert_called_once()

    def test_valid_secret_closes_state(self):
        SpaceState.objects.create(is_open=True)
        response = self.client.get(self.url, {"secret": "test-secret", "state": "0"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["open"])
        self.assertFalse(SpaceState.objects.first().is_open)

    def test_read_does_not_mutate_state(self):
        SpaceState.objects.create(is_open=True)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data["open"])
        self.assertEqual(SpaceState.objects.count(), 1)

    def test_read_with_no_state_defaults_closed(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertFalse(response.data["open"])
        self.assertFalse(SpaceState.objects.exists())

    def test_setting_same_state_is_a_noop(self):
        SpaceState.objects.create(is_open=True)
        response = self.client.get(self.url, {"secret": "test-secret", "state": "1"})
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(SpaceState.objects.count(), 1)


class NoChannelLayerTests(APITestCase):
    def test_state_changes_without_a_channel_layer(self):
        from unittest.mock import patch

        from space.common import update_space_state

        with patch("space.common.channel_layer", None):
            self.assertTrue(update_space_state("open").is_open)
