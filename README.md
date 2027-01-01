# Kareero browser extensions

## Kareero Companion for Chrome

The Companion connects a paired Windows installation of Kareero to the exact Chrome tab for an approved listing or application. In Kareero, open **Settings**, choose **Kareero Companion**, and pair the installed native host. In Chrome, use the Companion toolbar control to open an approved page or attach the reviewed application tab. Site access is requested for the chosen origin when necessary.

From a saved packet, Kareero can inspect an official application form, review the data to place and request separately approved submission. The initial hosted adapter handles supported Lever forms. If a submission has no confirmed receipt, check the attempt in Kareero before taking another action.

To connect the current tab without asking for receipt access, choose **Attach this tab**. To verify a receipt on a supported Lever application, choose **Attach and verify a Lever receipt**, check the site, employer and full posting code against the application you chose, then select **Allow receipt verification**. If the details differ, choose **Cancel attachment**. The popup uses the public employer segment and posting code from the chosen address. It omits the page title, query and fragment. Chrome grants the permission to the extension. Kareero uses it for the separately reviewed submission in that session. Attaching a tab cannot submit an application.

If you cancel or decline, the tab stays unattached. You can still choose **Attach this tab**. Keep the chosen page open through the decision. Switching tabs, replacing the page or reloading it ends the attempt. Return to the intended page and start again.

If you reopen Companion while a browser session is in use, you can close the popup and let the session continue or choose **End session**. Wait for confirmation before starting another session. If the session finished elsewhere, reopen Companion to check again.

Build the development-identity Companion ZIP with PowerShell 7 from a new output directory. The package uses the stable extension ID specified by the packager and is separate from the listing preview packages below.

```powershell
node --test tests/*.test.mjs
$output = Join-Path $env:TEMP 'kareero-browser-companion'
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory $output -BrowserSession
```

The local package includes Chrome permissions for scripting, Native Messaging and temporary tab access. The optional receipt observation permission is requested by an explicit toolbar action. Use Chrome's normal extension installation controls for the selected test profile. Remove the pairing in Kareero when it is no longer needed.

## Read-only Companion for Chrome

For a profile dedicated to reading approved listings and inspecting official application forms, build the read-only package with `tools/package.ps1 -OutputDirectory <absolute-directory> -Companion`. It shares the development extension ID with the reviewed application Companion, so install one variant per Chrome profile. [Read-only Companion setup](companion/README.md)

## Kareero Listing Preview

Kareero Listing Preview reads and displays a supported public Lever job or one synthetic Odoo job listing. Opening the popup leaves the page unread. Select **Read this listing** to request a preview. The original tab stays available. Reading needs no desktop host or account and does not send an application or listing.

Use the public posting address `https://jobs.lever.co/<site>/<posting-id>` without query parameters, fragments, extra slashes or an application path. The site name starts with a letter or digit and contains 1–80 ASCII letters, digits, hyphens or underscores. The posting ID is a nonzero, lowercase, hyphenated UUID. The job header must contain one visible, plain job heading and one visible link to that same job's application form. The extension checks the link without opening it. Other page structures may not be verifiable.

The Lever preview captures the title, full original address, source, posting ID and read time. It does not capture the employer or description, or read the application form. For a local example, use the owned Odoo fixture at `http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1`.

| Test package | Scope |
| --- | --- |
| Chromium ZIP | Read and Preview. A separate **Send to Kareero** action is available in a paired profile. |
| Firefox preview XPI | Read and Preview with the ordinary preview extension. |
| Firefox paired XPI | Read and Preview with opt-in local delivery through the paired extension. |
| Safari Web Extension | Unsigned Apple Silicon build of the containing app and embedded Web Extension. |

For a self-contained Linux and Firefox walkthrough, including an offline synthetic fixture and a separate opt-in delivery trial, see [Your first Firefox preview](docs/first-firefox-preview.md). [Contributing and reporting](CONTRIBUTING.md)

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

A compatible paired desktop and host are required to send a Lever job. The first accepted Lever send upgrades the inbox. Older versions of Kareero cannot open the upgraded inbox. Update or reconnect the desktop and paired host to a compatible version to regain access. Existing Odoo delivery remains available with a compatible receiver.

Native messaging supports **Send to Kareero** and **Check review status**. The popup retains the operation identity, payload digest and receipt evidence needed for recovery across popup closure. The raw preview and browser tab or document identifiers stay out of that record. If the confirmation goes missing, select **Check review status** to look up the original send. This action can confirm receipt and tell you whether the job is still waiting. It never sends another copy. In Kareero, open **Browser inbox** and link the job to the saved goal you want. Return to that goal to reopen it. Retry is a separate action using the original preview in the same popup after Kareero confirms it is safe. If Kareero confirms that it refused the first attempt before recording it, read the listing again to start a new send. If a Check confirms that the send was not recorded and no listing is waiting, read a listing and send it, even days later. If a Check cannot settle the send and this stays, update Kareero and pair the browser again.

Delivery was verified with the Chromium package in Chrome 158 and the paired XPI in Firefox 161 on Linux ARM64. In each browser, **Read this listing** displayed the six preview fields for the supported synthetic Odoo listing. Selecting **Send to Kareero** once produced one listing. In the Windows ARM64 desktop app, **Browser inbox** showed one card for that delivery, and the same single card was visible after quitting and reopening Kareero. [Kareero desktop inbox](https://github.com/Ejupi-Labs/kareero-harness#what-you-can-do)

## Safari build verification

[Using the Safari preview and saving a listing manually](safari/README.md)

On Apple Silicon with Xcode, use a new absolute output directory to build the unsigned containing app and embedded Web Extension.

```sh
node --test tests/safari/source.test.mjs
python3 -B tests/safari/bundle_shape.py
python3 -B tools/package_safari.py build /absolute/path/to/new/safari-build
```

Safari verification covers only the unsigned build. The workflow checks the staged resources and verifies that the containing app and embedded extension are ARM64. [Safari build checks](https://github.com/Ejupi-Labs/kareero-browser-extension/actions/workflows/safari-preview-build.yml)

## License

Kareero Browser Extension first-party code, including preview, delivery and Companion source, is licensed under the [GNU Affero General Public License, version 3 only](LICENSE) (`AGPL-3.0-only`).

Artwork is separate from the code license. The [extension artwork notice](src/icons/NOTICE.md) and [Companion artwork notice](companion/src/icons/NOTICE.md) describe their runtime artwork. Third-party components retain their own terms and notices. Review the exact source, copied assets, bundled components, attribution and distribution rights for each artifact before distribution.
