param(
  [Parameter(Mandatory = $true)][string]$OutputDirectory,
  [switch]$FirefoxDelivery,
  [switch]$BrowserSession,
  [switch]$Companion,
  [string]$BrowserSessionPublicKeyFile,
  [string]$ExpectedBrowserSessionId
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if (([int]$FirefoxDelivery.IsPresent + [int]$BrowserSession.IsPresent + [int]$Companion.IsPresent) -gt 1) { throw "Choose one optional package." }

function Read-BrowserSessionPublicKey([string]$Path, [string]$ExtensionId) {
  if (-not [System.IO.Path]::IsPathFullyQualified($Path) -or $ExtensionId -cnotmatch '^[a-p]{32}$') {
    throw 'Provide an absolute public-key path and the approved Chrome extension ID.'
  }
  try {
    $stream = [System.IO.File]::OpenRead($Path)
    try {
      if ($stream.Length -lt 1 -or $stream.Length -gt 4096) { throw 'Size' }
      $reader = [System.IO.StreamReader]::new($stream, [System.Text.Encoding]::ASCII)
      $encoded = $reader.ReadToEnd() -creplace '\r?\n\z', ''
    } finally { $stream.Dispose() }
    $bytes = [Convert]::FromBase64String($encoded)
    if ([Convert]::ToBase64String($bytes) -cne $encoded) { throw 'Encoding' }

    $der = [System.Formats.Asn1.AsnEncodingRules]::DER
    $outer = [System.Formats.Asn1.AsnReader]::new([System.ReadOnlyMemory[byte]]::new($bytes), $der)
    $public = $outer.ReadSequence()
    $algorithm = $public.ReadSequence()
    if ($algorithm.ReadObjectIdentifier() -cne '1.2.840.113549.1.1.1') { throw 'Algorithm' }
    $algorithm.ReadNull()
    $algorithm.ThrowIfNotEmpty()
    $unusedBits = 0
    $publicBits = $public.ReadBitString([ref]$unusedBits)
    $public.ThrowIfNotEmpty()
    $outer.ThrowIfNotEmpty()
    $rsa = [System.Formats.Asn1.AsnReader]::new([System.ReadOnlyMemory[byte]]::new($publicBits), $der)
    $key = $rsa.ReadSequence()
    $modulus = $key.ReadInteger()
    $exponent = $key.ReadInteger()
    $key.ThrowIfNotEmpty()
    $rsa.ThrowIfNotEmpty()
    if ($unusedBits -ne 0 -or $modulus.Sign -ne 1 -or $modulus.IsEven -or $modulus.GetBitLength() -lt 2048 -or
        $modulus.GetBitLength() -gt 4096 -or $exponent -lt 3 -or $exponent.IsEven -or $exponent -ge $modulus) {
      throw 'RSA key'
    }
  } catch { throw 'Expected one canonical base64 RSA public key.' }

  $hex = [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($bytes)).Substring(0, 32)
  $computedId = -join @(foreach ($digit in $hex.ToCharArray()) { [char](97 + [Convert]::ToInt32([string]$digit, 16)) })
  if ($computedId -cne $ExtensionId) { throw 'Public key does not match the approved Chrome extension ID.' }
  return $encoded
}

if (-not [System.IO.Path]::IsPathFullyQualified($OutputDirectory)) { throw 'OutputDirectory must be an absolute path.' }
function Get-PackageOutputDirectory {
  if (-not (Test-Path -LiteralPath $OutputDirectory)) { New-Item -ItemType Directory -Path $OutputDirectory | Out-Null }
  $output = (Resolve-Path -LiteralPath $OutputDirectory).Path
  if (-not (Test-Path -LiteralPath $output -PathType Container)) { throw 'OutputDirectory is not a directory.' }
  return $output
}

if ($Companion) {
  if ($PSBoundParameters.ContainsKey('BrowserSessionPublicKeyFile') -or $PSBoundParameters.ContainsKey('ExpectedBrowserSessionId')) {
    throw 'The read-only package uses its own pinned development identity.'
  }
  $output = Get-PackageOutputDirectory
  $python = if ($IsWindows) { 'python' } else { 'python3' }
  $builder = Join-Path (Split-Path -Parent $PSScriptRoot) 'companion/package.py'
  $path = Join-Path $output 'kareero-companion.zip'
  & $python -B $builder $path | Out-Null
  if ($LASTEXITCODE -ne 0) { throw 'Companion packaging failed.' }
  Write-Output $path
  return
}
$source = Join-Path (Split-Path -Parent $PSScriptRoot) 'src'
$sessionManifest = $null
$portalScript = $null
if ($PSBoundParameters.ContainsKey('BrowserSessionPublicKeyFile') -or $PSBoundParameters.ContainsKey('ExpectedBrowserSessionId')) {
  if (-not $BrowserSession -or -not $BrowserSessionPublicKeyFile -or -not $ExpectedBrowserSessionId) {
    throw 'A stable identity requires the browser session package, public key and expected extension ID.'
  }
} elseif ($BrowserSession) {
  $BrowserSessionPublicKeyFile = Join-Path $PSScriptRoot 'companion-development-public-key.txt'
  $ExpectedBrowserSessionId = 'ecmebohahpppjkdmbelpjhgjajogncjk'
}
if ($BrowserSession) {
  $key = Read-BrowserSessionPublicKey $BrowserSessionPublicKeyFile $ExpectedBrowserSessionId
  $manifest = Get-Content -LiteralPath (Join-Path $source 'manifest.browser-session.json') -Raw | ConvertFrom-Json -AsHashtable
  if ($manifest.Contains('key')) { throw 'Browser session manifest already declares an identity.' }
  $manifest['key'] = $key
  $sessionManifest = [System.Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $manifest -Depth 10 -Compress))
  $modules = @(
    @('browser-hosted-application.mjs', 'hostedApplicationRoute'),
    @('browser-portal-page.mjs', 'createPortalFormEvaluator')
  )
  $portalParts = foreach ($module in $modules) {
    $moduleSource = Get-Content -LiteralPath (Join-Path $source $module[0]) -Raw
    $declaration = 'export function ' + $module[1]
    if ($moduleSource.IndexOf($declaration) -lt 0 -or $moduleSource.IndexOf($declaration) -ne $moduleSource.LastIndexOf($declaration)) {
      throw 'Unexpected portal module declaration.'
    }
    if ($module[0] -eq 'browser-portal-page.mjs') {
      $import = "import { hostedApplicationRoute } from './browser-hosted-application.mjs';"
      if (-not $moduleSource.StartsWith($import, [StringComparison]::Ordinal)) { throw 'Unexpected portal module import.' }
      $moduleSource = $moduleSource.Substring($import.Length)
    }
    $moduleSource.Replace($declaration, ('function ' + $module[1])).Replace("`r`n", "`n")
  }
  $portalParts += (Get-Content -LiteralPath (Join-Path $source 'browser-portal-isolated.js') -Raw).Replace("`r`n", "`n")
  $portalScript = [System.Text.Encoding]::UTF8.GetBytes("(() => {`n'use strict';`n" + ($portalParts -join "`n") + "`n})();`n")
}
$leaves = @('popup.html', 'popup.css', 'popup.mjs', 'listing.mjs', 'listing-delivery-client.mjs', 'icons/kareero-16.png', 'icons/kareero-32.png', 'icons/kareero-48.png', 'icons/NOTICE.md')
$chromiumDelivery = @('listing-delivery-protocol.mjs', 'listing-delivery-background.mjs')
foreach ($leaf in ($leaves + $chromiumDelivery)) { if (-not (Test-Path -LiteralPath (Join-Path $source $leaf) -PathType Leaf)) { throw "Missing runtime file: $leaf" } }
foreach ($engine in @('chromium', 'firefox')) { if (-not (Test-Path -LiteralPath (Join-Path $source "manifest.$engine.json") -PathType Leaf)) { throw 'Missing manifest.' } }
$output = Get-PackageOutputDirectory
$packages = @(@('chromium', 'kareero-chromium.zip'), @('firefox', 'kareero-firefox.xpi'))
if ($FirefoxDelivery) {
  $packages = ,@('firefox-paired', 'kareero-firefox-paired.xpi')
  foreach ($leaf in @('manifest.firefox-paired.json', 'firefox-listing-background.mjs', 'firefox-transfer-permission.mjs')) {
    if (-not (Test-Path -LiteralPath (Join-Path $source $leaf) -PathType Leaf)) { throw "Missing runtime file: $leaf" }
  }
}
$sessionLeaves = @('browser-session.html', 'browser-session-popup.mjs', 'browser-session.mjs',
  'browser-session-page.mjs', 'browser-session-wire.mjs', 'browser-session-portal.mjs',
  'browser-configured-reader.mjs', 'browser-reader-page.mjs', 'browser-automatic-reader.mjs',
  'browser-application-form.mjs', 'browser-hosted-application.mjs', 'browser-lever-receipt.mjs', 'popup.css',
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
      if ($package[0] -eq 'browser-session') {
        $mapping += [pscustomobject]@{ Source = $null; Name = 'browser-portal-isolated.js' }
      }
      if ($package[0] -in @('chromium','firefox-paired')) {
        foreach ($leaf in $chromiumDelivery) { $mapping += [pscustomobject]@{ Source = $leaf; Name = $leaf } }
      }
      if ($package[0] -eq 'firefox-paired') {
        foreach ($leaf in @('firefox-listing-background.mjs','firefox-transfer-permission.mjs')) {
          $mapping += [pscustomobject]@{ Source = $leaf; Name = $leaf }
        }
      }
      foreach ($entry in $mapping) {
        $input = if ($null -ne $sessionManifest -and $entry.Name -eq 'manifest.json') {
          [System.IO.MemoryStream]::new($sessionManifest, $false)
        } elseif ($entry.Name -eq 'browser-portal-isolated.js') {
          [System.IO.MemoryStream]::new($portalScript, $false)
        } else {
          [System.IO.File]::OpenRead((Join-Path $source $entry.Source))
        }
        try { $zipEntry = $zip.CreateEntry($entry.Name, [System.IO.Compression.CompressionLevel]::Optimal); $zipEntry.LastWriteTime = [DateTimeOffset]::new(2000, 1, 1, 0, 0, 0, [TimeSpan]::Zero); $outputStream = $zipEntry.Open(); try { $input.CopyTo($outputStream) } finally { $outputStream.Dispose() } } finally { $input.Dispose() }
      }
    } finally { $zip.Dispose() }
  } finally { $file.Dispose() }
  Write-Output $path
}
