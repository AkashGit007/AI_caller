<#
 Novatech AI caller v2 - one-go setup for Windows PowerShell.

 Run from the project folder (the one containing app\ and create_agent.py):
     Set-ExecutionPolicy -Scope Process Bypass
     .\setup-all.ps1

 Safe by default: DRY_RUN stays true, so NOTHING is dialled. Re-running is safe.
 Real calls only start after you edit .env yourself and set DRY_RUN=false.
#>
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Set-EnvValue($Name, $Value) {
    $lines = Get-Content .env
    if ($lines -match "^$Name=") { $lines = $lines -replace "^$Name=.*", "$Name=$Value" }
    else { $lines += "$Name=$Value" }
    Set-Content .env $lines -Encoding UTF8
}
function Get-EnvValue($Name) {
    $m = Select-String -Path .env -Pattern "^$Name=(.*)$" | Select-Object -First 1
    if ($m) { $m.Matches[0].Groups[1].Value } else { "" }
}
function Plain($secure) {
    [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
}

# 1. Python check
Write-Host "`n[1/9] Checking Python..." -ForegroundColor Cyan
python --version
if ($LASTEXITCODE -ne 0) { throw "Python 3.10+ is required. Install it from python.org and tick 'Add to PATH'." }

# 2. Virtual environment and packages (uses the venv's python directly, no activation needed)
Write-Host "`n[2/9] Creating virtual environment and installing packages..." -ForegroundColor Cyan
if (-not (Test-Path .venv)) { python -m venv .venv }
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
& $py -m pip install --upgrade pip
& $py -m pip install -r requirements.txt httpx

# 3. .env file
Write-Host "`n[3/9] Preparing .env ..." -ForegroundColor Cyan
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Get-EnvValue "ADMIN_KEY")) {
    $bytes = New-Object byte[] 24
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    Set-EnvValue "ADMIN_KEY" ([Convert]::ToBase64String($bytes) -replace '[^A-Za-z0-9]', 'x')
}
if (-not (Get-EnvValue "ELEVENLABS_API_KEY")) {
    Set-EnvValue "ELEVENLABS_API_KEY" (Plain (Read-Host "Paste your ElevenLabs API key" -AsSecureString))
}
if (-not (Get-EnvValue "VOICE_ID")) {
    $v = Read-Host "Paste the VOICE_ID you picked in the ElevenLabs Voice Library (Enter to use the sample voice)"
    if ($v) { Set-EnvValue "VOICE_ID" $v }
}
Set-EnvValue "DRY_RUN" "true"      # always forced to safe mode by this script
Write-Host ".env ready. DRY_RUN=true (no real calls)."

# 4. Tests
Write-Host "`n[4/9] Running tests..." -ForegroundColor Cyan
& $py -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed. Stop here and fix before continuing." }

# 5. Create the ElevenLabs agent (only once)
Write-Host "`n[5/9] Creating the ElevenLabs agent..." -ForegroundColor Cyan
if (-not (Get-EnvValue "AGENT_ID")) {
    $ErrorActionPreference = "Continue"     # let Python's real error text through
    $out = & $py create_agent.py 2>&1 | ForEach-Object { "$_" } | Out-String
    $ErrorActionPreference = "Stop"
    Write-Host $out
    if ($out -match "Agent created with ID:\s*(\S+)") { Set-EnvValue "AGENT_ID" $Matches[1] }
    else { throw "Could not read the agent id. Check the error above (API key, voice id, plan limits)." }
} else {
    Write-Host "AGENT_ID already set: pushing the latest prompt and settings to it..."
    & $py update_agent.py
    if ($LASTEXITCODE -ne 0) { throw "update_agent.py failed. Check the error above." }
}

# 6. Import leads
Write-Host "`n[6/9] Importing leads..." -ForegroundColor Cyan
& $py import_leads.py data/sample_leads.csv
$ans = Read-Host "Import the 1,337 Karnataka schools too? Only answer Y if you hold real permission/consent evidence (Y/N)"
if ($ans -eq "Y") {
    $src = Read-Host "Where did the permission come from (e.g. 'Opt-in list, Oct 2026')"
    $evi = Read-Host "Describe the evidence you hold (file name, form ids, etc.)"
    if ($src -and $evi) {
        & $py import_leads.py data/karnataka_schools_clean.csv --consent-source "$src" --consent-evidence "$evi"
    } else { Write-Host "Both answers are required. Karnataka file NOT imported." -ForegroundColor Yellow }
} else { Write-Host "Skipped. Those schools stay out of the database (the safe default)." }

# 7. Start the server in its own window
Write-Host "`n[7/9] Starting the server in a new window..." -ForegroundColor Cyan
Start-Process powershell -ArgumentList "-NoExit", "-Command", "Set-Location '$PSScriptRoot'; & '$py' -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
Start-Sleep -Seconds 6

# 8. Dry-run check of every endpoint
Write-Host "`n[8/9] Dry-run check..." -ForegroundColor Cyan
$key = Get-EnvValue "ADMIN_KEY"
$h = @{ "X-Admin-Key" = $key }
Invoke-RestMethod http://127.0.0.1:8000/health
Invoke-RestMethod -Method Post -Headers $h "http://127.0.0.1:8000/campaign/run-once?limit=3" | ConvertTo-Json -Depth 5
Invoke-RestMethod -Headers $h http://127.0.0.1:8000/campaign/status | ConvertTo-Json

# 9. What is left for you
Write-Host "`n[9/9] Done. Your admin key and dashboard:" -ForegroundColor Green
Write-Host "  Dashboard: http://127.0.0.1:8000/dashboard?key=$key"
Write-Host "  Follow-ups CSV: http://127.0.0.1:8000/export/followups.csv?key=$key"
Write-Host "`nSTILL MANUAL (cannot be scripted): see the checklist in the chat/README - ElevenLabs dashboard, Exotel, webhook, ngrok." -ForegroundColor Yellow
