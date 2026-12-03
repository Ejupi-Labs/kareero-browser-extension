# Kareero Listing Preview

This test companion lets you read and review one supported synthetic Odoo job listing in the browser. Opening the popup does not read the page. Select **Read this listing** to request a preview. This version does not send a listing to Kareero, store a preview, place information in a form, or submit an application.

The supported test page is the owned local Odoo fixture at `http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1`. Other pages and URLs with credentials, a query or a fragment are not supported. The original browser tab stays available. A closed popup discards its preview; reopen and read again when needed.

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

To remove the test extension, remove it from the extensions page or end the Firefox temporary session. No separate host, account or registration is required. Browser and installation support must be verified for each actual browser and environment.
