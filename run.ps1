# Starts the event photo app. Type .\run.ps1 in PowerShell; see README.md if Windows blocks it.
Set-Location $PSScriptRoot
$Host.UI.RawUI.WindowTitle = 'Event photos'
$code = 1
try {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw 'uv is not installed. Get it from https://docs.astral.sh/uv/' }
    if (-not (Test-Path 'frontend/dist/index.html')) {
        Push-Location frontend
        try {
            npm.cmd install; if ($LASTEXITCODE) { throw 'npm install failed (see above).' }
            npm.cmd run build; if ($LASTEXITCODE) { throw 'Building the web page failed (see above).' }
        } finally { Pop-Location }
    }
    Write-Host 'Starting...'
    uv run python -m backend @args
    $code = $LASTEXITCODE
    if ($code) { Write-Host "`nThe app stopped with exit code $code. Details are above, and in data\error.log if it crashed." -ForegroundColor Red }
} catch {
    Write-Host "`n$_" -ForegroundColor Red
} finally {
    if (-not [Console]::IsInputRedirected) { Read-Host "`nPress Enter to close" | Out-Null }
}
exit $code
