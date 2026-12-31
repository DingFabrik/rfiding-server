import datetime
import hmac
import logging
import re
from collections.abc import Mapping

from rest_framework.views import APIView
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError, NotFound, PermissionDenied
from django.db.models import Q
from django.conf import settings
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import transaction

from machines.esphome.protocol import ACTION_ENABLE, ACTION_OPEN_COMPARTMENT
from machines.models import Machine, PERMISSION_LEVELS
from machines.serializers import MachineConfigSerializer
from holidays.utils import is_today_holiday
from tokens.models import Token, UnknownToken, BlacklistedToken
from access_log.tasks import log_access
from access_log.models import (
    LOG_TYPE_DISABLED,
    LOG_TYPE_ENABLED,
    LOG_TYPE_UNSUCCESSFUL,
    LOG_TYPE_OPENED,
    UnsuccessfulReason,
)
from people.models import Qualification
from space.models import SpaceState

logger = logging.getLogger(__name__)


def formatted_mac(mac_address):
    if mac_address is None:
        return None
    if not isinstance(mac_address, str):
        raise ValidationError("mac_address must be a string")
    if ":" not in mac_address:
        return ":".join(
            mac_address[i : i + 2].lower() for i in range(0, len(mac_address), 2)
        )
    return mac_address.lower()


class BaseAPIView(APIView):
    required_get_parameters = None
    required_post_parameters = None

    def get_machine(self, mac_address):
        if mac_address is None:
            raise NotFound("Machine does not exist")
        try:
            return Machine.objects.get(
                ~Q(state=Machine.MachineStatus.INACTIVE),
                mac_address=mac_address
            )
        except Machine.DoesNotExist:
            raise NotFound("Machine does not exist") from None
        except Machine.MultipleObjectsReturned:
            raise NotFound("Machine does not exist") from None

    def initial(self, request, *args, **kwargs):
        # A JSON body may be any value; everything below expects an object.
        if not isinstance(request.data, Mapping):
            raise ValidationError("Expected an object")
        method = request.method.lower()
        required = getattr(self, f"required_{method}_parameters", None) or []
        source = request.data if method == "post" else request.GET
        for param in required:
            if source.get(param, None) is None:
                raise ValidationError(f"Missing {param}")
        super().initial(request, *args, **kwargs)


class MachineApiKeyPermission(permissions.BasePermission):
    """Requires a matching Api-Key header when the machine has an api_key set.

    If the machine has no api_key configured, unauthenticated access is
    allowed unless ENFORCE_API_KEYS is set.
    """

    machine_param = "mac_address"

    def has_permission(self, request, view):
        mac_address = formatted_mac(
            request.GET.get(
                self.machine_param, request.data.get(self.machine_param, None)
            )
        )
        view.machine = view.get_machine(mac_address)
        api_key = view.machine.api_key
        if api_key:
            provided_key = request.headers.get("Api-Key")
            return provided_key is not None and hmac.compare_digest(
                provided_key, api_key
            )
        return not getattr(settings, "ENFORCE_API_KEYS", False)


class AccessFailureMixin:
    """Carries why an access check failed, so the caller can log it."""

    def __init__(self, detail, reason, token_id=None):
        super().__init__(detail)
        self.reason = reason
        self.token_id = token_id


class AccessDenied(AccessFailureMixin, PermissionDenied):
    pass


class AccessNotFound(AccessFailureMixin, NotFound):
    pass


def check_space_open(permission_level, token_id):
    if permission_level == PERMISSION_LEVELS[0][0]:
        space_state = SpaceState.objects.first()
        if space_state is not None and not space_state.is_open:
            raise AccessDenied(
                "Space is closed", UnsuccessfulReason.SPACE_CLOSED, token_id
            )


# The tag types the firmware reports (components/hardware/rfid_pn532_i2c.yaml)
TAG_TYPES = ("mifare_classic", "type_2", "unknown")
FULL_UID = re.compile(r"[0-9a-f]{14}|[0-9a-f]{20}")
# Readers send tag IDs in hex. Anything else is not stored: the unknown token
# pages put the serial into URLs, which "", "/" and the like would break.
HEX_ID = re.compile(r"[0-9a-f]+")


