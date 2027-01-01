# Start aret. Asks for your Claude API key without showing it, and never saves it.
Set-Location $PSScriptRoot
if (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue) {
    Write-Host "Something is already using port 8000, most likely another aret window."
    Write-Host "Close that window (or press Ctrl+C in it), then run this again."
    exit 1
}

# Keep only the key itself, without quotes, spaces or hidden characters from pasting.
function Get-CleanKey($text) {
    if (($text -replace '[^\x21-\x7E]', '') -match 'sk-ant-[A-Za-z0-9_-]+') { $Matches[0] } else { '' }
}

# Check the key with the same code the Email page uses. This is free.
# Returns "works", "refused: reason" or "unknown: reason".
function Test-Key($key) {
    $env:ANTHROPIC_API_KEY = $key
    $answer = .\.venv\Scripts\python.exe -m app.check_key | Select-Object -Last 1
    $env:ANTHROPIC_API_KEY = $null
    if ($answer) { $answer } else { 'unknown: the check did not run' }
}

# Settings for other tools, such as OpenRouter, would break the connection to Claude.
# This clears them for aret only. Your terminal keeps them.
foreach ($name in 'ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_CUSTOM_HEADERS') {
    if (Test-Path "Env:$name") {
        Write-Host "  Ignoring $name, which is set for another tool."
        Remove-Item "Env:$name"
    }
}

# A key already set in this window is tried first. If it fails, aret asks for another.
$key = Get-CleanKey $env:ANTHROPIC_API_KEY
$source = 'already set in this window'
$env:ANTHROPIC_API_KEY = $null
while ($true) {
    if (-not $key) {
        Write-Host ""
        Write-Host "  CLAUDE API KEY NEEDED" -ForegroundColor Cyan
        Write-Host "  1. Copy your key from https://platform.claude.com/settings/keys"
        Write-Host "  2. Come back here and press Enter. There is no need to paste."
        Write-Host "  (Or type S and press Enter to start without Claude.)"
        $secret = Read-Host "  Press Enter when the key is copied" -AsSecureString
        $typed = [Net.NetworkCredential]::new("", $secret).Password
        if ($typed.Trim() -eq 's') { break }
        $key = Get-CleanKey $typed  # pasting still works
        $source = 'you pasted'
        if (-not $key) { $key = Get-CleanKey (Get-Clipboard -Raw); $source = 'you last copied' }
        if (-not $key) {
            Write-Host "  No Claude key was copied. A key starts with sk-ant-." -ForegroundColor Yellow
            continue
        }
    }
    Write-Host "  Checking the key $source. This can take 15 seconds..."
    $result = Test-Key $key
    if ($result -like 'refused*') {
        Write-Host "  Claude $result" -ForegroundColor Yellow
        if ($key -notlike 'sk-ant-api*') { Write-Host "  This is not a normal API key. Choose 'Create key' on the API keys page." }
        elseif ($key.Length -lt 90) { Write-Host "  It has only $($key.Length) characters, so part of it is probably missing. Use the Copy button." }
        else { Write-Host "  It was copied in full, so it has probably been deleted or switched off. Create a new one." }
        $key = ''
        continue
    }
    $env:ANTHROPIC_API_KEY = $key
    if ($result -eq 'works') { Write-Host "  Claude accepted the key $source." -ForegroundColor Green }
    else { Write-Host "  The key could not be checked ($result). Starting anyway." -ForegroundColor Yellow }
    break
}
Write-Host "Starting aret. This can take 15 seconds. Close this window to stop it."
$open = { while ($true) { try { Invoke-WebRequest http://localhost:8000 -UseBasicParsing | Out-Null; Start-Process http://localhost:8000; break } catch { Start-Sleep 1 } } }
Start-Job $open | Out-Null
.\.venv\Scripts\python.exe -m uvicorn app.main:app --port 8000
