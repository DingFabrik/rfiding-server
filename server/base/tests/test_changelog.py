import datetime
import tempfile
from pathlib import Path

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from base import changelog
from users.models import RFIDingUser


class ParseTests(SimpleTestCase):
    def test_parses_date_intro_and_sections(self):
        release = changelog.parse(
            "1.4",
            "---\ndate: 2026-10-08\n---\n\nFirst line\nsecond line\n\n"
            "## Features\n- New `thing`\n  continued\n\n## Fixes\n* Broken <b>\n\n## Changes\n",
        )
        self.assertEqual(release.version, "1.4")
        self.assertEqual(release.date, datetime.date(2026, 10, 8))
        self.assertEqual(release.intro, "First line second line")
        self.assertEqual([s.title for s in release.sections], ["Features", "Fixes"])
        self.assertEqual(release.sections[0].items, ["New `thing` continued"])
        self.assertEqual(release.sections[0].html_items, ["New <code>thing</code> continued"])
        self.assertEqual(release.sections[1].html_items, ["Broken &lt;b&gt;"])
        self.assertEqual(release.sections[0].style, "success")

    def test_missing_date_is_unreleased(self):
        self.assertIsNone(changelog.parse("2.0", "---\ndate:\n---\n## Features\n- x").date)
        self.assertIsNone(changelog.parse("2.0", "## Features\n- x").date)

    def test_version_ordering(self):
        versions = ["1.0", "1.10", "1.2", "1.0-beta1", "1.1.1"]
        self.assertEqual(
            sorted(versions, key=changelog.version_key, reverse=True),
            ["1.10", "1.2", "1.1.1", "1.0", "1.0-beta1"],
        )
        versions = ["2026.9.0", "2027.1.0", "2026.12.0", "2026.12.1"]
        self.assertEqual(
            sorted(versions, key=changelog.version_key, reverse=True),
            ["2027.1.0", "2026.12.1", "2026.12.0", "2026.9.0"],
        )


class ChangelogViewTests(TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        for minor in range(7):
            (self.directory / f"1.{minor}.md").write_text(
                f"---\ndate: 2026-01-0{minor + 1}\n---\n## Fixes\n- Fix number {minor}\n"
            )
        (self.directory / "README.md").write_text("not a version")
        settings_override = override_settings(CHANGELOG_DIR=self.directory)
        settings_override.enable()
        self.addCleanup(settings_override.disable)

    def test_lists_newest_first_and_paginates(self):
        response = self.client.get(reverse("changelog"))
        self.assertEqual(response.status_code, 200)
        versions = [release.version for release in response.context["releases"]]
        self.assertEqual(versions, ["1.6", "1.5", "1.4", "1.3", "1.2"])
        self.assertContains(response, reverse("changelog-detail", args=["1.6"]))

        response = self.client.get(reverse("changelog"), {"page": 2})
        versions = [release.version for release in response.context["releases"]]
        self.assertEqual(versions, ["1.1", "1.0"])

    def test_detail(self):
        response = self.client.get(reverse("changelog-detail", args=["1.3"]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Fix number 3")

    def test_logged_in_user_sees_dates_in_their_format(self):
        user = RFIDingUser.objects.create_user("reader", password="pw")
        self.client.force_login(user)
        for date_format, expected in (("d.m.Y", "04.01.2026"), ("m/d/Y", "01/04/2026")):
            RFIDingUser.objects.filter(pk=user.pk).update(date_format=date_format)
            response = self.client.get(reverse("changelog-detail", args=["1.3"]))
            self.assertContains(response, f'<time datetime="2026-01-04">{expected}</time>', html=True)

    def test_detail_unknown_version(self):
        response = self.client.get(reverse("changelog-detail", args=["9.9"]))
        self.assertEqual(response.status_code, 404)

    def test_empty_directory(self):
        with override_settings(CHANGELOG_DIR=self.directory / "missing"):
            response = self.client.get(reverse("changelog"))
        self.assertEqual(response.status_code, 200)

    def test_about_links_changelog(self):
        self.assertContains(self.client.get(reverse("about")), reverse("changelog"))

    def test_shipped_changelog_parses(self):
        with override_settings(CHANGELOG_DIR=Path(__file__).resolve().parents[3] / "changelog"):
            releases = changelog.load_releases()
        self.assertIn("2026.12.0", [release.version for release in releases])
