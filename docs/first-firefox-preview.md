# Your first Firefox preview on Linux

This browser-only trial reads a fictional listing on your own computer. It needs no Kareero account, desktop, external site or paid service. Use a disposable Linux desktop user with no existing Kareero data or pairing, and a fresh Firefox profile. Firefox native-host registration is per OS user, not per browser profile; a separate profile alone does not isolate a pairing.

## Build and read

Start from a clean checkout. Record `git rev-parse HEAD`, `git status --short`, Linux distribution and architecture (`uname -m`), `node --version`, `pwsh --version`, Firefox version and start time. Install Node.js, PowerShell 7 and Firefox 153 or newer. The dependency and tool installation may need network access; the fixture and preview do not.

```sh
node --test tests/*.test.mjs
trial_dir=$(mktemp -d "${TMPDIR:-/tmp}/kareero-firefox-preview.XXXXXXXX")
chmod 700 "$trial_dir"
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$trial_dir/packages"
sha256sum "$trial_dir/packages/kareero-firefox.xpi"
mkdir -m 700 "$trial_dir/firefox"
firefox --no-remote --profile "$trial_dir/firefox"
```

Record the XPI digest and package completion time. The ordinary package has `activeTab` and `scripting` permissions and no local delivery. It is an unsigned development artifact, temporarily loaded for testing, not a supported installed release. In Firefox open `about:debugging`, choose **This Firefox**, then **Load Temporary Add-on**, and select `kareero-firefox.xpi`. The extension ID is `listing-preview@kareero.org`. A temporary add-on is removed when Firefox closes; load it again for a later session.

In another terminal in the checkout, start the local fixture:

```sh
node tools/serve-listing-preview.mjs
```

The fixture listens on loopback. If port 18669 is already in use, stop and identify its owner; do not terminate someone else's process. Open `http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1`. Open the extension toolbar popup and use **Read this listing**. Opening the popup alone does not read the page. Compare the preview:

- Title: **Research Associate, Materials**
- Employer: **Linden Field Lab**
- Source: **Odoo Recruitment · Job 1**, with the exact URL above and a read time
- Excerpt: **Study sample materials. Record observations in a shared notebook. This is a fictional local listing.**

Use the keyboard to read and traverse the popup, and record visible focus and readability. No transfer or external application is sent by reading.

## Check safe failure and recovery

Stop only your fixture process with Ctrl+C. Start `node tools/serve-listing-preview.mjs --missing-title`, reload the same URL and choose **Read this listing**. The missing required title metadata should prevent a verified preview. Also visit `http://127.0.0.1:18669/`, an unsupported address, and attempt Read; it returns a local 404 and must not yield a sendable listing. Follow the displayed guidance. Stop your fixture with Ctrl+C, restart the ordinary command, return to the exact listing URL and Read again. Do not grant unrelated sites access. If the fixture or expected result is unavailable, record the failure rather than substituting a live employer page.

## Optional: send to a paired desktop

This is a separate choice. Follow the desktop's [first local goal guide](https://github.com/Ejupi-Labs/kareero-harness/blob/main/docs/first-local-goal.md) and [Linux installation and pairing instructions](https://github.com/Ejupi-Labs/kareero-harness/blob/main/tools/distribution/linux-install.txt) in the same disposable OS user. Use the same isolated application data environment for the desktop and browser/native host, and a matching installed desktop and receiver. Record both source revisions, desktop package and browser XPI identities, platform and versions. Do not replace an existing user's registration or saved data. The source-built desktop and an installed distribution share the application identifier; a clean checkout alone is not isolation.

Build the paired package in a different new output directory:

```sh
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$trial_dir/paired" -FirefoxDelivery
sha256sum "$trial_dir/paired/kareero-firefox-paired.xpi"
```

Load that XPI temporarily in the disposable Firefox profile. Its ID is `listing-inbox@kareero.org`; the ordinary preview package does not provide Send. Register the installed desktop host for Firefox as described in the desktop instructions, then read the fixture. Choose **Allow local delivery** only if you intend to pair; Firefox requests native messaging and optional browsing activity and website content permissions. Denying permission or an unavailable desktop leaves the preview usable. Resolve the missing registration using the matching desktop instructions; do not grant other origins access.

Review the preview before choosing **Send to Kareero** once. Send shares title, employer if listed, excerpt, original URL, source, listing ID and read time with the local Browser inbox. Keep the popup open for the result. **Check review status** is passive: it checks the original operation and does not send another listing. An unconfirmed result remains tied to that operation. **Retry send** becomes available only when Kareero confirms it is safe, with the original preview still open; it requires another deliberate action. A refusal before recording calls for a fresh Read. Do not start another send merely because a result is uncertain.

In the desktop, open **Today → Saved work → Browser inbox**, compare the listing and receipt, then **Choose a goal** and **Link to selected goal**. Close and reopen both products and verify the saved goal and linked listing without sending again. Firefox removes temporary XPIs on exit; reload the paired XPI if needed for a later browser check. Record a missing receipt or unavailable observation as incomplete.

When finished, close both products and stop only your fixture process. Use the desktop's matching unpair command only for the pairing created in this disposable user. Remove only your disposable profile and fixture data after checking their identity; preserve any saved work you intend to keep. Record results, cleanup and untested environments. Prior verification of particular browser and platform combinations is described in the [main README](../README.md#local-delivery); this exercise does not establish support or authorize a release for other combinations.