def match_token(queryset, token_id):
    """Narrows queryset to the token with serial token_id.

    While TOKEN_ID_LEGACY_LENGTH is set, a token ID and a serial also match if
    the shorter one has that length and starts the longer one: old firmware
    sends only the start of longer tag UIDs. An exact match always wins, and a
    start that matches several tokens matches none.
    """
    exact = queryset.filter(serial=token_id)
    legacy_length = getattr(settings, "TOKEN_ID_LEGACY_LENGTH", None)
    if not legacy_length or exact.exists():
        return exact
    if len(token_id) > legacy_length:
        partial = queryset.filter(serial=token_id[:legacy_length])
    elif len(token_id) == legacy_length:
        partial = queryset.filter(serial__startswith=token_id)
    else:
        return exact
    ids = list(partial.values_list("id", flat=True)[:2])
    if len(ids) > 1:
        logger.warning("Token ID %s matches several tokens, refusing it", token_id)
    if len(ids) != 1:
        return queryset.none()
    return queryset.filter(id=ids[0])


def upgrade_legacy_serial(token_pk, serial, token_id):
    """Stores the full tag UID for a token enrolled with the short ID of old firmware.

    Once every token has its full UID, TOKEN_ID_LEGACY_LENGTH can be turned off.
    """
    # Only the full UIDs firmware sends (7 or 10 bytes in hex), so a made-up ID
    # sent to the API can't take a token over
    if len(token_id) <= len(serial) or not FULL_UID.fullmatch(token_id):
        return
    token = Token.objects.get(pk=token_pk)
    token.serial = token_id
    # save() so the audit log records the change
    token.save(update_fields=["serial", "updated"])
    logger.info("Stored the full ID %s for token %s", token_id, serial)


def check_tag_type(token, tag_type):
    """Refuses a tag whose type differs from the one first seen with its UID.

    A copy that only has the UID usually reports a different type. The type is
    learned on the first check that reports one; old firmware doesn't send it.
    """
    # Anything else isn't from our firmware; ignore it rather than store it
    if tag_type not in TAG_TYPES:
        return
    if not token["tag_type"]:
        Token.objects.filter(pk=token["id"]).update(tag_type=tag_type)
        return
    if token["tag_type"] != tag_type:
        logger.warning(
            "Token %s reported as %s, but known as %s",
            token["serial"],
            tag_type,
            token["tag_type"],
        )
        raise AccessDenied(
            "No Access!", UnsuccessfulReason.TAG_TYPE_MISMATCH, token["id"]
        )


def log_machine_enabled(machine, token_id, **kwargs):
    opens = machine.type in (Machine.MachineType.LOCK, Machine.MachineType.COMPARTMENT)
    log_access(machine, token_id, LOG_TYPE_OPENED if opens else LOG_TYPE_ENABLED, **kwargs)


def log_remote_command(machine, command, compartment_id, user):
    """Logs a command sent through the website or API, if it enabled the machine.

    `user` is anonymous (or None, for an OAuth2 client without a user) if the
    request only had a control key.
    """
    if command == ACTION_OPEN_COMPARTMENT:
        machine = machine.children.filter(compartment_id=str(compartment_id)).first() or machine
    elif command != ACTION_ENABLE:
        return
    log_machine_enabled(machine, None, remote=True, user_id=user.pk if user else None)


