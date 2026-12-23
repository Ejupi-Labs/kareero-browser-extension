# Your first Firefox preview on Linux

This browser-only trial reads a fictional listing on your own computer. It needs no Kareero account, desktop, external site or paid service. Use a disposable Linux desktop user with no existing Kareero data or pairing, and a fresh Firefox profile. Firefox native-host registration is per OS user, not per browser profile; a separate profile alone does not isolate a pairing.

## Build and read

Start from a clean checkout. Record `git rev-parse HEAD`, `git status --short`, Linux distribution and architecture (`uname -m`), `node --version`, `pwsh --version`, Firefox version and start time. Install Node.js, PowerShell 7 and Firefox 153 or newer. The dependency and tool installation may need network access; the fixture and preview do not.

```sh
node --test tests/*.test.mjs
browser_trial_dir=$(mktemp -d "${TMPDIR:-/tmp}/kareero-firefox-preview.XXXXXXXX")
chmod 700 "$browser_trial_dir"
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$browser_trial_dir/packages"
sha256sum "$browser_trial_dir/packages/kareero-firefox.xpi"
mkdir -m 700 "$browser_trial_dir/firefox"
firefox --no-remote --profile "$browser_trial_dir/firefox"
```

If Firefox shows its first-use welcome screens, dismiss them to reach normal browsing; on Firefox 162.0 the sequence is **Skip this step**, **Skip this step**, then **Start browsing**. No account is needed.

Record the XPI digest and package completion time. The ordinary package has `activeTab` and `scripting` permissions and no local delivery. It is an unsigned development artifact, temporarily loaded for testing, not a supported installed release. In Firefox open `about:debugging`, choose **This Firefox**, then **Load Temporary Add-on**, and select `kareero-firefox.xpi`. The extension ID is `listing-preview@kareero.org`. A temporary add-on is removed when Firefox closes; load it again for a later session.

In another terminal in the checkout, start the local fixture:

```sh
node tools/serve-listing-preview.mjs
```

The fixture listens on loopback. If port 18669 is already in use, stop and identify its owner; do not terminate someone else's process. Open `http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1`. Open **Extensions**, select **Kareero Listing Preview**, and use **Read this listing**. On the observed Firefox 162.0 toolbar, the keyboard path from the page was Ctrl+L, Tab, Tab, Right, Enter, Enter, then Tab to **Read this listing** and Enter. Toolbar order can differ by Firefox version and configuration; follow the focused labels. The ordinary popup has one enabled control. Opening it alone does not read the page. Compare the preview:

- Title: **Research Associate, Materials**
- Employer: **Linden Field Lab**
- Source: **Odoo Recruitment · Job 1**, with the exact URL above and a read time
- Excerpt: **Study sample materials. Record observations in a shared notebook. This is a fictional local listing.**

Use the keyboard to read and traverse the popup, and record visible focus and readability. No transfer or external application is sent by reading.

The same Read action also supports a public Lever job at exactly `https://jobs.lever.co/<site>/<posting-id>`. The site is 1–80 ASCII letters, digits, hyphens or underscores, starting with a letter or digit; the posting ID is a nonzero, lowercase, hyphenated UUID. The address cannot include a query, fragment, extra slash or application path. The job header must contain one visible, plain job heading and one visible link to the same job's application form. The extension checks the link without opening it; other structures may not be verifiable. The preview captures the title, full address, source, posting ID and read time, but not the employer or description. It does not read or submit an application. Reading does not send the listing.

## Check safe failure and recovery

Stop only your fixture process with Ctrl+C. Start `node tools/serve-listing-preview.mjs --missing-title`, reload the same URL and choose **Read this listing**. The missing required title metadata should prevent a verified preview. The popup may suggest opening the Odoo jobs list, but this local fixture has no jobs list. Stop only the fixture with Ctrl+C, restart `node tools/serve-listing-preview.mjs`, reload the exact listing URL and select **Read this listing** again.

Also visit `http://127.0.0.1:18669/`, an unsupported address, and attempt Read; it returns a local 404 and must not yield a sendable listing. To recover, return to the exact supported listing URL above and select **Read this listing** again while the ordinary fixture is running. Do not grant unrelated sites access. If the fixture or expected result is unavailable, record the failure rather than substituting a live employer page.

If you are finished with the browser-only trial, close Firefox normally, stop only your fixture process with Ctrl+C and remove only the disposable browser directory after checking its identity. If you want the optional paired trial, keep that directory and the fixture until you finish it.

## Optional: send to a paired desktop

