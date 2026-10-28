# PowerShell commands for daily use (run from the project folder)

```powershell
$key = (Select-String .env -Pattern '^ADMIN_KEY=(.*)$').Matches[0].Groups[1].Value
$h   = @{ "X-Admin-Key" = $key }
$py  = ".\.venv\Scripts\python.exe"
```

## Server
```powershell
& $py -m uvicorn app.main:app --host 127.0.0.1 --port 8000        # start (Ctrl+C stops)
Invoke-RestMethod http://127.0.0.1:8000/health
Start-Process "http://127.0.0.1:8000/dashboard?key=$key"
```

## Public URL for the ElevenLabs webhook (separate window)
```powershell
winget install ngrok.ngrok          # once
ngrok config add-authtoken YOUR_NGROK_TOKEN   # once
ngrok http 8000                     # copy the https URL, add /webhooks/elevenlabs
```

## Campaign control
```powershell
Invoke-RestMethod -Method Post -Headers $h "http://127.0.0.1:8000/campaign/run-once?limit=2"   # one manual batch
Invoke-RestMethod -Method Post -Headers $h http://127.0.0.1:8000/campaign/start                 # start the auto loop
Invoke-RestMethod -Headers $h http://127.0.0.1:8000/campaign/status
Invoke-RestMethod -Method Post -Headers $h http://127.0.0.1:8000/campaign/stop                  # stop the loop
Invoke-RestMethod -Headers $h http://127.0.0.1:8000/stats | ConvertTo-Json -Depth 5
```

## Do-not-call and follow-ups
```powershell
Invoke-RestMethod -Method Post -Headers ($h + @{"Content-Type"="application/json"}) `
  -Uri http://127.0.0.1:8000/suppress -Body '{"phone":"9876543210","reason":"asked to stop"}'
Invoke-WebRequest "http://127.0.0.1:8000/export/followups.csv?key=$key" -OutFile followups.csv
```

## Going live (only after the checklist is complete)
```powershell
(Get-Content .env) -replace '^DRY_RUN=.*','DRY_RUN=false' -replace '^MAX_CONCURRENT=.*','MAX_CONCURRENT=1' | Set-Content .env
# restart the server, call yourself first, then raise MAX_CONCURRENT to 4-5
```

## Back to safe mode instantly
```powershell
Invoke-RestMethod -Method Post -Headers $h http://127.0.0.1:8000/campaign/stop
(Get-Content .env) -replace '^DRY_RUN=.*','DRY_RUN=true' | Set-Content .env
```