def check_access(machine, tokenID, compartmentID=None, tag_type=None):
    checked_machine = machine
    if compartmentID is not None:
        try:
            checked_machine = machine.children.exclude(
                state=Machine.MachineStatus.INACTIVE
            ).get(compartment_id=compartmentID)
        except Machine.DoesNotExist:
            raise AccessNotFound(
                "Machine does not exist", UnsuccessfulReason.UNKNOWN_COMPARTMENT
            ) from None
    if checked_machine.type == "lock_group":
        raise AccessDenied("Machine is a lock group", UnsuccessfulReason.LOCK_GROUP)
    if checked_machine.type == Machine.MachineType.SECONDARY:
        # Secondary machines are switched by their buttons or their primary machines.
        raise AccessDenied("Machine is a secondary machine", UnsuccessfulReason.SECONDARY)
    if not checked_machine.allowed_on_holidays and is_today_holiday():
        raise AccessDenied(
            "Machine is restricted on holidays", UnsuccessfulReason.HOLIDAY
        )
    end_time = Machine.get_valid_end_time_for_machine(checked_machine.id)
    if end_time is None:
        raise AccessDenied("Machine is restricted", UnsuccessfulReason.OUTSIDE_HOURS)

    try:
        # Matched among all current tokens first, so a deactivated token's exact
        # serial can't fall through to another token by prefix
        token = match_token(Token.objects.filter(archived=None), tokenID).filter(
            is_active=True, person__is_active=True
        ).values(
            "id", "serial", "tag_type", "person__id", "person__is_system_maintainer"
        ).get()
    except Token.DoesNotExist:
        serial_max_length = Token._meta.get_field("serial").max_length
        if (
            len(tokenID) <= serial_max_length
            and HEX_ID.fullmatch(tokenID)
            and not match_token(BlacklistedToken.objects.all(), tokenID).exists()
        ):
            UnknownToken.objects.get_or_create(serial=tokenID, machine_id=checked_machine.id)
        # The token may exist but be archived/deactivated or belong to an inactive person.
        # Either way the caller gets the same 403 "No Access!" as for a known token
        # without access, so the API can't be used to probe which serials exist.
        # The precise reason is still written to the access log.
        inactive_token_id = (
            match_token(Token.objects.all(), tokenID)
            .values_list("id", flat=True)
            .first()
        )
        if inactive_token_id is not None:
            raise AccessDenied(
                "No Access!", UnsuccessfulReason.INACTIVE_TOKEN, inactive_token_id
            ) from None
        raise AccessDenied("No Access!", UnsuccessfulReason.UNKNOWN_TOKEN) from None
    check_tag_type(token, tag_type)
    upgrade_legacy_serial(token["id"], token["serial"], tokenID)

    def log_enabled():
        log_machine_enabled(checked_machine, token["id"])

    if checked_machine.needs_qualification:
        person = token["person__id"]
        qualifications = Qualification.objects.filter(
                machine=checked_machine.id, person=person
            )
        if checked_machine.state == Machine.MachineStatus.MAINTENANCE:
            qualifications = qualifications.filter(is_maintainer=True)
        qualification = (
            qualifications
            .order_by()
            .first()
        )
        is_maintainer_bypass = False
        if qualification is None:
            denied_reason = UnsuccessfulReason.NOT_QUALIFIED
        elif qualification.permission_level == PERMISSION_LEVELS[2][0]:
            denied_reason = UnsuccessfulReason.QUALIFICATION_BLOCKED
        # Not only `expired`: mark_used() would undo an expiry the job hasn't stored yet.
        elif qualification.is_expired():
            denied_reason = UnsuccessfulReason.QUALIFICATION_EXPIRED
        else:
            denied_reason = None
        if denied_reason is not None:
            if checked_machine.state == Machine.MachineStatus.MAINTENANCE:
                if not token["person__is_system_maintainer"]:
                    raise AccessDenied(
                        "Machine in maintenance",
                        UnsuccessfulReason.MAINTENANCE,
                        token["id"],
                    )
                is_maintainer_bypass = True
            else:
                raise AccessDenied("No Access!", denied_reason, token["id"])

        if not is_maintainer_bypass:
            check_space_open(qualification.permission_level, token["id"])
            # Already loaded - saves mark_used() fetching it again.
            qualification.machine = checked_machine
            with transaction.atomic():
                qualification.mark_used()
                transaction.on_commit(log_enabled)
        else:
            log_enabled()
    else:
        if (
            checked_machine.state == Machine.MachineStatus.MAINTENANCE
            and not token["person__is_system_maintainer"]
        ):
            raise AccessDenied(
                "Machine in maintenance", UnsuccessfulReason.MAINTENANCE, token["id"]
            )
        if checked_machine.permission_level == PERMISSION_LEVELS[2][0]:
            raise AccessDenied(
                "No Access!", UnsuccessfulReason.MACHINE_BLOCKED, token["id"]
            )
        check_space_open(checked_machine.permission_level, token["id"])
        log_enabled()

    now = datetime.datetime.now()
    return {
        "access": 1,
        "workingtime": int(
            (datetime.datetime.combine(now, end_time) - now).total_seconds()
        ),
        "end_time": datetime.datetime.combine(now, end_time).strftime("%H:%M:%S"),
    }


