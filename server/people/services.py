from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from .models import Qualification


def instructing_qualifications():
    """Qualifications that let an active person instruct others: instructors, and
    anyone else whose qualification has not expired."""
    return Qualification.objects.filter(
        Q(is_instructor=True)
        | Q(expired__isnull=True)
        & (Q(expires_at__isnull=True) | Q(expires_at__gt=timezone.now())),
        person__is_active=True,
    )


def bulk_qualify(
    *,
    machine=None,
    people=None,
    person=None,
    machines=None,
    promote_instructor=False,
    **fields,
):
    """Create a Qualification for each (person, machine) pair.

    Exactly one of (`machine` + `people`) or (`person` + `machines`) must be
    given - the fixed side plus the iterable of the other side selected in
    the multi-select qualify form. `**fields` (permission_level, comment, ...)
    is applied to every Qualification created. Existing pairs are left alone
    (`get_or_create`) rather than raising the model's unique constraint - a
    stale/duplicate selection is silently skipped.

    `promote_instructor` also makes `instructed_by` an instructor on those of the
    machines they are qualified for.
    """
    if people is not None:
        pairs = [(person_obj, machine) for person_obj in people]
    else:
        pairs = [(person, machine_obj) for machine_obj in machines]

    # get_or_create rather than bulk_create so auditlog's save signals fire.
    qualifications = []
    with transaction.atomic():
        for person_obj, machine_obj in pairs:
            qualification, _created = Qualification.objects.get_or_create(
                person=person_obj, machine=machine_obj, defaults=fields
            )
            qualifications.append(qualification)
        if promote_instructor and fields.get("instructed_by"):
            for qualification in instructing_qualifications().filter(
                person=fields["instructed_by"],
                machine__in=[machine_obj for _person, machine_obj in pairs],
                is_instructor=False,
            ):
                qualification.is_instructor = True
                qualification.save(update_fields=["is_instructor", "updated"])
    return qualifications
