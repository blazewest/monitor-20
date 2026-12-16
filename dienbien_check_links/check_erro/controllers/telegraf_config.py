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
        template = r"""
            @echo off
            setlocal EnableExtensions

            title Telegraf Installer

            :: === Tu dong elevate len Admin ===
            if not "%1"=="am_admin" (
                echo [*] Yeu cau quyen Administrator...
                powershell -NoProfile -Command "try { Start-Process -FilePath '%~f0' -ArgumentList 'am_admin' -Verb RunAs -ErrorAction Stop } catch { exit 1 }"
                if errorlevel 1 (
                    echo ERROR: Khong the elevate. Hay chuot phai file -> Run as administrator.
                    pause
                    exit /b 1
                )
                exit /b
            )

            echo === Telegraf Installer ===
            echo.

            set "PS1_URL=__PS1_URL__"
            set "PS1_FILE=%TEMP%\install-telegraf.ps1"

            if exist "%PS1_FILE%" del /f /q "%PS1_FILE%" >nul 2>&1

            echo [*] Dang tai script cai dat...
            powershell -NoProfile -ExecutionPolicy Bypass -Command ^
                "$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; Invoke-WebRequest -Uri '%PS1_URL%' -OutFile '%PS1_FILE%' -UseBasicParsing -TimeoutSec 90"

            if not exist "%PS1_FILE%" (
                echo.
                echo ERROR: Khong the tai script cai dat tu:
                echo   %PS1_URL%
                echo Kiem tra mang / firewall / URL.
                pause
                exit /b 1
            )

            echo [*] Dang chay script cai dat...
            echo.
            powershell -NoProfile -ExecutionPolicy Bypass -File "%PS1_FILE%"

            set "RC=%ERRORLEVEL%"
            echo.
            if %RC%==0 (
                echo === HOAN TAT THANH CONG ===
            ) else (
                echo === CO LOI XAY RA ^(exit code = %RC%^)
            )

            pause
            exit /b %RC%
        """
        code = textwrap.dedent(template).lstrip('\n')
        return code.replace('__PS1_URL__', ps1_url)

    # ==================================================================
    # BUILD: file .ps1 — tải Telegraf + config, cài service, start
    # ==================================================================
    def _build_ps1(self, config_url):
        template = r"""
            $ErrorActionPreference = 'Stop'
            $ProgressPreference    = 'SilentlyContinue'

            # ========== CAU HINH ==========
            $TelegrafVersion = "1.32.3"
            $InstallRoot     = "C:\Program Files\InfluxData\telegraf"
            $InstallDir      = Join-Path $InstallRoot "telegraf-$TelegrafVersion"
            $ServiceName     = "telegraf"
            $ConfigPath      = Join-Path $InstallDir "telegraf.conf"
            $ZipFile         = Join-Path $env:TEMP "telegraf-$TelegrafVersion.zip"
            $TelegrafUrl     = "https://dl.influxdata.com/telegraf/releases/telegraf-$($TelegrafVersion)_windows_amd64.zip"
            $ConfigUrl       = "__CONFIG_URL__"
            $LogFile         = Join-Path $env:TEMP ("telegraf-install-{0}.log" -f (Get-Date -Format 'yyyyMMdd-HHmmss'))

            # ========== LOGGING ==========
            $script:Logging = $false
            try {
                Start-Transcript -Path $LogFile -Force | Out-Null
                $script:Logging = $true
            } catch {
                Write-Host "  (Khong bat duoc transcript, tiep tuc khong log)" -ForegroundColor DarkGray
            }

            # ========== HELPERS ==========
            function Test-Admin {
                $id = [Security.Principal.WindowsIdentity]::GetCurrent()
                $p  = New-Object Security.Principal.WindowsPrincipal($id)
                return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
            }
            function Step   { param([string]$M) Write-Host ""; Write-Host $M -ForegroundColor Cyan }
            function Info2  { param([string]$M) Write-Host "  [INFO] $M"  -ForegroundColor DarkGray }
            function Warn2  { param([string]$M) Write-Host "  [WARN] $M"  -ForegroundColor Yellow }

            # Goi exe native KHONG bi $ErrorActionPreference='Stop' lam throw.
            # Tra ve object { ExitCode, Lines }.
            function Invoke-Native {
                param(
                    [Parameter(Mandatory=$true)][string]$FilePath,
                    [Parameter(Mandatory=$false)][string[]]$ArgumentList = @()
                )
                $prev = $ErrorActionPreference
                $ErrorActionPreference = 'Continue'
                try {
                    $out = & $FilePath @ArgumentList 2>&1 | ForEach-Object { "$_" }
                    $rc  = $LASTEXITCODE
                } catch {
                    $rc  = -1
                    $out = @("Exception: $($_.Exception.Message)")
                } finally {
                    $ErrorActionPreference = $prev
                }
                return [pscustomobject]@{ ExitCode = $rc; Lines = @($out) }
            }

            function Stop-TelegrafProcess {
                $procs = Get-Process -Name "telegraf" -ErrorAction SilentlyContinue
                if (-not $procs) { return }
                foreach ($p in $procs) {
                    Info2 "Dung process telegraf PID $($p.Id)..."
                    try { $p.Kill() } catch { try { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } catch {} }
                }
                Start-Sleep -Milliseconds 800
            }

            function Remove-TelegrafService {
                param([string]$FallbackExe)
                $svc = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
                if (-not $svc) { Info2 "Khong co service cu."; return }
                Warn2 "Phat hien service cu (Status=$($svc.Status)) - se go bo."

                if ($svc.Status -ne 'Stopped') {
                    try {
                        Stop-Service -Name $ServiceName -Force -ErrorAction SilentlyContinue
                        $svc.WaitForStatus('Stopped', [TimeSpan]::FromSeconds(15))
                    } catch {
                        Warn2 "Khong stop sach duoc, kill process..."
                        Stop-TelegrafProcess
                    }
                }

                $exeToUse = $null
                try {
                    $wmi = Get-WmiObject Win32_Service -Filter "Name='$ServiceName'" -ErrorAction SilentlyContinue
                    if ($wmi -and $wmi.PathName) {
                        $pn = $wmi.PathName
                        if ($pn -match '^"([^"]+)"') { $candidate = $Matches[1] }
                        else { $candidate = ($pn -split '\s+', 2)[0] }
                        if (Test-Path $candidate) { $exeToUse = $candidate }
                    }
                } catch {}

                if (-not $exeToUse -and $FallbackExe -and (Test-Path $FallbackExe)) { $exeToUse = $FallbackExe }

                if ($exeToUse) {
                    Info2 "Go service bang: $exeToUse"
                    $r = Invoke-Native -FilePath $exeToUse -ArgumentList @("service", "uninstall")
                    $r.Lines | ForEach-Object { if ($_ -match '\S') { Info2 $_ } }
                    if ($r.ExitCode -ne 0) {
                        Warn2 "service uninstall that bai (rc=$($r.ExitCode)), thu --service uninstall..."
                        $r = Invoke-Native -FilePath $exeToUse -ArgumentList @("--service", "uninstall")
                        $r.Lines | ForEach-Object { if ($_ -match '\S') { Info2 $_ } }
                    }
                    Start-Sleep -Seconds 2
                } else {
                    Warn2 "Khong tim thay telegraf.exe, dung sc.exe delete."
                    $r = Invoke-Native -FilePath "sc.exe" -ArgumentList @("delete", $ServiceName)
                    $r.Lines | ForEach-Object { if ($_ -match '\S') { Info2 $_ } }
                    Start-Sleep -Seconds 2
                }

                $deadline = (Get-Date).AddSeconds(30)
                while ((Get-Date) -lt $deadline) {
                    if (-not (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) {
                        Info2 "Service da bi xoa khoi he thong."
                        return
                    }
                    Start-Sleep -Seconds 1
                }

                Warn2 "Service van ton tai, thu sc.exe delete lan 2..."
                $r = Invoke-Native -FilePath "sc.exe" -ArgumentList @("delete", $ServiceName)
                $r.Lines | ForEach-Object { if ($_ -match '\S') { Info2 $_ } }
                Start-Sleep -Seconds 5
                if (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue) {
                    throw "Khong the xoa service '$ServiceName'. Co the dang bi 'marked for deletion'. Hay restart may va chay lai."
                }
            }

            function Invoke-Download {
                param([string]$Url, [string]$OutFile, [int]$MaxRetries = 3, [int]$TimeoutSec = 90)
                for ($i = 1; $i -le $MaxRetries; $i++) {
                    try {
                        if (Test-Path $OutFile) { Remove-Item $OutFile -Force -ErrorAction SilentlyContinue }
                        Invoke-WebRequest -Uri $Url -OutFile $OutFile -UseBasicParsing -TimeoutSec $TimeoutSec
                        if (-not (Test-Path $OutFile)) { throw "File khong duoc tao" }
                        $size = (Get-Item $OutFile).Length
                        if ($size -eq 0) { throw "File rong (0 bytes)" }
                        Info2 "Da tai: $OutFile ($size bytes)"
                        return $true
                    } catch {
                        Warn2 "Lan $i/$MaxRetries that bai: $($_.Exception.Message)"
                        if ($i -lt $MaxRetries) { Start-Sleep -Seconds 3 }
                    }
                }
                return $false
            }

            # ========== MAIN ==========
            $script:ExitCode = 0
            try {
                Write-Host "=== TELEGRAF INSTALLER ===" -ForegroundColor Green
                Write-Host "Version : $TelegrafVersion" -ForegroundColor DarkGray
                Write-Host "Log file: $LogFile"         -ForegroundColor DarkGray

                Step "[0/6] Kiem tra quyen..."
                if (-not (Test-Admin)) {
                    throw "Can chay voi quyen Administrator. Chuot phai file .cmd -> Run as administrator."
                }
                Info2 "Da co quyen Administrator."

                Step "[1/6] Don dep service & process cu..."
                Stop-TelegrafProcess
                $existingExe = Join-Path $InstallDir "telegraf.exe"
                Remove-TelegrafService -FallbackExe $existingExe
                Stop-TelegrafProcess

                Step "[2/6] Dang tai Telegraf $TelegrafVersion..."
                if (-not (Invoke-Download -Url $TelegrafUrl -OutFile $ZipFile)) {
                    throw "Khong the tai Telegraf tu $TelegrafUrl."
                }

                Step "[3/6] Dang giai nen..."
                if (-not (Test-Path $InstallRoot)) {
                    New-Item -ItemType Directory -Path $InstallRoot -Force | Out-Null
                }
                if (Test-Path $InstallDir) {
                    Warn2 "Xoa thu muc cai dat cu: $InstallDir"
                    Remove-Item $InstallDir -Recurse -Force -ErrorAction SilentlyContinue
                    if (Test-Path $InstallDir) {
                        throw "Khong the xoa thu muc cu (co the file dang bi khoa)."
                    }
                }
                Expand-Archive -Path $ZipFile -DestinationPath $InstallRoot -Force
                Remove-Item $ZipFile -Force -ErrorAction SilentlyContinue

                $telegrafExe = Join-Path $InstallDir "telegraf.exe"
                if (-not (Test-Path $telegrafExe)) {
                    Get-ChildItem $InstallDir -ErrorAction SilentlyContinue |
                        Format-Table Name -AutoSize | Out-String | Write-Host
                    throw "Khong tim thay telegraf.exe tai $InstallDir sau khi giai nen."
                }
                Info2 "Da giai nen -> $InstallDir"

                Step "[4/6] Dang tai file cau hinh..."
                if (-not (Invoke-Download -Url $ConfigUrl -OutFile $ConfigPath)) {
                    throw "Khong the tai file cau hinh tu $ConfigUrl. Token co the het han hoac da bi xoa."
                }
                Info2 "Da tai config -> $ConfigPath"

                Step "[5/6] Dang cai dat service..."

                # Thu nhieu syntax (tuong thich nhieu version telegraf).
                # Luu y quan trong: trong telegraf 1.32, --config la flag cua ROOT
                # -> phai dat TRUOC subcommand 'service'.
                $syntaxes = @(
                    @{ Name = "new    (--config <path> service install)";      Args = @("--config", $ConfigPath, "service", "install") },
                    @{ Name = "old    (--service install --config <path>)";    Args = @("--service", "install", "--config", $ConfigPath) },
                    @{ Name = "old-v2 (--config <path> --service install)";    Args = @("--config", $ConfigPath, "--service", "install") },
                    @{ Name = "subcmd (service install --config <path>)";      Args = @("service", "install", "--config", $ConfigPath) }
                )

                $installed = $false
                foreach ($syn in $syntaxes) {
                    Info2 "Thu: telegraf.exe $($syn.Args -join ' ')"
                    $r = Invoke-Native -FilePath $telegrafExe -ArgumentList $syn.Args
                    if ($r.ExitCode -eq 0) {
                        Info2 "  -> THANH CONG [$($syn.Name)]"
                        $r.Lines | ForEach-Object { if ($_ -match '\S') { Info2 "    $_" } }
                        $installed = $true
                        break
                    } else {
                        Warn2 "  -> That bai (rc=$($r.ExitCode)) [$($syn.Name)]"
                        $r.Lines | ForEach-Object { if ($_ -match '\S') { Warn2 "    $_" } }
                    }
                }

                if (-not $installed) {
                    throw "Khong the cai service telegraf voi bat ky syntax nao (xem cac dong WARN o tren)."
                }

                Start-Sleep -Seconds 2
                if (-not (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) {
                    throw "Service '$ServiceName' khong duoc tao sau khi cai dat."
                }
                Info2 "Da cai service '$ServiceName'."

                Step "[6/6] Dang khoi dong service..."
                try {
                    Start-Service -Name $ServiceName -ErrorAction Stop
                    Start-Sleep -Seconds 3
                    $svc = Get-Service -Name $ServiceName
                    if ($svc.Status -ne 'Running') {
                        throw "Service status = $($svc.Status) (khong phai Running)"
                    }
                } catch {
                    Warn2 "Khong the khoi dong service: $_"
                    try {
                        Get-EventLog -LogName Application -Source 'telegraf' -Newest 5 -ErrorAction Stop |
                            Format-Table TimeGenerated, EntryType, Message -AutoSize |
                            Out-String | Write-Host
                    } catch {
                        Warn2 "(Khong doc duoc event log 'telegraf')"
                    }
                    throw "Khong the khoi dong service telegraf."
                }

                Start-Sleep -Seconds 5
                if ((Get-Service -Name $ServiceName).Status -ne 'Running') {
                    throw "Service vua stop sau khi cai!"
                }

                Write-Host ""
                Write-Host "=== CAI DAT THANH CONG ===" -ForegroundColor Green
                Get-Service -Name $ServiceName | Format-Table Name, Status, StartType -AutoSize
                Write-Host "Config : $ConfigPath" -ForegroundColor DarkGray
                Write-Host "Log    : $LogFile"     -ForegroundColor DarkGray
                $script:ExitCode = 0
            } catch {
                Write-Host ""
                Write-Host "=== CAI DAT THAT BAI ===" -ForegroundColor Red
                Write-Host "  $($_.Exception.Message)" -ForegroundColor Red
                Write-Host ""
                Write-Host "Log chi tiet : $LogFile" -ForegroundColor Yellow
                Write-Host "Goi y kiem tra:" -ForegroundColor Yellow
                Write-Host "  - Event Viewer -> Windows Logs -> Application" -ForegroundColor DarkGray
                Write-Host "  - Chay thu: & '$InstallDir\telegraf.exe' --config '$ConfigPath' --test" -ForegroundColor DarkGray
                Write-Host "  - Kiem tra network / firewall / proxy" -ForegroundColor DarkGray
                $script:ExitCode = 1
            } finally {
                if ($script:Logging) {
                    try { Stop-Transcript | Out-Null } catch {}
                }
            }
            exit $script:ExitCode
        """
        code = textwrap.dedent(template).lstrip('\n')
        return code.replace('__CONFIG_URL__', config_url)