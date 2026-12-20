from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .esphome import bridge
from .models import Machine, MachineConnection


@receiver(post_save, sender=Machine)
@receiver(post_delete, sender=Machine)
def notify_machine_manager(sender, instance, **kwargs):
    """Lets the machine manager reconnect or push the new config right away."""
    if bridge.is_enabled():
        pk = instance.pk
        transaction.on_commit(lambda: bridge.notify_machine_changed(pk))
        # A locker's config lists its compartments.
        parent_pk = instance.parent_id
        if parent_pk is not None:
            transaction.on_commit(lambda: bridge.notify_machine_changed(parent_pk))
        # The primaries' settings carry the links, p.e. only to secondaries that aren't in maintenance.
        for primary_pk in instance.as_secondary_machine.values_list("primary_machine_id", flat=True):
            transaction.on_commit(lambda primary_pk=primary_pk: bridge.notify_machine_changed(primary_pk))


@receiver(post_save, sender=MachineConnection)
@receiver(post_delete, sender=MachineConnection)
def notify_manager_of_link(sender, instance, **kwargs):
    """The primary machine's settings carry its links."""
    if bridge.is_enabled():
        pk = instance.primary_machine_id
        transaction.on_commit(lambda: bridge.notify_machine_changed(pk))
