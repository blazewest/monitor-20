import textwrap
import json
from odoo import models, fields, api
import secrets


class TelegrafConfig(models.Model):
    _name = 'telegraf.config'
    _description = 'Cấu hình Telegraf'

    name = fields.Char(string="Tên cấu hình", required=True,
                       help="Ví dụ: SRV-HSCV-DIENBIENPHU")
    active = fields.Boolean(default=True)

    # --- Global & Agent ---
    machine_id = fields.Char(string="Machine ID", required=True,
                             default="srv-hscv-dienbienphu-01")
    host = fields.Char(string="Host Name", required=True,
                       default="SRV-HSCV-DIENBIENPHU")
    agent_interval = fields.Char(string="Agent Interval", default="30s")
    metric_batch_size = fields.Integer(string="Batch Size", default=300)
    metric_buffer_limit = fields.Integer(string="Buffer Limit", default=10000)

    # --- Odoo Output ---
    odoo_url = fields.Char(
        string="Odoo Webhook URL",
        default="http://168.172.32.69:8069/telegraf/data")
    odoo_token = fields.Char(string="Token",
                             default="TOKEN_RIENG_CUA_MAY_CHU")

    # --- Disk Monitoring ---
    disk_critical_threshold = fields.Float(
        string="Ngưỡng cảnh báo Disk (%)", default=80.0)

    # --- Web Monitoring ---
    monitored_urls = fields.Text(
        string="URLs cần kiểm tra (mỗi URL 1 dòng)",
        default=("https://hscvdienbienphu.dienbien.gov.vn\n"
                 "https://hscvmuongthanh.dienbien.gov.vn\n"
                 "https://hscvmuonglay.dienbien.gov.vn\n"
                 "https://hscvmuongphang.dienbien.gov.vn"))
    web_timeout = fields.Char(string="Web Timeout", default="20s")

    # --- Windows Events ---
    eventlog_interval = fields.Char(
        string="Interval cho monitor 5 phút (HTTP / Eventlog / Security)",
        default="5m")

    # --- File Generation ---
    config_content = fields.Text(
        string="Nội dung cấu hình",
        compute="_compute_config_content", store=False)
    download_token = fields.Char(
        string="Download Token",
        default=lambda self: secrets.token_urlsafe(32),
        readonly=True, copy=False,
        help="Token dùng cho link tải installer. Nhấn 'Tạo lại token' để đổi.",
    )
    installer_url = fields.Char(
        string="Installer URL", compute="_compute_urls", store=False)
    config_download_url = fields.Char(
        string="Config Download URL", compute="_compute_urls", store=False)

    @api.depends('download_token')
    def _compute_urls(self):
        base = (
                self.env['ir.config_parameter'].sudo().get_str('web.base.url')
                or 'http://localhost:8069'
        ).rstrip('/')
        for rec in self:
            if rec.download_token:
                rec.installer_url = (
                    f"{base}/telegraf/installer/{rec.download_token}.cmd")
                # SỬA: route public theo token, không phải route <int:config_id>
                rec.config_download_url = (
                    f"{base}/telegraf/config/download/token/{rec.download_token}")
            else:
                rec.installer_url = ''
                rec.config_download_url = ''

    def action_regenerate_token(self):
        for rec in self:
            rec.download_token = secrets.token_urlsafe(32)

    def action_download_installer(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': self.installer_url,
            'target': 'self',
        }

    @api.depends('machine_id', 'host', 'agent_interval',
                 'metric_batch_size', 'metric_buffer_limit',
                 'odoo_url', 'odoo_token', 'disk_critical_threshold',
                 'monitored_urls', 'web_timeout', 'eventlog_interval')
    def _compute_config_content(self):
        for record in self:
            # =========================================================
            # 1. TOKEN
            # =========================================================
            expected_token = (
                self.env['ir.config_parameter'].sudo().get_str(
                    'telegraf.api_token')
                or record.odoo_token
                or ""
            )

            machine_id = record.machine_id or "unknown"
            host = record.host or "unknown"
            agent_interval = record.agent_interval or "30s"
            web_timeout = record.web_timeout or "20s"
            monitor_interval = record.eventlog_interval or "5m"

            batch_size = record.metric_batch_size or 300
            buffer_limit = record.metric_buffer_limit or 10000
            disk_threshold = record.disk_critical_threshold or 80.0

            # =========================================================
            # 2. URLS
            # =========================================================
            monitored_urls = record.monitored_urls or ""
            urls = [u.strip() for u in monitored_urls.splitlines() if u.strip()]
            urls_toml = json.dumps(urls, ensure_ascii=False)

            # =========================================================
            # 3. POWERSHELL - IP LAN
            # =========================================================
            ps_lan_cmd = (
                'powershell.exe -NoProfile -Command '
                '"$ErrorActionPreference=\'Stop\'; '
                'try { '
                '$ips = Get-NetIPAddress -AddressFamily IPv4 | '
                'Where-Object { '
                '($_.IPAddress -ne \'127.0.0.1\') -and '
                '($_.IPAddress -notlike \'169.254.*\') '
                '}; '
                'foreach ($item in $ips) { '
                'Write-Output (\'ip_lan,ip={0} value=1\' -f $item.IPAddress) '
                '} '
                '} catch { '
                'Write-Output \'ip_lan,ip=unknown value=0\' '
                '}"'
            )

            # =========================================================
            # 4. POWERSHELL - IP WAN
            # =========================================================
            ps_wan_cmd = (
                'powershell.exe -NoProfile -Command '
                '"$ErrorActionPreference=\'Stop\'; '
                'try { '
                '$ip = (Invoke-RestMethod '
                '-Uri \'https://api.ipify.org?format=json\' '
                '-TimeoutSec 5).ip; '
                'if (!$ip) { '
                '$ip = (Invoke-RestMethod '
                '-Uri \'https://ipinfo.io/json\' '
                '-TimeoutSec 5).ip '
                '}; '
                'if ($ip) { '
                'Write-Output (\'ip_wan,ip={0} value=1\' -f $ip) '
                '} else { '
                'Write-Output \'ip_wan,ip=unknown value=0\' '
                '} '
                '} catch { '
                'Write-Output \'ip_wan,ip=unknown value=0\' '
                '}"'
            )

            # =========================================================
            # 5. POWERSHELL - SECURITY HEARTBEAT
            #    Bắt buộc emit summary 0 khi không có event
            # =========================================================
            ps_security_heartbeat_cmd = (
                '''powershell.exe -NoProfile -Command "Write-Output '''
                '''"'''  # mở double quote cho Write-Output
                ''''''
            )
            # Xây dựng chính xác (dùng triple-quote cho rõ ràng)
            ps_security_heartbeat_cmd = (
                'powershell.exe -NoProfile -Command '
                '"Write-Output '
                '\'security_heartbeat login_failure_count=0i,'
                'account_event_count=0i,event_4625_count=0i,'
                'event_4720_count=0i,event_4722_count=0i,'
                'event_4723_count=0i\'"'
            )

            # =========================================================
            # 6. STARLARK - Xử lý toàn bộ metric
            # =========================================================
            starlark_source = textwrap.dedent("""
                GB = 1024.0 * 1024.0 * 1024.0


                def apply(metric):
                    name = metric.name
                    fields = metric.fields

                    # CPU: tính % busy ngay tại agent
                    if name == "cpu":
                        user = fields.get("usage_user", 0.0) or 0.0
                        system = fields.get("usage_system", 0.0) or 0.0
                        metric.fields["cpu_used_percent"] = user + system
                        return metric

                    # Memory: chuyển bytes sang GB một lần duy nhất
                    if name == "mem":
                        total = fields.get("total", 0.0) or 0.0
                        used = fields.get("used", 0.0) or 0.0
                        available = fields.get("available", 0.0) or 0.0
                        free = fields.get("free", 0.0) or 0.0
                        metric.fields.clear()
                        metric.fields["memory_total_gb"] = total / GB
                        metric.fields["memory_used_gb"] = used / GB
                        metric.fields["memory_available_gb"] = available / GB
                        metric.fields["memory_free_bytes"] = free
                        metric.fields["memory_free_gb"] = free / GB
                        metric.fields["memory_used_percent"] = (
                            (used / total * 100.0) if total > 0 else 0.0
                        )
                        return metric

                    # Swap: cùng đơn vị GB với memory
                    if name == "swap":
                        total = fields.get("total", 0.0) or 0.0
                        used = fields.get("used", 0.0) or 0.0
                        free = fields.get("free", 0.0) or 0.0
                        used_percent = fields.get("used_percent", 0.0) or 0.0
                        metric.fields["total_gb"] = total / GB
                        metric.fields["used_gb"] = used / GB
                        metric.fields["free_gb"] = free / GB
                        metric.fields["used_percent"] = used_percent
                        return metric

                    # Disk: detail từng ổ + summary tổng hợp
                    if name == "disk":
                        total = fields.get("total", 0.0) or 0.0
                        used = fields.get("used", 0.0) or 0.0
                        free = fields.get("free", 0.0) or 0.0
                        used_percent = fields.get("used_percent", 0.0) or 0.0
                        total_gb = total / GB
                        used_gb = used / GB
                        free_gb = free / GB

                        metric.fields["total_gb"] = total_gb
                        metric.fields["used_gb"] = used_gb
                        metric.fields["free_gb"] = free_gb
                        metric.fields["used_percent"] = used_percent
                        metric.name = "disk_detail"

                        summary = deepcopy(metric, track=True)
                        summary.name = "disk_summary"
                        summary.fields.clear()
                        summary.fields["disk_count"] = 1
                        summary.fields["critical_disks"] = (
                            1 if used_percent > __DISK_THRESHOLD__ else 0
                        )
                        summary.fields["disk_total_gb"] = total_gb
                        summary.fields["disk_used_gb"] = used_gb
                        summary.fields["disk_used_percent"] = used_percent
                        return [metric, summary]

                    # HTTP: chỉ giữ detail khi lỗi; luôn tạo summary
                    if name == "http_response":
                        code = int(fields.get("http_response_code", 0) or 0)
                        is_error = code < 200 or code >= 400

                        summary = deepcopy(metric, track=True)
                        summary.name = "http_summary"
                        summary.fields.clear()
                        summary.fields["web_count"] = 1
                        summary.fields["web_error_count"] = (
                            1 if is_error else 0
                        )

                        if is_error:
                            metric.name = "http_error_detail"
                            return [metric, summary]
                        return summary

                    # Windows event log: summary cho mọi event; chỉ giữ
                    # detail cho 4625 (login failure)
                    if name == "win_eventlog":
                        event_id = str(metric.tags.get(
                            "EventID", fields.get("EventID", "")))
                        summary = deepcopy(metric, track=True)
                        summary.name = "security_summary"
                        summary.fields.clear()
                        summary.fields["login_failure_count"] = (
                            1 if event_id == "4625" else 0
                        )
                        summary.fields["account_event_count"] = (
                            1 if event_id in ("4720", "4722", "4723") else 0
                        )
                        summary.fields["event_4625_count"] = (
                            1 if event_id == "4625" else 0
                        )
                        summary.fields["event_4720_count"] = (
                            1 if event_id == "4720" else 0
                        )
                        summary.fields["event_4722_count"] = (
                            1 if event_id == "4722" else 0
                        )
                        summary.fields["event_4723_count"] = (
                            1 if event_id == "4723" else 0
                        )

                        if event_id == "4625":
                            time_created = fields.get("TimeCreated", "")
                            username = fields.get(
                                "Data_TargetUserName", "Unknown")
                            ip_address = fields.get(
                                "Data_IpAddress", "Unknown")
                            failure_reason = fields.get(
                                "Data_FailureReason", "")
                            process_name = fields.get("ProcessName", "")
                            logon_type = fields.get("Data_LogonType", "")
                            logon_domain = fields.get(
                                "Data_SubjectDomainName", "")

                            metric.fields.clear()
                            metric.fields["TimeCreated"] = time_created
                            metric.fields["Data_TargetUserName"] = username
                            metric.fields["Data_IpAddress"] = ip_address
                            metric.fields["Data_FailureReason"] = failure_reason
                            metric.fields["ProcessName"] = process_name
                            metric.fields["Data_LogonType"] = logon_type
                            metric.fields["Data_SubjectDomainName"] = logon_domain
                            metric.name = "login_failure_detail"
                            return [metric, summary]

                        return summary

                    # Heartbeat: đổi tên thành security_summary để
                    # các giá trị 0 vẫn được emit
                    if name == "security_heartbeat":
                        metric.name = "security_summary"
                        return metric

                    return metric
            """).strip().replace(
                "__DISK_THRESHOLD__", str(float(disk_threshold))
            )

            # =========================================================
            # 7. TẠO FILE TOML
            # =========================================================
            template = f"""[global_tags]
    machine_id = {json.dumps(machine_id, ensure_ascii=False)}
    host = {json.dumps(host, ensure_ascii=False)}

[agent]
    interval = {json.dumps(agent_interval)}
    round_interval = true
    metric_batch_size = {batch_size}
    metric_buffer_limit = {buffer_limit}
    flush_interval = "10s"
    precision = "1s"
    # Summary metrics are already transformed before aggregation.
    skip_processors_after_aggregators = true

# =========================================================
# ODOO OUTPUT
# =========================================================
[[outputs.http]]
    url = {json.dumps(record.odoo_url or "http://localhost", ensure_ascii=False)}
    timeout = "15s"
    method = "POST"
    data_format = "json"
    [outputs.http.headers]
        # Replace this placeholder with the NEW token configured in Odoo:
        # Settings/System Parameters -> telegraf.api_token
        Authorization = {json.dumps(expected_token)}
        Content-Type = "application/json"

# =========================================================
# CPU / MEMORY / SWAP / SYSTEM
# =========================================================
[[inputs.cpu]]
    percpu = false
    totalcpu = true
    interval = {json.dumps(agent_interval)}
    fieldinclude = ["usage_user", "usage_system", "usage_idle"]

[[inputs.mem]]
    interval = {json.dumps(agent_interval)}
    fieldinclude = ["total", "used", "available", "used_percent", "free"]

[[inputs.swap]]
    interval = {json.dumps(agent_interval)}
    fieldinclude = ["total", "used", "free", "used_percent"]

[[inputs.system]]
    interval = {json.dumps(agent_interval)}
    fieldinclude = ["n_cpus", "uptime", "n_users"]

# =========================================================
# DISK: raw detail + Telegraf summary
# =========================================================
[[inputs.disk]]
    interval = {json.dumps(agent_interval)}
    fieldinclude = ["total", "used", "free", "used_percent"]

# =========================================================
# WEBSITE HEALTH: each URL checked every 5 minutes
# =========================================================
[[inputs.http_response]]
    urls = {urls_toml}
    response_timeout = {json.dumps(web_timeout)}
    method = "GET"
    follow_redirects = true
    insecure_skip_verify = false
    interval = {json.dumps(monitor_interval)}
    [inputs.http_response.headers]
        User-Agent = "Telegraf-Monitor/2.0"

# =========================================================
# WINDOWS SECURITY EVENTS
# Keep 4625 details; summarize 4625/4720/4722/4723 in Telegraf.
# =========================================================
[[inputs.win_eventlog]]
    eventlog_name = "Security"
    xpath_query = '''
    <QueryList>
      <Query Id="0" Path="Security">
        <Select Path="Security">*[System[(EventID=4625 or EventID=4720 or EventID=4722 or EventID=4723)]]</Select>
      </Query>
    </QueryList>
    '''
    interval = {json.dumps(monitor_interval)}

# This zero-valued heartbeat guarantees that a 5-minute security summary
# is emitted even when no matching Windows event occurred during the window.
[[inputs.exec]]
    commands = [{json.dumps(ps_security_heartbeat_cmd, ensure_ascii=False)}]
    timeout = "5s"
    interval = {json.dumps(monitor_interval)}
    data_format = "influx"

# =========================================================
# ONE STARLARK PASS: normalize, convert, clone summaries
# =========================================================
[[processors.starlark]]
    namepass = [
        "cpu", "mem", "swap", "disk", "http_response",
        "win_eventlog", "security_heartbeat"
    ]
    source = '''{starlark_source}'''

# =========================================================
# AGGREGATION AT TELEGRAF
# =========================================================
[[aggregators.basicstats]]
    namepass = ["disk_summary"]
    period = {json.dumps(agent_interval)}
    delay = "2s"
    grace = "5s"
    drop_original = true
    stats = ["sum", "max"]
    taginclude = ["machine_id", "host"]

[[aggregators.basicstats]]
    namepass = ["http_summary"]
    period = {json.dumps(monitor_interval)}
    delay = "5s"
    grace = "15s"
    drop_original = true
    stats = ["sum"]
    taginclude = ["machine_id", "host"]

[[aggregators.basicstats]]
    namepass = ["security_summary"]
    period = {json.dumps(monitor_interval)}
    delay = "5s"
    grace = "15s"
    drop_original = true
    stats = ["sum"]
    taginclude = ["machine_id", "host"]

# =========================================================
# IP LAN / WAN
# These values rarely change; avoid running PowerShell every 30 seconds.
# =========================================================
[[inputs.exec]]
    commands = [{json.dumps(ps_lan_cmd, ensure_ascii=False)}]
    timeout = "10s"
    interval = "5m"
    data_format = "influx"
    name_override = "ip_lan"

[[inputs.exec]]
    commands = [{json.dumps(ps_wan_cmd, ensure_ascii=False)}]
    timeout = "10s"
    interval = "30m"
    data_format = "influx"
    name_override = "ip_wan"
"""

            record.config_content = template

    def action_download_config(self):
        """Trả về hành động tải file xuống"""
        self.ensure_one()
        return {
            'type': 'ir.actions.act_url',
            'url': f'/telegraf/config/download/{self.id}',
            'target': 'self',
        }