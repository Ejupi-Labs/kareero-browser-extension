# Kareero Listing Preview

Kareero Listing Preview reads and displays one supported synthetic Odoo job listing. Opening the popup leaves the page unread. Select **Read this listing** to request a preview. The supported test page is the owned local fixture at `http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1`. The original tab stays available. Reading needs no desktop host or account.

| Test package | Scope |
| --- | --- |
| Chromium ZIP | Read and Preview. A separate **Send to Kareero** action is available in a paired profile. |
| Firefox preview XPI | Read and Preview with the ordinary preview extension. |
| Firefox paired XPI | Read and Preview with opt-in local delivery through the paired extension. |
| Safari Web Extension | Unsigned Apple Silicon build of the containing app and embedded Web Extension. |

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

Delivery was verified with the Chromium package in Chrome 158 and the paired XPI in Firefox 161 on Linux ARM64. In each browser, **Read this listing** displayed the six preview fields for the supported synthetic Odoo listing. Selecting **Send to Kareero** once produced one listing. In the Windows ARM64 desktop app, **Browser inbox** showed one card for that delivery, and the same single card was visible after quitting and reopening Kareero. [Kareero desktop inbox](https://github.com/Ejupi-Labs/kareero-harness#what-you-can-do)

## Safari build verification

On Apple Silicon with Xcode, use a new absolute output directory to build the unsigned containing app and embedded Web Extension.

```sh
node --test tests/safari/source.test.mjs
python3 -B tests/safari/bundle_shape.py
python3 -B tools/package_safari.py build /absolute/path/to/new/safari-build
```

Safari verification covers only the unsigned build. The workflow checks the staged resources and verifies that the containing app and embedded extension are ARM64. [Safari build checks](https://github.com/Ejupi-Labs/kareero-browser-extension/actions/workflows/safari-preview-build.yml)

## Browser session test package for Windows

The separate Chromium package adds a Harness-directed browser session. Build it with `pwsh -NoProfile -File tools/package.ps1 -OutputDirectory <absolute-directory> -BrowserSession`. Load the resulting ZIP's contents as an unpacked extension in a dedicated Chrome test profile. Keep the existing listing preview packages for the separate local inbox flow.

Use the installed Harness CLI to pair the displayed Chrome extension ID and review one saved goal and HTTPS origin. Copy the session code from the reviewed local CLI operation to **Attach this tab** in the Companion action popup on the intended page. A connected tab can supply bounded visible JobPosting summaries and follow one reviewed visible same-origin link. The CLI reports a local observation receipt. **End session** closes access to that tab. Keep the CLI and the selected browser window available while the operation settles.

The first package handles one website origin, a top-level document and a uniquely identified visible link. It has no application, upload, signup or credential capability. Test the actual extension and Windows host together in a fresh profile before qualifying that platform. [Session specification](specs/browser-agent-session/spec.md)
