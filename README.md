# Kareero Listing Preview

This test companion lets you read and review one supported synthetic Odoo job listing. Opening the popup does not read the page. Select **Read this listing** to request a preview. In a paired Chromium test profile, **Send to Kareero** is a separate action that hands that exact preview to the local desktop inbox. It does not place information in a form or submit an application.

The supported test page is the owned local Odoo fixture at `http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1`. Other pages and URLs with credentials, a query or a fragment are not supported. The original browser tab stays available.

The Chromium package uses native messaging only after Send or **Check review status** is selected. Its local storage keeps the current operation identity, payload digest and receipt evidence needed for recovery when the popup closes. It also retains one earlier confirmed receipt to distinguish it from a newer uncertain send. The raw preview and browser tab or document identifiers stay out of that record. Checking can confirm an earlier receipt and separately report whether the item was waiting at the last check. Retry uses the original preview in the same popup and requires a separate action after Kareero confirms it is safe. If Kareero confirms that it refused the first attempt before recording it, read the listing again to start a new send.

## Build test packages

With PowerShell 7 and Node.js installed, run the source checks and package into a new absolute output directory:

```powershell
node --test tests/*.test.mjs
$output = Join-Path $env:TEMP 'kareero-preview-packages'
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory $output
```

The builder creates `kareero-chromium.zip` and `kareero-firefox.xpi` and will not overwrite either file. These are test packages, not signed store releases.

## Install for testing

In a dedicated test profile for Chrome or Edge, extract the Chromium ZIP, open the browser's extensions page, enable its developer mode, and choose **Load unpacked** for the extracted directory. In Firefox 153 or newer, open `about:debugging`, choose **This Firefox**, and use **Load Temporary Add-on** to select the XPI. Use each browser's installed action to open the popup.

Reading does not require a separate host or account. The paired delivery target is desktop Chrome and the Kareero native host under the same Ubuntu 26.04 x86-64 login. The host must be registered for the exact installed extension identity. The Firefox package provides Read and Preview. Installation, the paired host and the browser-to-desktop journey require their own verification.

To remove the test extension, remove it from the extensions page or end the Firefox temporary session.
