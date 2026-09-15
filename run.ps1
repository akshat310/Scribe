# Starts the API (which also serves the built frontend) on http://localhost:8000
param([string]$Python = "python")
Set-Location "$PSScriptRoot\backend"
& $Python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
