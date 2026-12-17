import json

from odoo import http
from odoo.http import Response, request


class MobileMonitorAPI(http.Controller):

    @http.route(
        "/api/mobile/servers",
        type="http",
        auth="user",
        methods=["GET"],
        readonly=True,
    )
    def get_servers(self, **kwargs):
        fields = [
            "id",
            "host",
            "is_active",
            "last_update",
            "cpu_used_percent",
            "memory_total",
            "memory_used",
            "memory_available",
            "memory_used_percent",
            "disk_sum",
            "disk_capacity",
            "disk_count",
            "critical_disks",
        ]
        records = request.env["telegraf.data"].search_read(
            domain=[],
            fields=fields,
            order="is_active desc, last_update desc, host asc",
        )
        return Response(
            json.dumps(
                {"count": len(records), "data": records},
                ensure_ascii=False,
                default=str,
            ),
            content_type="application/json",
            status=200,
        )
