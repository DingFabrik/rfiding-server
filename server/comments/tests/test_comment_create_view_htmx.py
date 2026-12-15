from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from people.models import Person
from ..models import Comment


class CommentCreateViewHtmxTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            email="admin@example.com", password="pass"
        )
        self.client.force_login(self.user)
        self.person = Person.objects.create(name="test", email="test@example.com")
        self.url = reverse("people:add-comment", kwargs={"pk": self.person.pk})

    def test_htmx_valid_submission_returns_tab_pane_fragment(self):
        response = self.client.post(
            self.url, {"text": "hello"}, HTTP_HX_REQUEST="true"
        )
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('id="comments-tab-pane"', content)
        self.assertNotIn("<!DOCTYPE", content)
        self.assertIn("hello", content)
        self.assertEqual(Comment.objects.count(), 1)
        # Updates the count on the tab, which is outside the swapped pane.
        self.assertInHTML(
            '<span id="comments-count" class="ml-1" hx-swap-oob="true">(1)</span>', content
        )

    def test_htmx_invalid_submission_returns_tab_pane_fragment_with_errors(self):
        response = self.client.post(self.url, {"text": ""}, HTTP_HX_REQUEST="true")
        self.assertEqual(response.status_code, 200)
        content = response.content.decode()
        self.assertIn('id="comments-tab-pane"', content)
        self.assertNotIn("<!DOCTYPE", content)
        self.assertEqual(Comment.objects.count(), 0)

    def test_non_htmx_valid_submission_redirects(self):
        response = self.client.post(self.url, {"text": "hello"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Comment.objects.count(), 1)

    def test_non_htmx_invalid_submission_shows_the_form(self):
        response = self.client.post(self.url, {"text": ""})
        self.assertEqual(response.status_code, 200)
        self.assertIn("text", response.context["form"].errors)
        self.assertEqual(Comment.objects.count(), 0)

    def test_page_title_names_the_object(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertIn("test", str(response.context["html_title"]))

    def test_missing_object_is_not_found(self):
        url = reverse("people:add-comment", kwargs={"pk": 999})
        self.assertEqual(self.client.post(url, {"text": "x"}).status_code, 404)
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_comment_markup_is_escaped(self):
        self.client.post(self.url, {"text": "<script>alert(1)</script>"}, HTTP_HX_REQUEST="true")
        response = self.client.get(self.person.get_absolute_url())
        self.assertNotContains(response, "<script>alert(1)</script>")

    def test_needs_the_comment_permission_of_that_model(self):
        from django.contrib.auth.models import Permission

        user = get_user_model().objects.create_user(email="u@example.com", password="pw")
        # Commenting on machines doesn't allow commenting on people.
        user.user_permissions.add(Permission.objects.get(codename="comment_machine"))
        self.client.force_login(user)
        self.assertEqual(self.client.post(self.url, {"text": "x"}).status_code, 403)
        self.assertEqual(Comment.objects.count(), 0)
