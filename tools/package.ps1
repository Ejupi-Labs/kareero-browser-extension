param([Parameter(Mandatory = $true)][string]$OutputDirectory, [switch]$FirefoxDelivery, [switch]$BrowserSession)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($FirefoxDelivery -and $BrowserSession) { throw "Choose one optional package." }

if (-not [System.IO.Path]::IsPathFullyQualified($OutputDirectory)) { throw 'OutputDirectory must be an absolute path.' }
$source = Join-Path (Split-Path -Parent $PSScriptRoot) 'src'
$leaves = @('popup.html', 'popup.css', 'popup.mjs', 'listing.mjs', 'listing-delivery-client.mjs', 'icons/kareero-16.png', 'icons/kareero-32.png', 'icons/kareero-48.png', 'icons/NOTICE.md')
$chromiumDelivery = @('listing-delivery-protocol.mjs', 'listing-delivery-background.mjs')
foreach ($leaf in ($leaves + $chromiumDelivery)) { if (-not (Test-Path -LiteralPath (Join-Path $source $leaf) -PathType Leaf)) { throw "Missing runtime file: $leaf" } }
foreach ($engine in @('chromium', 'firefox')) { if (-not (Test-Path -LiteralPath (Join-Path $source "manifest.$engine.json") -PathType Leaf)) { throw 'Missing manifest.' } }
if (-not (Test-Path -LiteralPath $OutputDirectory)) { New-Item -ItemType Directory -Path $OutputDirectory | Out-Null }
$output = (Resolve-Path -LiteralPath $OutputDirectory).Path
if (-not (Test-Path -LiteralPath $output -PathType Container)) { throw 'OutputDirectory is not a directory.' }
$packages = @(@('chromium', 'kareero-chromium.zip'), @('firefox', 'kareero-firefox.xpi'))
if ($FirefoxDelivery) {
  $packages = ,@('firefox-paired', 'kareero-firefox-paired.xpi')
  foreach ($leaf in @('manifest.firefox-paired.json', 'firefox-listing-background.mjs', 'firefox-transfer-permission.mjs')) {
    if (-not (Test-Path -LiteralPath (Join-Path $source $leaf) -PathType Leaf)) { throw "Missing runtime file: $leaf" }
  }
}
$sessionLeaves = @('browser-session.html', 'browser-session-popup.mjs', 'browser-session.mjs',
  'browser-session-page.mjs', 'browser-session-wire.mjs', 'popup.css',
  'icons/kareero-16.png', 'icons/kareero-32.png', 'icons/kareero-48.png', 'icons/NOTICE.md')
if ($BrowserSession) {
  $packages = ,@('browser-session', 'kareero-browser-session.zip')
  foreach ($leaf in ($sessionLeaves + 'manifest.browser-session.json')) {
    if (-not (Test-Path -LiteralPath (Join-Path $source $leaf) -PathType Leaf)) { throw "Missing runtime file: $leaf" }
  }
}
foreach ($package in $packages) { if (Test-Path -LiteralPath (Join-Path $output $package[1])) { throw 'Output package already exists.' } }
Add-Type -AssemblyName System.IO.Compression
foreach ($package in $packages) {
  $path = Join-Path $output $package[1]
  $file = [System.IO.File]::Open($path, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
  try {
    $zip = [System.IO.Compression.ZipArchive]::new($file, [System.IO.Compression.ZipArchiveMode]::Create, $true)
    try {
      $mapping = @([pscustomobject]@{ Source = "manifest.$($package[0]).json"; Name = 'manifest.json' })
      $baseLeaves = if ($package[0] -eq 'browser-session') { $sessionLeaves } else { $leaves }
      foreach ($leaf in $baseLeaves) { $mapping += [pscustomobject]@{ Source = $leaf; Name = $leaf } }
      if ($package[0] -in @('chromium','firefox-paired')) {
        foreach ($leaf in $chromiumDelivery) { $mapping += [pscustomobject]@{ Source = $leaf; Name = $leaf } }
      }
      if ($package[0] -eq 'firefox-paired') {
        foreach ($leaf in @('firefox-listing-background.mjs','firefox-transfer-permission.mjs')) {
          $mapping += [pscustomobject]@{ Source = $leaf; Name = $leaf }
        }
      }
      foreach ($entry in $mapping) {
        $input = [System.IO.File]::OpenRead((Join-Path $source $entry.Source))
        try { $zipEntry = $zip.CreateEntry($entry.Name, [System.IO.Compression.CompressionLevel]::Optimal); $zipEntry.LastWriteTime = [DateTimeOffset]::new(2000, 1, 1, 0, 0, 0, [TimeSpan]::Zero); $outputStream = $zipEntry.Open(); try { $input.CopyTo($outputStream) } finally { $outputStream.Dispose() } } finally { $input.Dispose() }
      }
    } finally { $zip.Dispose() }
  } finally { $file.Dispose() }
  Write-Output $path
}
