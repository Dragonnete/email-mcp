$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$env:PYTHONIOENCODING = "utf-8"

function Update-PathFromSystem {
    $machine = [Environment]::GetEnvironmentVariable("Path", "Machine")
    $user = [Environment]::GetEnvironmentVariable("Path", "User")
    $env:Path = "$machine;$user;$env:USERPROFILE\.local\bin"
}

function Test-Command($name) {
    return [bool](Get-Command $name -ErrorAction SilentlyContinue)
}

function Install-WithWinget($id, $label) {
    if (-not (Test-Command "winget")) {
        throw "winget not found. Install $label manually and run this script again."
    }
    Write-Host "Installing: $label (if Windows asks for permission, click Yes)"
    winget install -e --id $id --accept-source-agreements --accept-package-agreements
    Update-PathFromSystem
}

function Stop-Setup($code) {
    Write-Host ""
    Read-Host "Press Enter to close this window"
    exit $code
}

try {
    Write-Host "== 1/3 Node.js and uv =="

    if (-not (Test-Command "node")) {
        Install-WithWinget "OpenJS.NodeJS.LTS" "Node.js LTS (https://nodejs.org)"
    }
    if (-not (Test-Command "uv")) {
        Install-WithWinget "astral-sh.uv" "uv (https://docs.astral.sh/uv)"
    }
    if (-not (Test-Command "node") -or -not (Test-Command "uv")) {
        throw "The programs were installed but are not visible yet. Close PowerShell, open it again and run this script again."
    }
    Write-Host "Node.js $(node --version), $(uv --version)"

    Write-Host ""
    Write-Host "== 2/3 wrangler (npm install) =="
    & npm.cmd install
    if ($LASTEXITCODE -ne 0) { throw "npm install failed." }

    Write-Host ""
    Write-Host "== 3/3 Cloudflare =="
    & uv run python scripts/setup_helper.py
    if ($LASTEXITCODE -ne 0) { throw "Setup stopped (see the error above)." }

    Stop-Setup 0
}
catch {
    Write-Host ""
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    Stop-Setup 1
}