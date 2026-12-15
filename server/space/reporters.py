from abc import abstractmethod
from django.conf import settings
from django.core.mail import send_mail
from django.utils.translation import gettext_lazy as _
from django.utils import timezone, formats
import logging

import requests

logger = logging.getLogger(__name__)

REPORTER_REQUEST_TIMEOUT_SECONDS = 5


space_name = settings.SPACE_NAME


def state_message(state):
    return _("{} is now {}").format(space_name, _("open") if state.is_open else _("closed"))


class StateReporter:
    def __init__(self, settings):
        self.settings = settings

    @abstractmethod
    def report(self, state):
        """Tells the outside world about the new `state`."""


class ConsoleReporter(StateReporter):
    def report(self, state):
        logger.debug(
            f"Reporting new state to console: {'open' if state.is_open else 'closed'}"
        )
        print("Space is", "open" if state.is_open else "closed")


class SlackReporter(StateReporter):
    def __init__(self, settings):
        from slack_sdk import WebClient

        self.client = WebClient(
            token=settings["SLACK_TOKEN"], timeout=REPORTER_REQUEST_TIMEOUT_SECONDS
        )
        # KeyError at startup beats failing on every state change.
        self.channel = settings["SLACK_CHANNEL"]
        self.bot_name = settings.get("SLACK_BOT_NAME")

    def report(self, state):
        logger.debug(
            f"Reporting new state to slack: {'open' if state.is_open else 'closed'}"
        )
        self.client.chat_postMessage(
            channel=self.channel,
            text="{} {}".format("🟢" if state.is_open else "🔴", state_message(state)),
            attachments=[
                {
                    "color": "#9BE564" if state.is_open else "#F95738",
                    "blocks": [
                        {
                            "type": "context",
                            "elements": [
                                {
                                    "type": "plain_text",
                                    "text": formats.date_format(
                                        timezone.localtime(state.created),
                                        "SHORT_DATETIME_FORMAT",
                                    ),
                                }
                            ],
                        },
                    ],
                }
            ],
            username=self.bot_name,
            icon_emoji=":door:",
        )


class EmailReporter(StateReporter):
    """Mails the new state to SETTINGS["RECIPIENTS"] through Django's email backend."""

    def __init__(self, settings):
        super().__init__(settings)
        # KeyError at startup beats failing on every state change.
        self.recipients = list(settings["RECIPIENTS"])

    def report(self, state):
        logger.debug(
            f"Reporting new state to email: {'open' if state.is_open else 'closed'}"
        )
        message = state_message(state)
        changed_at = formats.date_format(
            timezone.localtime(state.created), "SHORT_DATETIME_FORMAT"
        )
        send_mail(
            message,
            f"{message} ({changed_at})",
            settings.DEFAULT_FROM_EMAIL,
            self.recipients,
        )


class HttpReporter(StateReporter):
    def report(self, state):
        logger.debug(
            f"Reporting new state to http: {'open' if state.is_open else 'closed'}"
        )
        specific_url = "OPEN_URL" if state.is_open else "CLOSE_URL"
        if self.settings.get(specific_url, None) is not None:
            requests.get(
                self.settings[specific_url], timeout=REPORTER_REQUEST_TIMEOUT_SECONDS
            )
            return
        # A copy: the settings dict is shared.
        params = {**self.settings.get("PARAMS", {}), "state": "1" if state.is_open else "0"}
        requests.get(
            self.settings["URL"],
            params=params,
            timeout=REPORTER_REQUEST_TIMEOUT_SECONDS,
        )