This is a separate choice. In the same disposable OS user, complete the desktop's [first local goal guide](https://github.com/Ejupi-Labs/kareero-harness/blob/6a0bb751425afa7d5db43a98cc6ac58d19f9eb3b/docs/first-local-goal.md) through the cold reopen. Once the guide lands, the [current desktop guide](https://github.com/Ejupi-Labs/kareero-harness/blob/main/docs/first-local-goal.md) is also available. Keep its saved **Materials research in Winterthur** goal, disposable directory and `XDG_DATA_HOME`, `XDG_CONFIG_HOME` and `XDG_CACHE_HOME` values until this trial is finished. Close the source-built desktop before installation. Its application identifier is the same as the installed desktop's; a separate checkout alone does not isolate data.

For this test, build the ordinary Linux distribution from the clean desktop checkout and install it for that disposable user. The desktop [Linux instructions](https://github.com/Ejupi-Labs/kareero-harness/blob/main/tools/distribution/linux-install.txt) describe the archive, installer and recovery. From the desktop checkout, in the same terminal with those XDG values:

```sh
python3 tools/distribution/package_unix.py --product . --output "$trial_dir/desktop-package"
```

Record the source revision, the archive path and SHA-256 printed by the packager, architecture and completion time. Extract that exact archive into a new directory, change into its extracted `Kareero-...` directory, and run `./linux_install.py install` as the disposable user. For an obtained archive instead, verify its published SHA-256 against a trusted copy before extracting. Run `~/.local/bin/kareero-distribution status` to check the installed revision. Start `~/.local/bin/kareero` with the same XDG values and verify the saved goal is still there. Keep those values for pairing, Firefox, the native host and desktop restart. Do not replace an existing user's registration or saved data.

In the browser checkout, build the paired package in a different new output directory. Set `browser_trial_dir` to the same absolute directory created in **Build and read** if using a different terminal; keep the desktop XDG values in this terminal too.

```sh
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$browser_trial_dir/paired" -FirefoxDelivery
sha256sum "$browser_trial_dir/paired/kareero-firefox-paired.xpi"
~/.local/bin/kareero-distribution pair --browser firefox
```

Record both repository revisions, package digests, platform and versions. Close the original Firefox session and start `firefox --no-remote --profile "$browser_trial_dir/firefox"` from this terminal, so Firefox and its native host inherit the desktop XDG values. In `about:debugging` load the paired XPI temporarily. Its ID is `listing-inbox@kareero.org`; the ordinary preview package does not provide Send. Reopen the supported fixture and Read. Choose **Allow local delivery** only if you intend to pair; Firefox requests native messaging and optional browsing activity and website content permissions. Denying permission leaves the preview usable. Do not grant unrelated origins access.

If the desktop is absent or unavailable, keep using the ordinary preview without sending. To try delivery later, install the matching desktop package as above in the disposable user, check its status and run the Firefox pair command; then reopen Firefox with the same XDG values and Read again. If registration is unavailable, inspect the pairing error and the [Linux instructions](https://github.com/Ejupi-Labs/kareero-harness/blob/main/tools/distribution/linux-install.txt); do not remove or replace an existing registration. Leave a failed or uncertain transfer attributed to its original operation.

For a Lever job, sending requires a compatible paired desktop and host. The first accepted Lever send upgrades the inbox, which older desktop versions cannot open. Update or reconnect the desktop and paired host to a compatible version to regain access.

Review the preview before choosing **Send to Kareero** once. Send shares title, employer if listed, excerpt, original URL, source, listing ID and read time with the local Browser inbox. Keep the popup open for the result. **Check review status** is passive: it checks the original operation and does not send another listing. An unconfirmed result remains tied to that operation. **Retry send** becomes available only when Kareero confirms it is safe, with the original preview still open; it requires another deliberate action. A refusal before recording calls for a fresh Read. Do not start another send merely because a result is uncertain.

Compare Firefox’s visible delivery result with the desktop’s waiting notice. In the desktop, open **Today → Saved work → Browser inbox** and check **Research Associate, Materials**, **Linden Field Lab**, **Odoo recruitment**, and the exact original listing URL against the preview. Then **Choose a goal**, select **Materials research in Winterthur** and choose **Link to selected goal**. Close and reopen both products and verify the saved goal and linked listing without sending again. Firefox removes temporary XPIs on exit; reload the paired XPI if needed for a later browser check. Record a missing confirmation, waiting notice or unavailable observation as incomplete.

Keep all test roots until the paired trial and cold readback are verified. In the same disposable user and XDG environment, first remove only the pairing you created with `~/.local/bin/kareero-distribution unpair --browser firefox`. Then close both products and stop only your fixture process. The desktop installer also creates launcher links in `~/.local/bin` in the disposable account, so deleting only the XDG directory can leave stale links. After checking its identity, retire only the isolated test environment; preserve any saved work you intend to keep. Record results, cleanup and untested environments. Prior verification of particular browser and platform combinations is described in the [main README](../README.md#local-delivery); this exercise does not establish support or authorize a release for other combinations.
