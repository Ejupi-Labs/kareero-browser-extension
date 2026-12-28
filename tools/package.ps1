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
function Get-Sha256([byte[]]$Bytes) {
  return [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($Bytes)).ToLowerInvariant()
}

function ConvertTo-LfBytes([byte[]]$Bytes) {
  $encoding = [System.Text.Encoding]::Latin1
  return ,($encoding.GetBytes($encoding.GetString($Bytes).Replace("`r`n", "`n")))
}

function Read-PackageText([byte[]]$Bytes) {
  $stream = [System.IO.MemoryStream]::new($Bytes, $false)
  $reader = [System.IO.StreamReader]::new($stream)
  try { return $reader.ReadToEnd() } finally { $reader.Dispose() }
}

function New-SourceInput([string]$Path, [string]$Type, [byte[]]$Bytes) {
  return [ordered]@{ path = $Path; type = $Type; sha256 = Get-Sha256 $Bytes }
}

$root = Split-Path -Parent $PSScriptRoot
$licensePath = Join-Path $root 'LICENSE'
if (-not [System.IO.File]::Exists($licensePath)) { throw 'The root LICENSE is required.' }
$license = ConvertTo-LfBytes ([System.IO.File]::ReadAllBytes($licensePath))
$licenseInput = New-SourceInput 'LICENSE' 'lf' $license
if ($licenseInput.sha256 -cne '0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0') {
  throw 'The root LICENSE does not match the pinned AGPL-3.0 text.'
}
$builderInput = New-SourceInput 'tools/package.ps1' 'lf' (ConvertTo-LfBytes ([System.IO.File]::ReadAllBytes($PSCommandPath)))
$source = Join-Path $root 'src'
$sessionManifest = $null
$portalScript = $null
$keySource = 'browser-session-public-key'
if ($PSBoundParameters.ContainsKey('BrowserSessionPublicKeyFile') -or $PSBoundParameters.ContainsKey('ExpectedBrowserSessionId')) {
  if (-not $BrowserSession -or -not $BrowserSessionPublicKeyFile -or -not $ExpectedBrowserSessionId) {
    throw 'A stable identity requires the browser session package, public key and expected extension ID.'
  }
} elseif ($BrowserSession) {
  $keySource = 'tools/companion-development-public-key.txt'
  $BrowserSessionPublicKeyFile = Join-Path $root $keySource
  $ExpectedBrowserSessionId = 'ecmebohahpppjkdmbelpjhgjajogncjk'
}
if ($BrowserSession) {
  $key = Read-BrowserSessionPublicKey $BrowserSessionPublicKeyFile $ExpectedBrowserSessionId
  $manifestSource = [System.IO.File]::ReadAllBytes((Join-Path $source 'manifest.browser-session.json'))
  $manifestInputs = @(
    (New-SourceInput 'src/manifest.browser-session.json' 'lf' (ConvertTo-LfBytes $manifestSource)),
    (New-SourceInput $keySource 'public-key' ([Convert]::FromBase64String($key)))
  )
  $manifest = Read-PackageText $manifestSource | ConvertFrom-Json -AsHashtable
  if ($manifest.Contains('key')) { throw 'Browser session manifest already declares an identity.' }
  $manifest['key'] = $key
  $sessionManifest = [System.Text.Encoding]::UTF8.GetBytes((ConvertTo-Json -InputObject $manifest -Depth 10 -Compress))
  $modules = @(
    @('browser-hosted-application.mjs', 'hostedApplicationRoute'),
    @('browser-portal-page.mjs', 'createPortalFormEvaluator')
  )
  $portalInputs = [System.Collections.Generic.List[object]]::new()
  $portalParts = foreach ($module in $modules) {
    $moduleBytes = [System.IO.File]::ReadAllBytes((Join-Path $source $module[0]))
    $portalInputs.Add((New-SourceInput "src/$($module[0])" 'lf' (ConvertTo-LfBytes $moduleBytes)))
    $moduleSource = Read-PackageText $moduleBytes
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
  $isolatedSource = [System.IO.File]::ReadAllBytes((Join-Path $source 'browser-portal-isolated.js'))
  $portalInputs.Add((New-SourceInput 'src/browser-portal-isolated.js' 'lf' (ConvertTo-LfBytes $isolatedSource)))
  $portalParts += (Read-PackageText $isolatedSource).Replace("`r`n", "`n")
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
$sessionLeaves = @('browser-session.html', 'browser-session-popup.mjs', 'browser-session.mjs', 'browser-session-attachment.mjs',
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
  $target, $fileName = $package
  $mapping = [ordered]@{ 'manifest.json' = "manifest.$target.json" }
  $baseLeaves = if ($target -eq 'browser-session') { $sessionLeaves } else { $leaves }
  foreach ($leaf in $baseLeaves) { $mapping[$leaf] = $leaf }
  if ($target -eq 'browser-session') {
    $mapping['browser-portal-isolated.js'] = $null
  }
  if ($target -in @('chromium', 'firefox-paired')) {
    foreach ($leaf in $chromiumDelivery) { $mapping[$leaf] = $leaf }
  }
  if ($target -eq 'firefox-paired') {
    foreach ($leaf in @('firefox-listing-background.mjs', 'firefox-transfer-permission.mjs')) {
      $mapping[$leaf] = $leaf
    }
  }

  $members = [ordered]@{}
  $evidence = [ordered]@{}
  foreach ($name in $mapping.Keys) {
    if ($target -eq 'browser-session' -and $name -eq 'manifest.json') {
      $members[$name] = $sessionManifest
      $evidence[$name] = [ordered]@{
        sha256 = Get-Sha256 $sessionManifest
        transform = 'browser-session-manifest'
        inputs = $manifestInputs
        identity = $ExpectedBrowserSessionId
      }
    } elseif ($name -eq 'browser-portal-isolated.js') {
      $members[$name] = $portalScript
      $evidence[$name] = [ordered]@{
        sha256 = Get-Sha256 $portalScript
        transform = 'assemble-portal'
        inputs = @($portalInputs.ToArray())
      }
    } else {
      $leaf = $mapping[$name]
      $members[$name] = [System.IO.File]::ReadAllBytes((Join-Path $source $leaf))
      $entrySource = New-SourceInput "src/$leaf" 'raw' $members[$name]
      $evidence[$name] = [ordered]@{
        sha256 = $entrySource.sha256
        transform = 'copy'
        inputs = @($entrySource)
      }
    }
  }
  $members['LICENSE'] = $license
  $evidence['LICENSE'] = [ordered]@{
    sha256 = $licenseInput.sha256
    transform = 'normalize-lf'
    inputs = @($licenseInput)
  }
  $record = [ordered]@{
    formatVersion = 1
    repository = 'https://github.com/Ejupi-Labs/kareero-browser-extension'
    target = $target
    license = [ordered]@{ spdx = 'AGPL-3.0-only'; scope = 'Kareero project code'; path = 'LICENSE' }
    artworkNotice = 'icons/NOTICE.md'
    builders = @($builderInput)
    members = $evidence
  }
  $json = (ConvertTo-Json -InputObject $record -Depth 10).Replace("`r`n", "`n")
  $members['SOURCE.json'] = [System.Text.Encoding]::UTF8.GetBytes($json + "`n")

  $path = Join-Path $output $fileName
  $file = [System.IO.File]::Open($path, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::Write, [System.IO.FileShare]::None)
  try {
    $zip = [System.IO.Compression.ZipArchive]::new($file, [System.IO.Compression.ZipArchiveMode]::Create, $true)
    try {
      foreach ($name in $members.Keys) {
        $entry = $zip.CreateEntry($name, [System.IO.Compression.CompressionLevel]::Optimal)
        $entry.LastWriteTime = [DateTimeOffset]::new(2000, 1, 1, 0, 0, 0, [TimeSpan]::Zero)
        $stream = $entry.Open()
        try {
          $bytes = $members[$name]
          $stream.Write($bytes, 0, $bytes.Length)
        } finally { $stream.Dispose() }
      }
    } finally { $zip.Dispose() }
  } finally { $file.Dispose() }
  Write-Output $path
}
