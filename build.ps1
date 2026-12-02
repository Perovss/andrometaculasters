# Сборка бинарников Andrometaculasters для Windows через PyInstaller.
#
# Создаёт dist\:
#   * Andrometaculasters-<version>-windows-<arch>-onedir.zip — папка с приложением;
#   * Andrometaculasters-<version>-windows-<arch>.exe         — один файл.
#
# Ключи:
#   -Variant all|onefile|onedir   что собирать (по умолчанию all)
#   -NoDeps                       не устанавливать зависимости
#   -Help                         показать эту справку
#
# Запуск из PowerShell:
#   powershell -ExecutionPolicy Bypass -File .\build.ps1

param(
    [ValidateSet("all", "onefile", "onedir")]
    [string]$Variant = "all",
    [switch]$NoDeps,
    [switch]$Help
)

$ErrorActionPreference = "Stop"

if ($Help) {
    Get-Content $MyInvocation.MyCommand.Path | Select-Object -First 14 |
        ForEach-Object { $_ -replace '^# ?', '' }
    exit 0
}

Set-Location -Path $PSScriptRoot
$root = (Get-Location).Path

$Name = "Andrometaculasters"
$versionMatch = Select-String -Path "devops-notepad.py" -Pattern '^APP_VERSION = "(.*)"'
if (-not $versionMatch) { throw "Не удалось определить версию из devops-notepad.py" }
$Version = $versionMatch.Matches[0].Groups[1].Value

$arch = switch ($env:PROCESSOR_ARCHITECTURE) {
    "AMD64" { "x64" }
    "ARM64" { "arm64" }
    default { $env:PROCESSOR_ARCHITECTURE.ToLower() }
}

# --- Python -----------------------------------------------------------------
$pythonExe = $null
$pythonArgs = @()
if ($env:PYTHON) {
    $pythonExe = $env:PYTHON
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pythonExe = (Get-Command python).Source
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $pythonExe = (Get-Command py).Source
    $pythonArgs = @("-3")
}
if (-not $pythonExe) {
    throw "Python 3 не найден. Установите Python с https://python.org и включите Add Python to PATH."
}

$venvDir = ".build-venv"
$venvPython = Join-Path $venvDir "Scripts\python.exe"
if (-not $NoDeps) {
    if (-not (Test-Path $venvPython)) {
        Write-Host "Создаю окружение сборки: $venvDir"
        & $pythonExe @pythonArgs -m venv $venvDir
    }
    & $venvPython -m pip install --quiet --upgrade pip
    Write-Host "Устанавливаю зависимости сборки…"
    & $venvPython -m pip install --quiet -r requirements.txt "pyinstaller>=6.10"
} elseif (-not (Test-Path $venvPython)) {
    throw "Окружение сборки не найдено: $venvDir. Запустите без -NoDeps."
}

Remove-Item -Recurse -Force build, dist -ErrorAction SilentlyContinue

$common = @(
    "--noconfirm",
    "--clean",
    "--name", $Name,
    "--collect-all", "pygments",
    "--collect-all", "markdown",
    "--exclude-module", "tkinter",
    "--icon", (Join-Path $root "assets\icon.ico")
)
if (Test-Path (Join-Path $root "assets\icon.png")) {
    $common += @("--add-data", "$(Join-Path $root 'assets\icon.png');assets")
}

function Build-Variant([string]$kind) {
    $pyArgs = $common + @(
        "--windowed",
        "--distpath", (Join-Path "dist" $kind),
        "--workpath", (Join-Path "build" $kind),
        "--specpath", (Join-Path "build" "spec-$kind")
    )
    if ($kind -eq "onefile") { $pyArgs += "--onefile" }
    $pyArgs += (Join-Path $root "devops-notepad.py")
    Write-Host "Сборка ($kind)…"
    & $venvPython -m PyInstaller @pyArgs
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller завершился с ошибкой ($kind)" }
}

function Test-Variant([string]$kind) {
    $exe = Join-Path (Join-Path "dist" $kind) "$Name.exe"
    if (-not (Test-Path $exe)) { throw "Не найден бинарник для проверки ($kind)" }
    Write-Host "Проверка ($kind): $exe --check"
    $process = Start-Process -FilePath $exe -ArgumentList "--check" `
        -Wait -PassThru -NoNewWindow
    if ($process.ExitCode -ne 0) { throw "Проверка зависимостей не прошла ($kind)" }
}

if ($Variant -in @("all", "onedir")) {
    Build-Variant "onedir"
    Test-Variant "onedir"
}
if ($Variant -in @("all", "onefile")) {
    Build-Variant "onefile"
    Test-Variant "onefile"
}

# --- упаковка ---------------------------------------------------------------
if (Test-Path "dist\onedir\$Name") {
    $zip = "dist\$Name-$Version-windows-$arch-onedir.zip"
    Compress-Archive -Path "dist\onedir\$Name" -DestinationPath $zip -Force
    Write-Host "Архив: $zip"
}
if (Test-Path "dist\onefile\$Name.exe") {
    $exe = "dist\$Name-$Version-windows-$arch.exe"
    Copy-Item "dist\onefile\$Name.exe" $exe -Force
    Write-Host "Файл: $exe"
}

Write-Host ""
Write-Host "Готово. Файлы в dist\:"
Get-ChildItem dist | Format-Table Name, Length
