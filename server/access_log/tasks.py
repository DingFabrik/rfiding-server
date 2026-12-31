from datetime import timedelta
from django.utils import timezone
from celery import shared_task
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
import logging

from .models import (
    AccessLog,
    LOG_TYPE_ENABLED,
    LOG_TYPE_BOOTED,
    LOG_TYPE_DISABLED,
    LOG_TYPE_UNSUCCESSFUL,
    LOG_TYPE_OPENED,
    ACCESS_LOG_TYPES,
)
from machines.models import Machine

logger = logging.getLogger(__name__)

duplicate_seconds_ago = getattr(settings, "ACCESS_LOG_DUPLICATE_SECONDS", 10)
enabled_duration_max_seconds = getattr(
    settings, "ACCESS_LOG_ENABLED_DURATION_MAX_SECONDS", 3600 * 5
)
delete_days = getattr(settings, "ACCESS_LOG_DELETE_DAYS", 0)
anonymize_days = getattr(settings, "ACCESS_LOG_ANONYMIZE_DAYS", 0)


# The machine setting that decides whether a log type is saved.
LOG_TYPE_SETTINGS = {
    LOG_TYPE_BOOTED: "log_booted",
    LOG_TYPE_ENABLED: "log_enabled",
    LOG_TYPE_OPENED: "log_enabled",
    LOG_TYPE_DISABLED: "log_disabled",
    LOG_TYPE_UNSUCCESSFUL: "log_unsuccessful",
}


def is_logged(machine, log_type):
    setting = LOG_TYPE_SETTINGS.get(log_type)
    return setting is None or getattr(machine, setting)


def log_access(machine, token_id, log_type, reason=None, remote=False, user_id=None):
    """Queues save_access_log for an event that happened now.

    Skips the task when `machine` doesn't log this type anyway. The task checks
    again, in case the setting changes before it runs.
    """
    if not is_logged(machine, log_type):
        return
    try:
        save_access_log.delay(
            machine.id,
            token_id,
            log_type,
            timestamp=timezone.now(),
            reason=reason,
            remote=remote,
            user_id=user_id,
        )
    except Exception:
        # The broker is down: losing a log entry beats refusing access.
        logger.exception("Could not queue access log for machine %s", machine.id)


def find_enabling_log(machine, token_id, timestamp):
    """The enabled (or opened) log that a disable at `timestamp` ends, if any.

    That is the last enable of the token (without a token: of the machine),
    unless it was already disabled since. Without a token, an enable too old
    to still be running doesn't count either.
    """
    # Only enables up to the disable: tasks may run out of order, after a later enable.
    enabled_logs = AccessLog.objects.filter(
        machine_id=machine.pk, type__in=ACCESS_LOG_TYPES, timestamp__lte=timestamp
    )
    disabled_logs = AccessLog.objects.filter(machine_id=machine.pk, type=LOG_TYPE_DISABLED)
    if token_id is not None:
        enabled_logs = enabled_logs.filter(token_id=token_id)
        disabled_logs = disabled_logs.filter(token_id=token_id)
    last_enabled_log = enabled_logs.order_by("-timestamp").first()
    if last_enabled_log is None:
        return None
    if token_id is None and timestamp - last_enabled_log.timestamp > timedelta(
        seconds=enabled_duration_max_seconds
    ):
        return None
    # Already ended by an earlier disable: one enable is one session.
    if disabled_logs.filter(
        timestamp__gte=last_enabled_log.timestamp, timestamp__lt=timestamp
    ).exists():
        return None
    return last_enabled_log


@shared_task(
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=600,
    retry_jitter=True,
    max_retries=5,
)
def save_access_log(
    machine, token_id, log_type, timestamp=None, reason=None, remote=False, user_id=None
):
    if not isinstance(machine, Machine):
        machine = Machine.objects.filter(pk=machine).first()
        if machine is None:
            return
    if not is_logged(machine, log_type):
        return
    log_timestamp = timestamp or timezone.now()
    last_enabled_log = None
    if log_type == LOG_TYPE_DISABLED:
        last_enabled_log = find_enabling_log(machine, token_id, log_timestamp)
        if token_id is None and last_enabled_log is not None:
            # Machines don't always say who locked them: it's whoever unlocked them.
            token_id = last_enabled_log.token_id
    # Around the event, not now: the task may run long after it (backlog, retries).
    window = timedelta(seconds=duplicate_seconds_ago)
    if AccessLog.objects.filter(
        machine_id=machine.pk,
        token_id=token_id,
        type=log_type,
        unsuccessful_reason=reason,
        remote=remote,
        user_id=user_id,
        timestamp__range=(log_timestamp - window, log_timestamp + window),
    ).exists():
        return
    enabled_duration = None
    if log_type == LOG_TYPE_DISABLED:
        if last_enabled_log:
            enabled_duration = log_timestamp - last_enabled_log.timestamp
            if enabled_duration.total_seconds() > enabled_duration_max_seconds:
                logger.warning(
                    f"Access log for machine {machine.pk} and token {token_id} has enabled duration greater than {enabled_duration_max_seconds} seconds. Setting to None."
                )
                enabled_duration = None
    AccessLog.objects.create(
        machine_id=machine.pk,
        token_id=token_id,
        type=log_type,
        timestamp=log_timestamp,
        enabled_duration=enabled_duration,
        unsuccessful_reason=reason,
        remote=remote,
        user_id=user_id,
    )


def find_old_access_log(days):
    return AccessLog.objects.filter(timestamp__lt=timezone.now() - timedelta(days=days))


@shared_task
def delete_old_access_log():
    # Zero or less would mean "everything older than now (or later)": all logs.
    if delete_days <= 0:
        raise ImproperlyConfigured("ACCESS_LOG_DELETE_DAYS is not set")
    count = find_old_access_log(delete_days).delete()
    logger.debug(f"Deleted {count} old access log entries")
    return count


@shared_task
def anonymize_old_access_log():
    if anonymize_days <= 0:
        raise ImproperlyConfigured("ACCESS_LOG_ANONYMIZE_DAYS is not set")

    count = find_old_access_log(anonymize_days).update(token=None, user=None)
    logger.debug(f"Anonymized {count} old access log entries")
    return count
