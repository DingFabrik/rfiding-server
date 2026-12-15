from rest_framework import viewsets

from access_log.models import AccessLog
from access_log.filters import AccessLogApiFilterSet
from access_log.serializers import AccessLogSerializer

from .base import OAuth2OnlyMixin, filter_by_id_params


class AccessLogViewSet(OAuth2OnlyMixin, viewsets.ReadOnlyModelViewSet):
    queryset = AccessLog.objects.select_related("token", "machine").order_by("-timestamp")
    serializer_class = AccessLogSerializer
    filterset_class = AccessLogApiFilterSet
    ordering_fields = ["timestamp"]

    def get_queryset(self):
        return filter_by_id_params(
            super().get_queryset(),
            self.request.query_params,
            token="token__pk",
            person="token__person__pk",
            machine="machine__pk",
        )
