from django.contrib.auth.mixins import PermissionRequiredMixin
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import render
from django.views import View

from base.utils import get_int_list

from .models import Machine

AUTOCOMPLETE_RESULT_LIMIT = 20


def get_machines(request, term):
    term = term.strip()
    return Machine.objects.filter(Q(name__icontains=term) | Q(hostname__icontains=term))


class QualifyableMachineAutocompleteView(PermissionRequiredMixin, View):
    """Search partial backing the multi-select "qualify person for
    machine(s)" flow - renders matching, qualifiable, not-already-selected
    machines as clickable rows for htmx to swap into the results list."""

    permission_required = "machines.view_machine"

    def get(self, request, person=None):
        if not request.GET.get("term", "").strip():
            # Cleared search box: clear the results instead of "No matches."
            return HttpResponse("")
        machines = get_machines(request, request.GET["term"])
        machines = machines.filter(
            needs_qualification=True, state=Machine.MachineStatus.ACTIVE
        ).exclude(type=Machine.MachineType.LOCK_GROUP)
        machines = machines.exclude(qualified_people__person__id=person)
        machines = machines.exclude(pk__in=get_int_list(request.GET, "machine_ids"))
        machines = machines[:AUTOCOMPLETE_RESULT_LIMIT]
        return render(
            request,
            "qualifyable_machine_results.html",
            {"machines": machines},
        )
