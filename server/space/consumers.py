import json
import logging

from asgiref.sync import sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.http import HttpRequest

from .api import APISpaceStatusView, FailedSecretThrottle
from .common import aupdate_space_state, aget_current_space_state
from .secret import is_valid_space_secret

logger = logging.getLogger(__name__)


class SpaceStateConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        await self.channel_layer.group_add("space_state", self.channel_name)
        await self.accept()

        await self.send(
            json.dumps({"state": (await aget_current_space_state()).is_open})
        )
        logger.debug("Websocket client connected")

    async def disconnect(self, code):
        await self.channel_layer.group_discard("space_state", self.channel_name)
        logger.debug("websocket client disconnected")
        return await super().disconnect(code)

    async def receive(self, text_data=None, bytes_data=None):
        if (
            text_data is None
            or text_data == ""
            or text_data.lower() == "ping"
            or text_data.lower() == "pong"
        ):
            return
        try:
            json_data = json.loads(text_data)
        except ValueError:
            await self.send(json.dumps({"error": "invalid json"}))
            return
        if not isinstance(json_data, dict):
            await self.send(json.dumps({"error": "invalid message"}))
            return

        if json_data.get("method") == "change_state":
            error = await self.check_secret(json_data.get("secret"))
            if error is not None:
                await self.send(json.dumps({"error": error}))
                await self.close()
                return
            new_state = json_data.get("state")
            if new_state is None:
                await self.send(json.dumps({"error": "missing state"}))
                return
            try:
                await aupdate_space_state(new_state)
            except ValueError as e:
                await self.send(json.dumps({"error": str(e)}))
        else:
            await self.send(json.dumps({"error": "invalid method"}))

    @sync_to_async
    def check_secret(self, secret):
        """The error to answer with, or None for the right secret.

        Wrong secrets count towards the same per-client limit as over HTTP.
        """
        forwarded_for = [
            value.decode("latin1")
            for name, value in self.scope.get("headers", [])
            if name == b"x-forwarded-for"
        ]
        # What DRF's throttles read from a request to identify the client.
        request = HttpRequest()
        request.user = None
        request.META["REMOTE_ADDR"] = (self.scope.get("client") or [None])[0]
        if forwarded_for:
            request.META["HTTP_X_FORWARDED_FOR"] = ",".join(forwarded_for)
        throttle = FailedSecretThrottle()
        if not throttle.allow_request(request, APISpaceStatusView):
            return "too many attempts"
        if not is_valid_space_secret(secret):
            throttle.record_failure()
            return "invalid secret"
        return None

    async def space_state(self, event):
        logger.debug("Sending new state through websocket")
        await self.send(json.dumps({"state": event["state"]}))
