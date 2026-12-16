import textwrap
from odoo import http
from odoo.http import request


class TelegrafConfigController(http.Controller):

    # ==================================================================
    # HELPER
    # ==================================================================
    def _get_by_token(self, token):
        """Tìm config theo download_token (dùng cho link công khai)."""
        return request.env['telegraf.config'].sudo().search([
            ('download_token', '=', token),
            ('active', '=', True),
        ], limit=1)

    def _get_base_url(self):
        return request.env['ir.config_parameter'].sudo().get_str(
            'web.base.url', '').rstrip('/')

    def _attachment_header(self, filename, inline=False):
        """
        Tạo header Content-Disposition an toàn.
        Thay thế cho odoo.http.content_disposition (không tồn tại).
        """
        # Escape các ký tự đặc biệt có thể phá vỡ header
        safe_name = filename.replace('"', '_').replace('\r', '').replace('\n', '')
        disp = 'inline' if inline else 'attachment'
        return f'{disp}; filename="{safe_name}"'

    # ==================================================================
    # ROUTE CŨ: tải config theo config_id (yêu cầu login)
    # ==================================================================
    @http.route('/telegraf/config/download/<int:config_id>',
                type='http', auth='user')
    def download_config(self, config_id, **kw):
        """Endpoint để tải file cấu hình trực tiếp từ Odoo (auth=user)."""
        config = request.env['telegraf.config'].browse(config_id)
        if not config.exists():
            return request.not_found()

        filename = f'telegraf_{config.machine_id or "config"}.conf'

        return request.make_response(
            (config.config_content or '').encode('utf-8'),
            headers=[
                ('Content-Type', 'text/plain; charset=utf-8'),
                ('Content-Disposition', self._attachment_header(filename)),
            ],
        )

    # ==================================================================
    # ROUTE CŨ: tải config theo machine_id (public, không cần auth)
    # ==================================================================
    @http.route('/telegraf/config/get/<string:machine_id>',
                type='http', auth='public')
    def get_config_by_machine_id(self, machine_id, **kw):
        """
        Endpoint công khai để máy chủ đích tự động tải cấu hình.
        Ví dụ: http://odoo-server/telegraf/config/get/srv-hscv-dienbienphu-01
        """
        config = request.env['telegraf.config'].sudo().search([
            ('machine_id', '=', machine_id),
            ('active', '=', True),
        ], limit=1)
        if not config:
            return request.not_found()

        return request.make_response(
            (config.config_content or '').encode('utf-8'),
            headers=[
                ('Content-Type', 'text/plain; charset=utf-8'),
                ('Content-Disposition',
                 self._attachment_header('telegraf.conf', inline=True)),
            ],
        )

    # ==================================================================
    # ROUTE MỚI: tải config theo token (public, dùng cho installer)
    # ==================================================================
    @http.route('/telegraf/config/download/token/<string:token>',
                type='http', auth='public', csrf=False)
    def download_config_by_token(self, token, **kw):
        """Tải config qua download_token — dùng trong file .ps1."""
        config = self._get_by_token(token)
        if not config:
            return request.not_found()

        filename = f'telegraf_{config.machine_id or "config"}.conf'

        return request.make_response(
            (config.config_content or '').encode('utf-8'),
            headers=[
                ('Content-Type', 'text/plain; charset=utf-8'),
                ('Content-Disposition', self._attachment_header(filename)),
            ],
        )

    # ==================================================================
    # ROUTE MỚI: tải file .cmd (installer) theo token
    # ==================================================================
    @http.route('/telegraf/installer/<string:token>.cmd',
                type='http', auth='public', csrf=False)
    def download_installer_cmd(self, token, **kw):
        config = self._get_by_token(token)
        if not config:
            return request.not_found()

        ps1_url = f"{self._get_base_url()}/telegraf/installer/{token}.ps1"
        filename = f'install-telegraf-{config.machine_id or "server"}.cmd'

        return request.make_response(
            self._build_cmd(ps1_url).encode('utf-8'),
            headers=[
                ('Content-Type', 'application/octet-stream'),
                ('Content-Disposition', self._attachment_header(filename)),
            ],
        )

    # ==================================================================
    # ROUTE MỚI: tải file .ps1 (logic cài đặt) theo token
    # ==================================================================
    @http.route('/telegraf/installer/<string:token>.ps1',
                type='http', auth='public', csrf=False)
    def download_installer_ps1(self, token, **kw):
        config = self._get_by_token(token)
        if not config:
            return request.not_found()

        config_url = (
            f"{self._get_base_url()}/telegraf/config/download/token/{token}"
        )
        filename = f'install-telegraf-{config.machine_id or "server"}.ps1'

        return request.make_response(
            self._build_ps1(config_url).encode('utf-8'),
            headers=[
                ('Content-Type', 'text/plain; charset=utf-8'),
                ('Content-Disposition', self._attachment_header(filename)),
            ],
        )

    # ==================================================================
    # BUILD: file .cmd — self-elevate + tải .ps1 + chạy
    # ==================================================================
    def _build_cmd(self, ps1_url):
        return textwrap.dedent(rf"""\
            @echo off
            setlocal

            :: === Tự động elevate lên Admin ===
            if not "%1"=="am_admin" (
                powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList 'am_admin' -Verb RunAs"
                exit /b
            )

            echo === Telegraf Installer ===
            echo.

            set "PS1_URL={ps1_url}"
            set "PS1_FILE=%TEMP%\install-telegraf.ps1"

            echo [*] Dang tai script cai dat...
            powershell -NoProfile -ExecutionPolicy Bypass -Command ^
                "$ErrorActionPreference='Stop'; Invoke-WebRequest -Uri '%PS1_URL%' -OutFile '%PS1_FILE%' -UseBasicParsing"

            if not exist "%PS1_FILE%" (
                echo ERROR: Khong the tai script cai dat.
                pause
                exit /b 1
            )

            echo [*] Dang chay script cai dat...
            powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1_FILE%"

            echo.
            echo === Hoan tat ===
            pause
        """)

    # ==================================================================
    # BUILD: file .ps1 — tải Telegraf + config, cài service, start
    # ==================================================================
    def _build_ps1(self, config_url):
        return textwrap.dedent(rf"""\
            $ErrorActionPreference = 'Stop'

            $TelegrafVersion = "1.32.3"
            $InstallRoot     = "C:\Program Files\InfluxData\telegraf"
            $InstallDir      = Join-Path $InstallRoot "telegraf-$TelegrafVersion"
            $ConfigPath      = Join-Path $InstallDir "telegraf.conf"
            $ZipFile         = Join-Path $env:TEMP "telegraf-$TelegrafVersion.zip"
            $TelegrafUrl     = "https://dl.influxdata.com/telegraf/releases/telegraf-$($TelegrafVersion)_windows_amd64.zip"
            $ConfigUrl       = "{config_url}"

            Write-Host "[1/5] Dang tai Telegraf $TelegrafVersion..." -ForegroundColor Cyan
            Invoke-WebRequest -Uri $TelegrafUrl -OutFile $ZipFile -UseBasicParsing

            Write-Host "[2/5] Dang giai nen..." -ForegroundColor Cyan
            if (-not (Test-Path $InstallRoot)) {{
                New-Item -ItemType Directory -Path $InstallRoot -Force | Out-Null
            }}
            Expand-Archive -Path $ZipFile -DestinationPath $InstallRoot -Force

            Write-Host "[3/5] Dang tai file cau hinh..." -ForegroundColor Cyan
            Invoke-WebRequest -Uri $ConfigUrl -OutFile $ConfigPath -UseBasicParsing

            Write-Host "[4/5] Dang cai dat service..." -ForegroundColor Cyan
            $existing = Get-Service -Name "telegraf" -ErrorAction SilentlyContinue
            if ($existing) {{
                Write-Host "  -> Go cai dat service cu..."
                Stop-Service -Name "telegraf" -Force -ErrorAction SilentlyContinue
                Start-Sleep -Seconds 2
                & "$InstallDir\telegraf.exe" --service uninstall
            }}
            Push-Location $InstallDir
            & ".\telegraf.exe" --service install --config $ConfigPath
            Pop-Location

            Write-Host "[5/5] Dang khoi dong service..." -ForegroundColor Cyan
            Start-Service -Name "telegraf"

            Write-Host ""
            Write-Host "=== CAI DAT THANH CONG ===" -ForegroundColor Green
            Get-Service -Name "telegraf" | Format-Table -AutoSize
        """)