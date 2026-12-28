$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
py -3.13 -m venv .venv
if ($LASTEXITCODE) { throw "Python 3.13 not found. Install it and reopen PowerShell." }
.venv\Scripts\python -m pip install --upgrade pip
.venv\Scripts\python -m pip install -r requirements.txt
if ($LASTEXITCODE) { throw "Package install failed." }
ollama pull qwen3.5:4b
if ($LASTEXITCODE) { throw "Model download failed. Is Ollama running?" }
Write-Host "Done. Double-click run.bat to start Jarvis."
