# Launch Claude Code with the Google OAuth settings from .env loaded.
# Claude Code only expands ${VAR} in .mcp.json from its own process environment,
# and it does not read .env itself, so load it here first.
$envFile = Join-Path $PSScriptRoot '.env'
if (Test-Path $envFile) {
  Get-Content $envFile | ForEach-Object {
    if ($_ -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$') {
      Set-Item -Path "env:$($Matches[1])" -Value $Matches[2]
    }
  }
} else {
  Write-Warning ".env not found at $envFile"
}
# Open Google sign-in pages in Chrome (Python's webbrowser honors BROWSER).
if (-not $env:BROWSER -and (Test-Path 'C:\Program Files\Google\Chrome\Application\chrome.exe')) {
  $env:BROWSER = '"C:\Program Files\Google\Chrome\Application\chrome.exe" %s'
}
Set-Location $PSScriptRoot
claude @args
