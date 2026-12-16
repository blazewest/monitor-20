import hmac
import json
import logging
from datetime import datetime, timezone

from odoo import http
from odoo.http import request, Response

_logger = logging.getLogger(__name__)


# Keep these disabled for the normal monitoring path. Both options increase
# payload processing and database write volume substantially.
STORE_RAW_METRICS = False
STORE_EXTENDED_FIELDS = False

_SIMPLE_TYPES = (str, int, float, bool)


class TelegrafDataController(http.Controller):

    # ------------------------------------------------------------------
    # HTTP helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _response(data, status=200):
        return Response(
            json.dumps(data, ensure_ascii=False, default=str),
            status=status,
            content_type="application/json; charset=utf-8",
        )

    @staticmethod
    def _check_api_token():
        expected = request.env["ir.config_parameter"].sudo().get_str(
            "telegraf.api_token", ""
        )
        received = request.httprequest.headers.get("Authorization", "").strip()
        return bool(expected and received and hmac.compare_digest(received, expected))

    @staticmethod
    def _extract_metrics(data):
        if isinstance(data, list):
            raw_metrics = data
        elif isinstance(data, dict):
            raw_metrics = data.get("metrics", [])
        else:
            return []

        if not isinstance(raw_metrics, list):
            return []

        # Discard malformed entries once, rather than checking them in every
        # processing stage.
        return [item for item in raw_metrics if isinstance(item, dict)]

    # ------------------------------------------------------------------
    # Small conversion helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _number(value, default=0.0):
        try:
            return float(value) if value is not None else default
        except (TypeError, ValueError, OverflowError):
            return default

    @classmethod
    def _integer(cls, value, default=0):
        try:
            return int(value) if value is not None else default
        except (TypeError, ValueError, OverflowError):
            return default

    @staticmethod
    def _safe_field_name(value):
        return "".join(
            char if char.isalnum() else "_"
            for char in str(value).lower()
        ).strip("_")

    @staticmethod
    def _to_odoo_datetime(value, fallback):
        """Convert ISO-8601 or Unix timestamps to Odoo's naive UTC datetime."""
        if isinstance(value, datetime):
            parsed = value
        elif isinstance(value, (int, float)):
            numeric = float(value)
            # Accept seconds, milliseconds, microseconds, or nanoseconds.
            if numeric >= 1e18:
                numeric /= 1e9
            elif numeric >= 1e15:
                numeric /= 1e6
            elif numeric >= 1e12:
                numeric /= 1e3
            try:
                parsed = datetime.fromtimestamp(numeric, tz=timezone.utc)
            except (ValueError, OverflowError, OSError):
                return fallback
        elif isinstance(value, str) and value.strip():
            text = value.strip()
            try:
                # Telegraf/Windows timestamps commonly end in Z.
                parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
            except ValueError:
                try:
                    numeric = float(text)
                    return TelegrafDataController._to_odoo_datetime(numeric, fallback)
                except (TypeError, ValueError, OverflowError):
                    return fallback
        else:
            return fallback

        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed

    @classmethod
    def _metric_datetime(cls, metric, fallback):
        return cls._to_odoo_datetime(metric.get("timestamp"), fallback)

    @classmethod
    def _filter_model_values(cls, model, values):
        fields = model._fields
        return {key: value for key, value in values.items() if key in fields}

    # ------------------------------------------------------------------
    # One-pass parsing
    # ------------------------------------------------------------------

    def _prepare_batch(self, metrics, model_fields, now_utc):
        """Read every metric once and prepare all Odoo values in memory."""
        machine_id = None
        host_name = None

        main_values = {}
        disk_by_device = {}
        http_errors = {}
        login_values = []

        lan_ips = set()
        legacy_disk_count = 0
        legacy_disk_critical = 0
        legacy_disk_total_gb = 0.0
        legacy_disk_used_gb = 0.0
        legacy_disk_max_used = 0.0
        legacy_http_urls = set()
        legacy_http_error_urls = set()
        has_disk_summary = False
        has_http_summary = False
        legacy_security_seen = False
        legacy_login_failures = 0
        legacy_account_events = 0
        legacy_security_counts = {}

        for metric in metrics:
            tags = metric.get("tags")
            fields = metric.get("fields")
            if not isinstance(tags, dict):
                tags = {}
            if not isinstance(fields, dict):
                fields = {}
            name = metric.get("name") or ""

            if not machine_id:
                machine_id = tags.get("machine_id")
            if not host_name:
                host_name = tags.get("host")

            metric_time = self._metric_datetime(metric, now_utc)

            # CPU: Telegraf supplies cpu_used_percent after Starlark processing.
            if name == "cpu":
                if "cpu_used_percent" in fields:
                    main_values["cpu_used_percent"] = self._number(
                        fields.get("cpu_used_percent")
                    )
                elif "usage_user" in fields or "usage_system" in fields:
                    # Compatibility with the previous telegraf.conf.
                    main_values["cpu_used_percent"] = (
                        self._number(fields.get("usage_user"))
                        + self._number(fields.get("usage_system"))
                    )

                for source, target in (
                    ("usage_user", "cpu_usage_user"),
                    ("usage_system", "cpu_usage_system"),
                    ("usage_idle", "cpu_usage_idle"),
                ):
                    if source in fields:
                        main_values[target] = self._number(fields.get(source))

            # Memory: all values are GB after Telegraf processing.
            elif name == "mem":
                for source, target in (
                    ("memory_total_gb", "memory_total"),
                    ("memory_used_gb", "memory_used"),
                    ("memory_available_gb", "memory_available"),
                    ("memory_used_percent", "memory_used_percent"),
                ):
                    if source in fields:
                        main_values[target] = self._number(fields.get(source))

                # Preserve the unit used by the existing Odoo field:
                # memory_free remains bytes, as in the original controller.
                if "memory_free_bytes" in fields:
                    main_values["memory_free"] = self._number(
                        fields.get("memory_free_bytes")
                    )
                elif "free" in fields:
                    main_values["memory_free"] = self._number(fields.get("free"))
                if "memory_free_gb" in fields:
                    main_values["memory_free_gb"] = self._number(
                        fields.get("memory_free_gb")
                    )

            # Preserve the original swap_total/used/free byte units. Telegraf
            # also supplies optional GB fields for models that define them.
            elif name == "swap":
                for source, target in (
                    ("total", "swap_total"),
                    ("used", "swap_used"),
                    ("free", "swap_free"),
                    ("used_percent", "swap_used_percent"),
                    ("total_gb", "swap_total_gb"),
                    ("used_gb", "swap_used_gb"),
                    ("free_gb", "swap_free_gb"),
                ):
                    if source in fields:
                        main_values[target] = self._number(fields.get(source))

            elif name == "system":
                for source, target in (
                    ("n_cpus", "n_cpus"),
                    ("uptime", "uptime"),
                    ("n_users", "n_users"),
                ):
                    if source in fields:
                        main_values[target] = self._integer(fields.get(source))

            # Aggregated disk summary from Telegraf basicstats.
            elif name == "disk_summary":
                has_disk_summary = True
                if "disk_count_sum" in fields:
                    main_values["disk_count"] = self._integer(fields.get("disk_count_sum"))
                if "critical_disks_sum" in fields:
                    main_values["critical_disks"] = self._integer(fields.get("critical_disks_sum"))
                if "disk_total_gb_sum" in fields:
                    main_values["disk_sum"] = self._number(fields.get("disk_total_gb_sum"))
                if "disk_used_gb_sum" in fields:
                    main_values["disk_capacity"] = self._number(fields.get("disk_used_gb_sum"))
                if "disk_used_percent_max" in fields:
                    main_values["disk_max_used_percent"] = self._number(
                        fields.get("disk_used_percent_max")
                    )

            # Per-volume details are retained for history, not for summary math.
            # IMPORTANT: Odoo never converts bytes to GB. Telegraf must send
            # total_gb/used_gb/free_gb explicitly. Raw total/used/free are bytes
            # and must never be used as fallback values here.
            # Per-volume details. Chấp nhận cả GB (config mới) và bytes (config cũ).
            elif name in ("disk_detail", "disk"):
                device = tags.get("device")
                if device:
                    has_gb = all(
                        key in fields and fields.get(key) is not None
                        for key in ("total_gb", "used_gb", "free_gb")
                    )
                    has_bytes = all(
                        key in fields and fields.get(key) is not None
                        for key in ("total", "used", "free")
                    )

                    if has_gb:
                        total_gb = self._number(fields.get("total_gb"))
                        used_gb = self._number(fields.get("used_gb"))
                        free_gb = self._number(fields.get("free_gb"))
                    elif has_bytes:
                        gb = 1024.0 ** 3
                        total_gb = self._number(fields.get("total")) / gb
                        used_gb = self._number(fields.get("used")) / gb
                        free_gb = self._number(fields.get("free")) / gb
                        _logger.info(
                            "Disk metric: byte-to-GB fallback | device=%s", device
                        )
                    else:
                        _logger.warning(
                            "Disk metric ignored: no size fields | "
                            "machine_id=%s | device=%s | fields=%s",
                            machine_id or tags.get("machine_id"),
                            device, sorted(fields.keys()),
                        )
                        continue

                    used_percent = self._number(fields.get("used_percent"))

                    disk_by_device[str(device)] = {
                        "device": str(device),
                        "total": total_gb,
                        "used": used_gb,
                        "free": free_gb,
                        "used_percent": used_percent,
                        "timestamp": metric_time,
                    }

                    # Legacy fallback (chỉ dùng khi không có disk_summary)
                    if not has_disk_summary:
                        legacy_disk_count += 1
                        legacy_disk_total_gb += total_gb
                        legacy_disk_used_gb += used_gb
                        legacy_disk_max_used = max(legacy_disk_max_used, used_percent)

                        disk_critical = self._integer(fields.get("disk_critical_count"), 0)
                        if disk_critical > 0 or used_percent > 80.0:
                            legacy_disk_critical += 1

            # Aggregated HTTP health summary from Telegraf basicstats.
            elif name == "http_summary":
                has_http_summary = True
                if "web_count_sum" in fields:
                    main_values["web_count"] = self._integer(fields.get("web_count_sum"))
                if "web_error_count_sum" in fields:
                    main_values["web_error_count"] = self._integer(
                        fields.get("web_error_count_sum")
                    )

            # Store only failed HTTP checks. Success metrics are removed in Telegraf.
            elif name in ("http_error_detail", "http_response", "http_response_detail"):
                url = tags.get("server") or tags.get("url")
                code = self._integer(fields.get("http_response_code"), 0)
                if url:
                    # The new pipeline sends only failed details; only the old
                    # full-response metrics can be used for local URL counting.
                    if name in ("http_response", "http_response_detail"):
                        legacy_http_urls.add(url)
                    if not (200 <= code < 400):
                        if name in ("http_response", "http_response_detail"):
                            legacy_http_error_urls.add(url)
                        http_errors[url] = {
                            "url": url,
                            "response_time": self._number(fields.get("response_time")),
                            "http_response_code": code,
                            "content_length": self._integer(fields.get("content_length")),
                            "result_type": fields.get("result_type") or "Unknown",
                            "timestamp": metric_time,
                        }

            # Aggregated security counts arrive on the 5-minute heartbeat.
            elif name == "security_summary":
                counts = {}
                for event_id in ("4625", "4720", "4722", "4723"):
                    field_name = "event_%s_count_sum" % event_id
                    if field_name in fields:
                        counts[event_id] = self._integer(fields.get(field_name))

                if "login_failure_count_sum" in fields:
                    main_values["login_failure_count"] = self._integer(
                        fields.get("login_failure_count_sum")
                    )
                if "account_event_count_sum" in fields:
                    main_values["account_event_count"] = self._integer(
                        fields.get("account_event_count_sum")
                    )
                if counts:
                    main_values["security_event_counts_json"] = json.dumps(
                        counts, ensure_ascii=False, separators=(",", ":")
                    )

            # New config sends only detailed 4625 records under this name.
            elif name == "login_failure_detail":
                login_values.append(self._build_login_values(fields, metric_time, now_utc))

            # Compatibility with the previous config: count and save in one pass.
            elif name in ("win_eventlog", "win_eventlog_detail"):
                legacy_security_seen = True
                event_id = str(tags.get("EventID", fields.get("EventID", "")))
                event_count = self._integer(fields.get("event_count"), 1)
                if event_id == "4625":
                    legacy_login_failures += event_count
                    login_values.append(self._build_login_values(fields, metric_time, now_utc))
                elif event_id in ("4720", "4722", "4723"):
                    legacy_account_events += event_count
                if event_id:
                    legacy_security_counts[event_id] = (
                        legacy_security_counts.get(event_id, 0) + event_count
                    )

            elif name == "ip_wan":
                ip_wan = tags.get("ip", "")
                if ip_wan and ip_wan.lower() != "unknown":
                    main_values["ip_wan"] = ip_wan

            elif name == "ip_lan":
                ip_lan = tags.get("ip", "")
                if ip_lan and ip_lan.lower() != "unknown":
                    lan_ips.add(ip_lan)

            # Optional compatibility switch for previously defined custom fields.
            if STORE_EXTENDED_FIELDS:
                safe_metric = self._safe_field_name(name)
                for field_name, value in fields.items():
                    if isinstance(value, _SIMPLE_TYPES):
                        key = "telegraf_%s_%s" % (
                            safe_metric, self._safe_field_name(field_name)
                        )
                        if key in model_fields:
                            main_values[key] = value

        # Apply legacy calculations only when the corresponding new summary
        # metric was not received. This avoids counting both detail and summary.
        if not has_disk_summary and legacy_disk_count:
            main_values.update({
                "disk_count": legacy_disk_count,
                "critical_disks": legacy_disk_critical,
                "disk_sum": legacy_disk_total_gb,
                "disk_capacity": legacy_disk_used_gb,
                "disk_max_used_percent": legacy_disk_max_used,
            })

        if not has_http_summary and legacy_http_urls:
            main_values["web_count"] = len(legacy_http_urls)
            main_values["web_error_count"] = len(legacy_http_error_urls)

        if legacy_security_seen:
            main_values["login_failure_count"] = legacy_login_failures
            main_values["account_event_count"] = legacy_account_events
            main_values["security_event_counts_json"] = json.dumps(
                legacy_security_counts, ensure_ascii=False, separators=(",", ":")
            )

        if lan_ips:
            main_values["ip_lan"] = ", ".join(sorted(lan_ips))

        return {
            "machine_id": machine_id,
            "host": host_name or machine_id,
            "main_values": main_values,
            "disk_values": list(disk_by_device.values()),
            "http_errors": list(http_errors.values()),
            "login_values": login_values,
        }

    @classmethod
    def _build_login_values(cls, fields, metric_time, now_utc):
        login_date = cls._to_odoo_datetime(fields.get("TimeCreated"), metric_time)
        return {
            "login_date": login_date,
            "username": fields.get("Data_TargetUserName") or "Unknown",
            "ip_address": fields.get("Data_IpAddress") or "Unknown",
            "status": "failure",
            "failure_reason": fields.get("Data_FailureReason") or "",
            "process_name": fields.get("ProcessName") or "",
            "logon_type": fields.get("Data_LogonType") or "",
            "event_id": "4625",
            "logon_domain": fields.get("Data_SubjectDomainName") or "",
            "timestamp": now_utc,
        }

    # ------------------------------------------------------------------
    # Database persistence: one main write + batched child writes
    # ------------------------------------------------------------------

    def _save_disk_history(self, telegraf_data, disk_values):
        if not disk_values:
            return 0

        disk_model = request.env["telegraf.disk"].sudo()
        values_list = []
        for values in disk_values:
            row = dict(values)
            row["telegraf_data_id"] = telegraf_data.id
            values_list.append(self._filter_model_values(disk_model, row))

        values_list = [values for values in values_list if values]
        if values_list:
            disk_model.create(values_list)
        return len(values_list)

    def _save_http_errors(self, telegraf_data, errors):
        if not errors:
            return 0

        model = request.env["telegraf.http_response_notification"].sudo()
        values_by_url = {}
        for values in errors:
            row = dict(values)
            row["telegraf_data_id"] = telegraf_data.id
            filtered = self._filter_model_values(model, row)
            if filtered and row.get("url"):
                values_by_url[row["url"]] = filtered

        if not values_by_url:
            return 0

        urls = list(values_by_url)
        existing = model.search([
            ("telegraf_data_id", "=", telegraf_data.id),
            ("url", "in", urls),
        ])
        existing_by_url = {record.url: record for record in existing}

        create_values = []
        updated = 0
        for url, values in values_by_url.items():
            record = existing_by_url.get(url)
            if record:
                record.write(values)
                updated += 1
            else:
                create_values.append(values)

        if create_values:
            model.create(create_values)
        return updated + len(create_values)

    def _save_login_attempts(self, telegraf_data, login_values):
        if not login_values:
            return 0

        model = request.env["login.attempt"].sudo()
        values_list = []
        for values in login_values:
            row = dict(values)
            row["telegraf_data_id"] = telegraf_data.id
            filtered = self._filter_model_values(model, row)
            if filtered:
                values_list.append(filtered)

        if values_list:
            model.create(values_list)
        return len(values_list)

    # ------------------------------------------------------------------
    # Main endpoint
    # ------------------------------------------------------------------

    @http.route(
        "/telegraf/data",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def receive_telegraf_data(self, **kwargs):
        if not self._check_api_token():
            return self._response({
                "status": "unauthorized",
                "message": "API Token không hợp lệ",
            }, 401)

        data = request.httprequest.get_json(silent=True)
        if data is None:
            return self._response({
                "status": "invalid_json",
                "message": "Dữ liệu JSON không hợp lệ",
            }, 400)

        metrics = self._extract_metrics(data)
        if not metrics:
            return self._response({
                "status": "empty_metrics",
                "message": "Không có dữ liệu metric hợp lệ",
            }, 400)

        now_utc = datetime.now(timezone.utc).replace(tzinfo=None)
        telegraf_model = request.env["telegraf.data"].sudo()
        batch = self._prepare_batch(metrics, telegraf_model._fields, now_utc)

        machine_id = batch["machine_id"]
        if not machine_id:
            return self._response({
                "status": "missing_machine_id",
                "message": "Không tìm thấy machine_id trong tags",
            }, 400)

        main_values = dict(batch["main_values"])
        main_values.update({
            "machine_id": machine_id,
            "host": batch["host"] or machine_id,
        })

        if STORE_RAW_METRICS and "telegraf_metrics_json" in telegraf_model._fields:
            main_values["telegraf_metrics_json"] = json.dumps(
                metrics, ensure_ascii=False, separators=(",", ":"), default=str
            )

        main_values = self._filter_model_values(telegraf_model, main_values)

        # One lookup per received batch. Ensure machine_id has a database index
        # (and preferably a unique constraint) in the telegraf.data model.
        telegraf_data = telegraf_model.search(
            [("machine_id", "=", machine_id)], limit=1
        )

        if telegraf_data:
            telegraf_data.write(main_values)
            action = "updated"
        else:
            telegraf_data = telegraf_model.create(main_values)
            action = "created"

        disk_count = self._save_disk_history(telegraf_data, batch["disk_values"])
        http_count = self._save_http_errors(telegraf_data, batch["http_errors"])
        login_count = self._save_login_attempts(telegraf_data, batch["login_values"])

        return self._response({
            "status": "success",
            "action": action,
            "machine_id": machine_id,
            "host": batch["host"],
            "metrics_received": len(metrics),
            "disk_records": disk_count,
            "http_errors": http_count,
            "login_failures": login_count,
        })
