from channels.layers import get_channel_layer
from asgiref.sync import async_to_sync, sync_to_async
from django.conf import settings

from .models import SpaceState

channel_layer = get_channel_layer()

state_reporters = []

if hasattr(settings, "SPACE_REPORTERS"):
    for reporter_conf in settings.SPACE_REPORTERS:
        reporter_path = reporter_conf["TYPE"].split(".")
        module = ".".join(reporter_path[:-1])
        reporter_class_name = reporter_path[-1]
        reporter = getattr(
            __import__(module, fromlist=[reporter_class_name]), reporter_class_name
        )
        reporter_settings = reporter_conf.get("SETTINGS", {})
        state_reporters.append(reporter(reporter_settings))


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
        reporter.report(state)
    return state


aget_current_space_state = sync_to_async(get_current_space_state)
aupdate_space_state = sync_to_async(update_space_state)
