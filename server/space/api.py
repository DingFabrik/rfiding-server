from collections.abc import Mapping

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status, permissions
from rest_framework.throttling import ScopedRateThrottle

from .common import get_current_space_state, update_space_state
from .secret import SECRET_HEADER, is_valid_space_secret


class FailedSecretThrottle(ScopedRateThrottle):
    """Limits wrong secrets per client, so the secret can't be guessed in a loop.

    allow_request() only checks the limit; record_failure() counts a wrong secret.
    """

    def throttle_success(self):
        return True

    def record_failure(self):
        self.history.insert(0, self.now)
        self.cache.set(self.key, self.history, self.duration)


class APISpaceStatusView(APIView):
    """Read the space state, or change it with the shared SPACE_STATE_SECRET.

    To change the state, POST `state` with the secret in the `X-Space-Secret`
    header (or a `secret` body field). Passing `secret`/`state` as GET query
    parameters still works for existing clients but is deprecated, because the
    secret then ends up in proxy and access logs.
    """

    permission_classes = [permissions.AllowAny]
    # Clients authenticate with the shared secret only; session auth would
    # demand a CSRF token from logged-in browsers for no benefit.
    authentication_classes = []
    throttle_scope = "space_state_secret"

    def get(self, request, format=None):
        secret = request.headers.get(SECRET_HEADER, request.GET.get("secret", None))
        if secret is not None:
            return self.change_state(secret, request.GET.get("state", None))
        current_state = get_current_space_state()
        return Response(
            {"open": current_state.is_open, "changed_at": current_state.updated},
            status=status.HTTP_200_OK,
        )

    def post(self, request, format=None):
        # A JSON body may be any value, not only an object.
        data = request.data if isinstance(request.data, Mapping) else {}
        secret = request.headers.get(SECRET_HEADER, data.get("secret", None))
        return self.change_state(secret, data.get("state", None))

    def change_state(self, secret, new_state):
        throttle = FailedSecretThrottle()
        # Checked before the secret: a client over the limit can't try more.
        if not throttle.allow_request(self.request, self):
            self.throttled(self.request, throttle.wait())
        if not is_valid_space_secret(secret):
            throttle.record_failure()
            return Response(
                {"error": "invalid secret"}, status=status.HTTP_403_FORBIDDEN
            )
        if new_state is None:
            return Response(
                {"error": "missing state"}, status=status.HTTP_400_BAD_REQUEST
            )
        try:
            state = update_space_state(new_state)
        except ValueError as e:
            return Response({"error": str(e)}, status=status.HTTP_400_BAD_REQUEST)
        return Response({"open": state.is_open}, status=status.HTTP_200_OK)
