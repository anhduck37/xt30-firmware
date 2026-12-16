@echo off
setlocal
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONUNBUFFERED=1"
set "XT30_PACKAGE=%~dp0"
set "pick=$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Windows.Forms; $dialog=New-Object System.Windows.Forms.FolderBrowserDialog; $dialog.Description='Select the folder with the four official DAT files'; $dialog.ShowNewFolderButton=$false; if ($dialog.ShowDialog() -ne 'OK') { exit 0 }; $folder=$dialog.SelectedPath; $entry=Join-Path $env:XT30_PACKAGE 'generator\build.py';"
set "installed=if (Get-Command py.exe -ErrorAction SilentlyContinue) { & py.exe -3.11 -c 'import sys; raise SystemExit(0 if sys.maxsize > 2**32 else 1)' 2>$null; if ($LASTEXITCODE -eq 0) { & py.exe -3.11 -X utf8 $entry --input-dir $folder; exit $LASTEXITCODE } };"
set "runtime=if (-not [Environment]::Is64BitOperatingSystem) { throw 'Windows x64 is required' }; Write-Host 'Preparing Python 3.11.9 from python.org...'; [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12; $tempRoot=[IO.Path]::GetFullPath([IO.Path]::GetTempPath()).TrimEnd('\')+'\'; $runtime=Join-Path $tempRoot ('xt30-python-' + [Guid]::NewGuid().ToString('N')); New-Item -ItemType Directory -Path $runtime | Out-Null;"
set "fetch=try { $zip=Join-Path $runtime 'python.zip'; Invoke-WebRequest -UseBasicParsing -TimeoutSec 60 -Uri 'https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-amd64.zip' -OutFile $zip; if ((Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash -ne '009d6bf7e3b2ddca3d784fa09f90fe54336d5b60f0e0f305c37f400bf83cfd3b') { throw 'Python download checksum mismatch' }; Expand-Archive -LiteralPath $zip -DestinationPath $runtime; & (Join-Path $runtime 'python.exe') -X utf8 $entry --input-dir $folder; exit $LASTEXITCODE }"
set "cleanup=finally { $valid=(Get-Item -LiteralPath $runtime).FullName; if ($valid.StartsWith($tempRoot,[StringComparison]::OrdinalIgnoreCase) -and (Split-Path $valid -Leaf) -match '^xt30-python-[0-9a-f]{32}$') { Remove-Item -LiteralPath $valid -Recurse -Force } }"
powershell.exe -NoProfile -STA -Command "%pick% %installed% %runtime% %fetch% %cleanup%"
if errorlevel 1 (
    echo.
    echo Build stopped. See the message above and docs\BUILD.md.
    pause
    exit /b 1
)
