# Установка Bufferly в Windows.
#
# Ключи:
#   -Autostart   запускать вместе с сессией (ярлык в папке «Автозагрузка»)
#   -NoDeps      не устанавливать Python-зависимости
#   -Help        показать эту справку
#
# Запуск из PowerShell:
#   powershell -ExecutionPolicy Bypass -File .\install.ps1

param(
    [switch]$Autostart,
    [switch]$NoDeps,
    [switch]$Help
)

$ErrorActionPreference = "Stop"

if ($Help) {
    Get-Content $MyInvocation.MyCommand.Path | Select-Object -First 14 |
        ForEach-Object { $_ -replace '^# ?', '' }
    exit 0
}

$sourceDir = $PSScriptRoot
if (-not $sourceDir) { $sourceDir = (Get-Location).Path }

$dataDir = Join-Path $env:LOCALAPPDATA "Bufferly"
$venvDir = Join-Path $dataDir "venv"
$binDir = Join-Path $env:LOCALAPPDATA "Programs\Bufferly"

Write-Host "Каталог данных: $dataDir"
New-Item -ItemType Directory -Force -Path $dataDir, $binDir | Out-Null

# --- Python ---------------------------------------------------------------
$pythonExe = $null
$pythonArgs = @()
if (Get-Command py -ErrorAction SilentlyContinue) {
    $pythonExe = (Get-Command py).Source
    $pythonArgs = @("-3")
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pythonExe = (Get-Command python).Source
}
if (-not $pythonExe) {
    throw "Python 3 не найден. Установите Python с https://python.org (при установке включите Add Python to PATH)."
}

$venvPython = Join-Path $venvDir "Scripts\python.exe"
if (-not $NoDeps) {
    if (-not (Test-Path $venvPython)) {
        Write-Host "Создаю виртуальное окружение: $venvDir"
        & $pythonExe @pythonArgs -m venv $venvDir
    }
    Write-Host "Устанавливаю зависимости (PySide6, Pygments, markdown)…"
    & $venvPython -m pip install --upgrade pip | Out-Null
    & $venvPython -m pip install -r (Join-Path $sourceDir "requirements.txt")
}

if (-not (Test-Path $venvPython)) {
    throw "Виртуальное окружение не найдено: $venvDir. Запустите установку без --no-deps."
}

Copy-Item -Path (Join-Path $sourceDir "devops-notepad.py") `
    -Destination (Join-Path $dataDir "devops-notepad.py") -Force
Copy-Item -Path (Join-Path $sourceDir "i18n.py") `
    -Destination (Join-Path $dataDir "i18n.py") -Force
$assetsDir = Join-Path $dataDir "assets"
New-Item -ItemType Directory -Force -Path $assetsDir | Out-Null
Copy-Item -Path (Join-Path $sourceDir "assets\icon.png") `
    -Destination (Join-Path $assetsDir "icon.png") -Force
Copy-Item -Path (Join-Path $sourceDir "assets\icon.ico") `
    -Destination (Join-Path $assetsDir "icon.ico") -Force

# --- запускатор -----------------------------------------------------------
$launcher = Join-Path $binDir "Bufferly.bat"
$pythonw = Join-Path $venvDir "Scripts\pythonw.exe"
$appFile = Join-Path $dataDir "devops-notepad.py"
$content = "@echo off`r`n`"$pythonw`" `"$appFile`" %*`r`n"
Set-Content -Path $launcher -Value $content -Encoding ASCII
Write-Host "Запускатор: $launcher"

function New-Shortcut([string]$Path, [string]$Target) {
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($Path)
    $shortcut.TargetPath = $Target
    $shortcut.WorkingDirectory = $dataDir
    $shortcut.Description = "Bufferly"
    $iconFile = Join-Path $dataDir "assets\icon.ico"
    if (Test-Path -LiteralPath $iconFile) {
        $shortcut.IconLocation = $iconFile
    } else {
        $shortcut.IconLocation = "$env:SystemRoot\System32\notepad.exe,0"
    }
    $shortcut.Save()
}

# --- меню «Пуск» ----------------------------------------------------------
try {
    $startMenu = [Environment]::GetFolderPath("Programs")
    New-Shortcut (Join-Path $startMenu "Bufferly.lnk") $launcher
    Write-Host "Ярлык в меню «Пуск»: $(Join-Path $startMenu 'Bufferly.lnk')"
} catch {
    Write-Warning "Не удалось создать ярлык в меню «Пуск»: $_"
}

# --- автозагрузка ---------------------------------------------------------
if ($Autostart) {
    try {
        $startup = [Environment]::GetFolderPath("Startup")
        New-Shortcut (Join-Path $startup "Bufferly.lnk") $launcher
        Write-Host "Автозагрузка: $(Join-Path $startup 'Bufferly.lnk')"
    } catch {
        Write-Warning "Не удалось настроить автозагрузку: $_"
    }
}

Write-Host ""
Write-Host "Готово. Запуск: $launcher"
