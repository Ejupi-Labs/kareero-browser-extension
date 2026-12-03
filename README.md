# Kareero Listing Preview

Kareero Listing Preview reads and displays one supported synthetic Odoo job listing. Opening the popup leaves the page unread. Select **Read this listing** to request a preview. The supported test page is the owned local fixture at `http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1`. The original tab stays available. Reading needs no desktop host or account.

| Test package | Available controls |
| --- | --- |
| Chromium ZIP | Read and Preview. A separate **Send to Kareero** action is available in a paired profile. |
| Firefox preview XPI | Read and Preview with the ordinary preview extension. |
| Firefox paired XPI | Read and Preview with opt-in local delivery through the paired extension. |
| Safari Web Extension | Read and Preview source and an unsigned Apple Silicon build check. |

## Build and load the Chromium and Firefox test packages

With Node.js and PowerShell 7, run the source and package tests and choose new absolute output directories.

```powershell
node --test tests/*.test.mjs
$output = Join-Path $env:TEMP 'kareero-preview-packages'
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory $output
$pairedOutput = Join-Path $env:TEMP 'kareero-firefox-paired'
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory $pairedOutput -FirefoxDelivery
```

The default build creates `kareero-chromium.zip` and `kareero-firefox.xpi`. The opt-in build creates only `kareero-firefox-paired.xpi`. The builder refuses to overwrite an existing package. These packages are for local testing.

In a dedicated Chrome or Edge test profile, extract the Chromium ZIP, enable developer mode on the extensions page, and select **Load unpacked**. In Firefox 153 or newer, open `about:debugging`, select **This Firefox**, and use **Load Temporary Add-on** to load the relevant XPI. The ordinary Firefox extension ID is `listing-preview@kareero.org`. The paired Firefox extension ID is `listing-inbox@kareero.org`. Remove the extension or end the temporary Firefox session to finish testing.

## Local delivery

The desktop native host `com.ejupilabs.kareero.listing` must be registered for the exact installed extension identity under the same OS user. For paired Firefox, use **Allow local delivery** to grant native messaging and Firefox's optional browsing activity and website content permissions before using the separate Send control. The ordinary Firefox preview package requires only the active-tab and scripting permissions.

In Chrome, choose **Send to Kareero** from the toolbar popup on the tab where you reviewed the listing. Keep the popup open and focused until it shows the result. If you switch tabs or windows before delivery, return to the listing and read it again. A confirmed send places the listing in the desktop inbox for review.

Native messaging supports **Send to Kareero** and **Check review status**. The popup retains the operation identity, payload digest and receipt evidence needed for recovery across popup closure. The raw preview and browser tab or document identifiers stay out of that record. Checking can confirm an earlier receipt and report whether it was waiting at the last check. Retry is a separate action using the original preview in the same popup after Kareero confirms it is safe. If Kareero confirms that it refused the first attempt before recording it, read the listing again to start a new send.

The hosted Chrome test on Ubuntu 26.04 x86-64 reached a Send authorization request after reading and reviewing the visible preview. Send authorization, the Send click and inbox delivery remain unconfirmed in that run. Firefox source and package checks cover the opt-in package. The stock Firefox inspection confirmed the ordinary temporary extension and Extensions panel. In-browser Firefox Read and paired Firefox delivery remain unqualified. [Hosted Chrome receipt](https://github.com/Ejupi-Labs/kareero-harness/actions/runs/47013914973/job/143938481682) · [Stock Firefox inspection](https://github.com/Ejupi-Labs/kareero-browser-extension/actions/runs/46928100363)

## Safari build verification

On Apple Silicon with Xcode, use a new absolute output directory to build the unsigned containing app and embedded Web Extension.

```sh
node --test tests/safari/source.test.mjs
python3 -B tests/safari/bundle_shape.py
python3 -B tools/package_safari.py build /absolute/path/to/new/safari-build
```

The workflow checks the exact staged resources and verifies the containing app and embedded extension as ARM64. The dedicated workflow records the exact source SHA for each build. Signing, installation, enablement and in-browser Read remain unqualified. [Safari build checks](https://github.com/Ejupi-Labs/kareero-browser-extension/actions/workflows/safari-preview-build.yml)
