$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (!(Test-Path -LiteralPath '.venv\Scripts\python.exe')) { python -m venv .venv }
& '.\.venv\Scripts\python.exe' -m pip install -r apps/api/requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed' }
if (!(Test-Path -LiteralPath 'node_modules')) { npm install }
$server = Start-Process -FilePath "$PSScriptRoot\.venv\Scripts\python.exe" -ArgumentList '-m','uvicorn','apps.api.main:app','--host','127.0.0.1','--port','8000','--no-access-log' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru
$worker = Start-Process -FilePath "$PSScriptRoot\.venv\Scripts\python.exe" -ArgumentList '-m','apps.api.worker' -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -PassThru
try { npm run dev } finally {
    if (!$worker.HasExited) { Stop-Process -Id $worker.Id }
    if (!$server.HasExited) { Stop-Process -Id $server.Id }
}
