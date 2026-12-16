import logging
import requests
from odoo import models, fields, api
from datetime import datetime, timedelta
from odoo.exceptions import ValidationError, UserError

_logger = logging.getLogger(__name__)


class TelegrafData(models.Model):
    _name = 'telegraf.data'
    _description = 'Telegraf Data'
    _rec_name = 'host'
    _order = 'memory_used_percent desc'

    # 1. TỐI ƯU: Dùng SQL Constraint thay vì @api.constrains để kiểm tra unique nhanh hơn
    _sql_constraints = [
        (
            'machine_id_unique',
            'unique(machine_id)',
            'Machine ID đã tồn tại!'
        )
    ]

    # Thông tin chính
    machine_id = fields.Char( string="Machine ID", required=True, index=True, copy=False)
    host = fields.Char(string='Host', required=True)
    memory_total = fields.Float(string='Tổng Ram (GB)')
    memory_used = fields.Float(string='Ram đã sử dụng (GB)')
    memory_available = fields.Float(string='Ram khả dụng (GB)')
    memory_used_percent = fields.Float(string='Ram đã sử dụng (%)')

    # Thông tin CPU
    n_cpus = fields.Integer(string='Số lượng CPU')
    cpu_used_percent = fields.Float(string='CPU đã sử dụng (%)')

    disk_sum = fields.Float(string='Tổng dung lượng ổ đĩa (GB)')
    disk_capacity = fields.Float(string='Dung lượng đã sử dụng (GB)')
    disk_count = fields.Integer(string='Số lượng ổ đĩa', default=0)
    critical_disks = fields.Integer(string='Số ổ đĩa trên 80%', default=0)
    web_count = fields.Integer(string='Số lượng web', default=0)
    web_error_count = fields.Integer(string='Số lượng web hỏng', default=0)

    # Thời gian cập nhật cuối và cảnh báo
    last_update = fields.Datetime(string='Lần cập nhật cuối', default=fields.Datetime.now)
    is_active = fields.Boolean(string='Đang hoạt động', default=True)

    # Kết nối mạng
    ip_lan = fields.Char(string='IP LAN')
    ip_wan = fields.Char(string='IP WAN')
    telegraf_metrics_json = fields.Text(
        string='Raw Telegraf Metrics',
        help='Lưu toàn bộ dữ liệu metric nhận được từ Telegraf'
    )

    # 2. TỐI ƯU: Thêm ondelete='cascade' để database tự động xóa bản ghi con khi bản ghi chính bị xóa
    # Lưu ý: Trường Many2one ở model con cũng cần được đặt ondelete='cascade'
    disk_info_ids = fields.One2many('telegraf.disk', 'telegraf_data_id', string='Thông tin đĩa', ondelete='cascade')
    http_response_ids = fields.One2many('telegraf.http_response', 'telegraf_data_id', string='Phản hồi HTTP',
                                        ondelete='cascade')
    login_attempt_ids = fields.One2many('login.attempt', 'telegraf_data_id', string="Thông Tin Đăng Nhập",
                                        ondelete='cascade')

    # Telegram
    notify_telegram = fields.Boolean(string='Thông báo Telegram', default=False)
    telegram_main_id = fields.Many2one('telegram.bot', string='Cảnh báo chính',
                                       default=lambda self: self.env['telegram.bot'].search([], limit=1).id)
    telegram_device_id = fields.Many2one('telegram.bot', string='Cảnh báo device')
    telegram_http_id = fields.Many2one('telegram.bot', string='Cảnh báo http')

    # Zalo
    notify_zalo = fields.Boolean(string='Thông báo Zalo', default=True)
    partner_id = fields.Many2one('res.partner', string='Người phụ trách')
    zalo_oa_id = fields.Many2one('zalo.application', string='Kênh OA')

    def update_last_update_time(self):
        self.write({
            'last_update': fields.Datetime.now(),
            'is_active': True
        })

    @api.model
    def check_inactive_records(self):
        """Kiểm tra các bản ghi không nhận tín hiệu sau 10 phút."""
        threshold_time = fields.Datetime.now() - timedelta(minutes=10)
        inactive_records = self.search([('last_update', '<', threshold_time), ('is_active', '=', True)])
        if inactive_records:
            inactive_records.write({'is_active': False})

    # 3. TỐI ƯU: Tách logic tạo message ra hàm riêng (DRY Principle)
    def _get_alert_message(self, alert_type='resource'):
        self.ensure_one()
        if alert_type == 'resource':
            parts = [f"<b>CẢNH BÁO HỆ THỐNG</b>\nHost: {self.host}"]
            if self.memory_used_percent > 80:
                parts.append(f"RAM đã sử dụng: {self.memory_used_percent:.2f}%")
            if self.critical_disks > 0:
                parts.append(f"Số ổ đĩa trên 80%: {self.critical_disks}")
            return "\n".join(parts)
        elif alert_type == 'signal':
            return (
                f"<b>CẢNH BÁO HỆ THỐNG</b>\n"
                f"Host: {self.host}\n"
                f"Trạng thái: Không nhận được tín hiệu từ server.\n"
                f"Lần cập nhật cuối: {self.last_update}"
            )
        return ""

    @api.model
    def cron_send_telegram_alerts(self):
        records = self.search([
            ('notify_telegram', '=', True),
            ('telegram_main_id', '!=', False),
            '|', ('memory_used_percent', '>', 80),
            ('critical_disks', '>', 0)
        ])

        for record in records:
            try:
                message = record._get_alert_message('resource')
                if message:
                    record.telegram_main_id.send_message(message)
            except Exception as e:
                _logger.error(f"Failed to send Telegram alert for host {record.host}: {str(e)}")

    @api.model
    def cron_check_server_signal(self):
        ten_minutes_ago = fields.Datetime.now() - timedelta(minutes=10)
        records = self.search([
            ('notify_telegram', '=', True),
            ('telegram_main_id', '!=', False),
            ('last_update', '<', ten_minutes_ago),
            ('is_active', '=', True)  # Chỉ cảnh báo nếu đang active mà mất tín hiệu
        ])

        for record in records:
            try:
                message = record._get_alert_message('signal')
                record.telegram_main_id.send_message(message)
                record.is_active = False  # Đánh dấu ngay khi đã gửi cảnh báo
            except Exception as e:
                _logger.error(f"Failed to send Telegram signal alert for host {record.host}: {str(e)}")

    # 4. TỐI ƯU: Bulk Write thay vì lặp và write từng record (Giảm N+1 query)
    def write(self, vals):
        res = super().write(vals)
        sync_fields = {'notify_zalo', 'partner_id', 'zalo_oa_id'}

        if sync_fields.intersection(vals.keys()):
            notifications = self.env['telegraf.http_response_notification'].search([
                ('telegraf_data_id', 'in', self.ids)
            ])
            if notifications:
                update_vals = {k: v for k, v in vals.items() if k in sync_fields}
                notifications.write(update_vals)
        return res

    # 5. TỐI ƯU: Loại bỏ hoàn toàn phương thức unlink()
    # Việc xóa bản ghi liên quan giờ đây được xử lý tự động bởi database nhờ ondelete='cascade'

    @api.model
    def cron_check_server_signal_zalo(self):
        ten_minutes_ago = fields.Datetime.now() - timedelta(minutes=10)
        records = self.search([
            ('notify_zalo', '=', True),
            ('partner_id.id_zalo', '!=', False),
            ('zalo_oa_id.access_token', '!=', False),
            ('last_update', '<', ten_minutes_ago),
            ('is_active', '=', True)
        ])

        for record in records:
            try:
                message = record._get_alert_message('signal').replace('<b>', '').replace('</b>',
                                                                                         '')  # Zalo thường không hỗ trợ HTML đậm
                self._send_zalo_message(
                    access_token=record.zalo_oa_id.access_token,
                    user_id=record.partner_id.id_zalo,
                    message=message
                )
                record.is_active = False
            except Exception as e:
                _logger.error(f"Failed to send Zalo signal alert for host {record.host}: {str(e)}")

    @api.model
    def cron_send_zalo_alerts(self):
        records = self.search([
            ('notify_zalo', '=', True),
            ('partner_id.id_zalo', '!=', False),
            ('zalo_oa_id.access_token', '!=', False),
            '|', ('memory_used_percent', '>', 80),
            ('critical_disks', '>', 0)
        ])

        for record in records:
            try:
                message = record._get_alert_message('resource').replace('<b>', '').replace('</b>', '')
                if message:
                    self._send_zalo_message(
                        access_token=record.zalo_oa_id.access_token,
                        user_id=record.partner_id.id_zalo,
                        message=message
                    )
            except Exception as e:
                _logger.error(f"Failed to send Zalo alert for host {record.host}: {str(e)}")

    def _send_zalo_message(self, access_token, user_id, message):
        headers = {
            'Content-Type': 'application/json',
            'access_token': access_token,
        }
        payload = {
            "recipient": {"user_id": user_id},
            "message": {"text": message}
        }

        response = requests.post(
            "https://openapi.zalo.me/v2.0/oa/message",
            headers=headers,
            json=payload,
            timeout=10
        )
        response.raise_for_status()
        resp_data = response.json()
        if resp_data.get('error', 0) != 0:
            raise Exception(f"Zalo API error: {resp_data}")