def run_access_check(machine, tokenID, compartmentID=None, tag_type=None):
    """Runs check_access and returns (http_status, data).

    Denied attempts are written to the access log together with the reason.
    Shared by the HTTP API and the ESPHome native API.
    """
    was_successful = False
    reason = UnsuccessfulReason.INTERNAL_ERROR
    token_id = None
    try:
        return_data = check_access(machine, tokenID, compartmentID, tag_type)
        was_successful = True
        return status.HTTP_200_OK, return_data
    except PermissionDenied as e:
        reason = getattr(e, "reason", reason)
        token_id = getattr(e, "token_id", None)
        return status.HTTP_403_FORBIDDEN, {"error": str(e), "access": 0}
    except NotFound as e:
        reason = getattr(e, "reason", reason)
        token_id = getattr(e, "token_id", None)
        return status.HTTP_404_NOT_FOUND, {"error": str(e), "access": 0}
    except Exception:
        logger.exception("Unexpected error checking access for machine %s", machine.pk)
        return status.HTTP_403_FORBIDDEN, {"error": "Internal error", "access": 0}
    finally:
        if not was_successful:
            log_access(machine, token_id, LOG_TYPE_UNSUCCESSFUL, reason=reason)


def check_access_response(
    machine, tokenID, compartmentID=None, tag_type=None, nonce=None
):
    """Runs check_access and turns the outcome into an API response."""
    status_code, data = run_access_check(machine, tokenID, compartmentID, tag_type)
    if nonce is not None:
        # Lets the machine tell this response from a late or replayed one.
        data["nonce"] = nonce
    return Response(data, status=status_code)


def configured_compartments(queryset):
    """The compartments of `queryset` that have a compartment ID."""
    return queryset.exclude(Q(compartment_id__isnull=True) | Q(compartment_id=""))


def machine_config(machine):
    """The configuration a machine loads from the server."""
    config = {
        "runtimer": machine.runtimer,
        "minPower": machine.min_power,
        "display_time_countdown": machine.display_time_countdown,
        "display_power_consumption": machine.display_power_consumption,
        "link_relays": machine.link_relays,
    }
    if machine.type == Machine.MachineType.LOCK_GROUP:
        compartments = getattr(machine, "prefetched_compartments", None)
        if compartments is None:
            compartments = configured_compartments(machine.children.all())
        config["compartments"] = compartments
    return MachineConfigSerializer(config).data


def update_reported_machine_info(machine, data):
    """Stores the ip address and firmware version a machine reports about itself.

    Values our firmware can't send (not an IP address, too long, not text) are ignored:
    the machine manager connects to the stored address.
    """
    changed_fields = []
    for name in ("ip_address", "firmware_version"):
        value = data.get(name)
        if not value or not isinstance(value, str):
            continue
        try:
            value = Machine._meta.get_field(name).clean(value, machine)
        except DjangoValidationError:
            logger.warning("Ignoring the %s %r reported by %s", name, value[:100], machine)
            continue
        if getattr(machine, name) != value:
            setattr(machine, name, value)
            changed_fields.append(name)
    if changed_fields:
        machine.save(update_fields=[*changed_fields, "updated"])
    return changed_fields


def log_machine_disabled(machine, compartmentID=None, tokenID=None):
    """Logs that a machine (or one of its compartments) was locked again.

    Without a token, or with one that isn't known, the disable is attributed to
    whoever enabled the machine last.
    """
    if compartmentID is not None:
        try:
            machine = machine.children.get(compartment_id=compartmentID)
        except Machine.DoesNotExist:
            raise NotFound("Machine does not exist") from None
    token_id = None
    if tokenID:
        token_id = (
            match_token(Token.objects.all(), tokenID.lower())
            .values_list("id", flat=True)
            .first()
        )
    log_access(machine, token_id, LOG_TYPE_DISABLED)
