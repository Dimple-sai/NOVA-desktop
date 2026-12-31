$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$python = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$compiler = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
if (!(Test-Path -LiteralPath $python)) { throw "Create the Python virtual environment first." }
if (!(Test-Path -LiteralPath $compiler)) { throw "Install Inno Setup 6 or update the compiler path." }
& $python -m unittest discover -s tests -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }
& $python -m PyInstaller --noconfirm --distpath dist-gui --workpath build-gui nova_windows.spec
if ($LASTEXITCODE -ne 0) { throw "Windows build failed." }
& $compiler installer\NOVA.iss
if ($LASTEXITCODE -ne 0) { throw "Installer build failed." }
