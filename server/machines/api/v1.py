from rest_framework.response import Response
from rest_framework import status

from .common import check_access_response, BaseAPIView, MachineApiKeyPermission
from access_log.models import LOG_TYPE_BOOTED
from access_log.tasks import log_access
from machines.serializers import duration_milliseconds


class V1MachineApiKeyPermission(MachineApiKeyPermission):
    machine_param = "machine"


class MachineConfigView(BaseAPIView):
    permission_classes = [V1MachineApiKeyPermission]
    required_get_parameters = ["machine"]

    def get(self, request, format=None):
        log_access(self.machine, None, LOG_TYPE_BOOTED)
        return Response(
            {
                "runtimer": duration_milliseconds(self.machine.runtimer),
                "minPower": self.machine.min_power,
                "controlParameter": self.machine.control_parameter if self.machine.control_parameter else "",
            },
            status=status.HTTP_200_OK,
        )


class CheckMachineAccessView(BaseAPIView):
    permission_classes = [V1MachineApiKeyPermission]
    required_get_parameters = ["machine", "tokenUid"]

    def get(self, request, format=None):
        tokenID = request.GET.get("tokenUid", None).lower()

        return check_access_response(self.machine, tokenID)
