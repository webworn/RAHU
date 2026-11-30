# Launch Claude Code with the Google OAuth settings from .env loaded.
# Claude Code only expands ${VAR} in .mcp.json from its own process environment,
# and it does not read .env itself, so load it here first.
$envFile = Join-Path $PSScriptRoot '.env'
if (Test-Path $envFile) {
  foreach ($line in Get-Content $envFile) {
    $line = $line.Trim()
    if ($line -eq '' -or $line.StartsWith('#')) { continue }
    if ($line -match '^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
      $name = $Matches[1]; $value = $Matches[2].Trim()
      if ($value -match '^"(.*)"\s*(#.*)?$' -or $value -match "^'(.*)'\s*(#.*)?$") {
        $value = $Matches[1]                       # quoted: take what is inside the quotes
      } else {
        $value = ($value -replace '\s+#.*$', '')   # unquoted: drop an inline " # comment"
      }
      Set-Item -Path "env:$name" -Value $value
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
