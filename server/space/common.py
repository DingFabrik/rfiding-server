import logging

from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync, sync_to_async
from django.conf import settings
from django.utils.module_loading import import_string

from .models import SpaceState

logger = logging.getLogger(__name__)

channel_layer = get_channel_layer()


def load_reporters(configs):
    """The reporters configured in SPACE_REPORTERS: {"TYPE": dotted class path, "SETTINGS": {...}}."""
    return [import_string(config["TYPE"])(config.get("SETTINGS", {})) for config in configs]


state_reporters = load_reporters(getattr(settings, "SPACE_REPORTERS", []))


def get_current_space_state():
    current_state = SpaceState.objects.first()
    if current_state is None:
        return SpaceState(is_open=False)
    return current_state


def parse_state(new_state):
    """True, False, or None if `new_state` isn't a known spelling."""
    return {"1": True, "true": True, "open": True, "0": False, "false": False, "closed": False}.get(
        str(new_state).lower()
    )


def update_space_state(new_state):
    """Raises ValueError for a state parse_state doesn't know."""
    new_state = parse_state(new_state)
    if new_state is None:
        raise ValueError("invalid state")
    current_state = get_current_space_state()
    if new_state == current_state.is_open:
        return current_state
    state = SpaceState.objects.create(is_open=new_state)
    if channel_layer is not None:
        async_to_sync(channel_layer.group_send)(
            "space_state", {"type": "space_state", "state": new_state}
        )
    for reporter in state_reporters:
        # The state is saved already: a failing reporter mustn't fail the change.
        try:
            reporter.report(state)
        except Exception:
            logger.exception("%s could not report the space state", type(reporter).__name__)
    return state


aget_current_space_state = sync_to_async(get_current_space_state)
aupdate_space_state = sync_to_async(update_space_state)
