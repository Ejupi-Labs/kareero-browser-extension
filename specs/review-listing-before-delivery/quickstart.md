# Verification guide · Review a listing before local delivery

Use an isolated ordinary browser profile, an owned synthetic listing and the exact reviewed build. Keep the installed UI, permissions and transport intact. Use fresh independent cases for consent, receipt, lost reply and Retry. Pin both the Extension and Harness sources, package hashes, add-on identity, browser build, OS, registered receiver and disposable app data. Compare baseline and candidate using the same content and display settings.

## Source and packaging

From the repository root with the [check workflow’s tools](../../.github/workflows/checks.yml), run the focused and complete suites.

```sh
node --test tests/listing.test.mjs tests/popup.test.mjs tests/firefox-transfer-permission.test.mjs tests/listing-delivery.test.mjs tests/package.test.mjs
node --test tests/*.test.mjs
node --test companion/tests/*.test.mjs
python3 -B -m unittest discover -s companion/tests -p 'test_*.py'
node --test tests/safari/source.test.mjs
python3 -B tests/safari/bundle_shape.py
```

Build all [preview packages](../../README.md#build-and-load-the-chromium-and-firefox-test-packages) in new output locations. For example, in PowerShell 7 run the following.

```powershell
$output = Join-Path ([System.IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString())
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory (Join-Path $output 'preview')
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory (Join-Path $output 'paired') -FirefoxDelivery
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory (Join-Path $output 'session') -BrowserSession
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory (Join-Path $output 'companion') -Companion
python3 -B tools/package_safari.py archive (Join-Path $output 'safari-resources.zip')
```

Compare archive members, source bytes, identifiers, permissions, notices and SHA-256 values. Check the Safari resource digest against the workflow and perform [Apple Silicon build verification](../../README.md#safari-build-verification) on the matching platform. Run applicable repository CI and security checks. Check each [package variant](plan.md#package-impact) on its intended surface. Record missing platform evidence separately.

## Controlled reference

Serve only the [supported local Odoo listing](../../README.md#kareero-listing-preview) on loopback. Use a static synthetic document matching the [reader](../../src/listing.mjs). Include one Odoo generator, one canonical Open Graph URL, one JobPosting under the recruitment wrapper and one visible heading matching its title metadata. Use **Research Associate, Materials** at **Linden Field Lab**, a description with three paragraphs in the following block and the expected trailing structure. Include a distinctive final sentence. Compare the normalized excerpt with the captured text, accounting for the reader’s bound.

Vary one condition at a time. Remove employer metadata, remove the excerpt, use a 200-character role and employer, include inert markup-like text and a long unbroken word in an over-limit excerpt, then read a new observation with the same title but different employer, read time or text. Use the exact supported address throughout successful cases. Use an unsupported address, a changed document at the same URL and missing evidence as separate negative controls.

## Visual and interaction checks

Record the actual popup content viewport, text scale, theme, scroll position, focus owner, computed names, roles, descriptions and state. Capture settled frames before any corrective key or scroll. Compare the original and candidate opening, read, consent, delivery and recovery states. In one coordinate system record the document viewport, actual painted extension section and any clipping by the browser or display. Use their intersection as the visible area. A reported 600 px document with only 389 px painted is the constrained case. Compare every edge of the current identity cue, focused target, offset indicator and actionable outcome with that area for the applicable checks. Inspect the rendered result for clipping and overlap. Record the first visible role position relative to the popup top.

In paired Firefox use actual 352 × 600 and 352 × 389 content viewports in light and dark themes. A naturally shorter initial popup can size to its contents. Measure the capped long listing at both heights. Exercise keyboard and pointer separately. Repeat with larger text, targeting 200% through supported controls, recording actual scale and any resulting viewport change. Compare text and focus contrast with the [design thresholds](spec.md#interaction-and-visual-design), check action heights and test forced colors where supported. Separate controlled timing cases from installed results, including when a native permission change closes the popup. A mounted layout test can isolate a size or timing condition. It cannot establish an installed result.

| Case | Expected observation |
| --- | --- |
| **SC-001 · First read** | Verify no page content read on open. Read by keyboard. Before scrolling, the reference role starts above the midpoint and the role, employer, source, read time and applicable Allow or Send fit together. Before Read verify field names only. Afterward compare the exact values available before transfer. Tab to that action and verify its complete ring without losing that cue. Inspect all six values, then test the variants. Recognize missing information, wrap long text and reach the final available excerpt character. On failure show a useful next action and no stale Send. |
| **SC-002 · Consent** | Enter **Allow local delivery** by keyboard before and after a valid Read. Observe grant, denial and dismissal separately. Record actual native input, popup survival, effective permissions and browser or popup focus. If Allow disappears while it owns focus, reach enabled Send or Read. Otherwise return through ordinary browser navigation. Confirm off-state guidance on the first usable return after denial or dismissal. In controlled cases remove permission after an eligible Retry grant. Restore permission separately and confirm zero automatic submissions and no revived Retry. Repeat with a delayed pre-removal Check replying after regrant. Only a fresh explicit eligible Check may enable Retry again. Exercise pending readback, rejection and unavailable permission separately. |
| **SC-003 · Reading and focus** | Tab and Shift+Tab through the controls, open pairing help and inspect details with Page Down and normal scrolling. Check wrapped outcomes, focused Retry, named fallback and its next Tab target, viewport shrink, already visible targets and already scrolled views. Use a known speaking control first. Record actual spoken updates and attribution through each change, including late replies. Verify no duplicate live reading of the identity or unchanged result. |
| **SC-003 · Later input** | Delay a result. Move focus only, then in separate cases select surviving text, scroll while the original control retains focus, open pairing help, blur, replace the document and close with Escape. Compare selection endpoints and text, focus and on-screen reading position after settlement. Check the same cases with permission refresh and late previous-attempt results. |
| **SC-004 · Delivery** | Use Return on Send once. Before Space on Check verify receipt, visible local destination and the independent first checkpoint below. After Check compare occupancy separately. Open the desktop normally and verify the single unassigned listing after restart. |
| **SC-005 · Attribution** | Use [three observations](plan.md#three-simultaneous-observations). Test A represented only by an earlier receipt flag, B uncertain and C newly read with the same title. Verify the visible C role, source and read time while only B owns Check. Resolve B, respecting replacement eligibility for C. Distinguish a refused first Send, local withholding and a refused Retry. Exercise late correlated Send, bound predecessor refusal and superseded or timed-out Check independently. No old result can replace the newer preview, confer Retry or take its focus. Include already waiting, different waiting, unavailable and stale-tab cases. |
| **SC-006 · Other surfaces** | Use paired Chromium for actual Send, Check, Retry and focus. Confirm ordinary Firefox and Safari can Read without any delivery or Firefox pairing UI. Verify Safari manual copying guidance and both Chrome Companion variants against their baseline. |

### Read help with the keyboard

1. Reproduce the overlap in the [earlier paired popup](https://github.com/Ejupi-Labs/kareero-browser-extension/tree/f115a1c28d88634b40e637a881d373bb5947115f). Use the same reference listing and the same painted size on each build. In Firefox, Tab and Shift+Tab to **Pair with the desktop** before and after consent. Check the first line beginning “Send shares” when closed. Open with Enter and close with Space, then reverse the keys. Check the setup paragraph when open. Repeat for **What goes to Kareero** in paired Chromium.
2. Compare focused and unfocused frames in the same position at both heights. Measure the painted outline separately from the control box. Require an unbroken offset outline with at least two clear CSS pixels before the closest text ink. Compare the characters present in the resting frame. A stroke painted over letters fails even if the whole control fits. Verify the minimum target and the ordinary reading position after deliberate scrolling or selection. At enlarged sizes scroll normally to reach long help.
3. Include light and dark presentations at ordinary and measured doubled text, backward travel and wrapped labels. Check the default first view under SC-001, the actual permission state under SC-002 and the full indicator, ordinary keyboard behavior and single document scroller under SC-003. Help alone requests no permission and initiates no delivery. Compare preview-only and Companion variants after repackaging. Record actual browser coverage separately from controlled stylesheet checks.

## Independent delivery evidence

Use the [installed admission procedure](../keep-focused-listing-action-visible/quickstart.md#independent-installed-admission-readback). Observe actual gestures, permission requests, receiver launch, attempted messages, admitted exchanges, operation and receipt separately. A matching stored row cannot establish the number of attempted messages. Preserve all [installed focus cases](../keep-focused-listing-action-visible/quickstart.md#installed-scenario-matrix) including Retry and fallback at both heights.

1. **Confirmed.** Start empty. After Send the complete admitted set contains exactly one Firefox SUBMIT. Verify origin, committed exchange, operation, payload digest, receipt and one unassigned item. After Check add only one STATUS for the same operation and origin, with no new SUBMIT or GRANT. Confirm unchanged receipt and item after desktop restart.
2. **Lost reply.** In a separate paired case independently confirm a commit before loss of the original reply. Observe the visible unconfirmed state. Close and reopen normally. Verify no restored preview, occupancy or Retry. Check the same operation, recover the original receipt and verify one item, zero additional submissions. A Check after visible confirmation covers only the confirmed case.
3. **Eligible original Retry.** Use the independent case below at both painted heights. Never repeat Send to establish a count.
4. **No unintended effects.** Opening, Read, pairing guidance, permission changes, focus, layout, selection, scroll and re-entry cause zero submissions. Check submits nothing. Only trusted Allow requests Firefox permission. Verify counts at the controller and broker boundaries as well as in the installed observations.

### Eligible original Retry

1. In a separate disposable pair, prepare a saved goal and one owned waiting listing through a separate supported sender. Retain that baseline’s operation, exchange and receipt. Use a fresh paired browser profile against the same disposable inbox and another reviewed observation for the original Send. Keep its popup active throughout. Verify the receiver admitted the original SUBMIT with its operation and digest, the incumbent stayed waiting and the new operation has neither commit nor receipt. A never-seen operation and a local refusal are ineligible controls.
2. Through ordinary desktop Link, have the authorized operator assign only that incumbent to the intended goal without disturbing the original popup or capture. Verify the incumbent receipt survives, its assignment is exact and the waiting slot is empty. Preserve the native records. If the setup cannot preserve the active capture, leave this installed case incomplete.
3. Activate Check on the still-open original attempt. Verify the same origin, operation and digest, a new STATUS, an empty slot, no commit and a fresh GRANT bound to the operation. Record the full focused Retry and wrapped result inside the visible area. A new Check supersedes that grant.
4. Activate Retry once. Observe the attempted message separately. Compare the complete exchange set before and after, including the incumbent. Require all four results below for installed success.

| Dimension | Positive evidence |
| --- | --- |
| Admission and grant use | The exact GRANT exchange becomes SUBMIT once under the original origin and operation. The operation’s current grant clears. No new operation or unrelated submission occurs. |
| Commit | That operation and digest now name the converted exchange as the committed exchange. |
| Receipt and item | The operation’s own receipt joins to exactly one new unassigned listing with the reviewed payload. The incumbent keeps its distinct receipt and assignment. |
| Toolbar | The person sees confirmation for this attempt, the local destination and the complete next focus and outcome before further input. |

Extend the existing read-only comparison to the operation’s `retry_exchange` field and the two distinct listing identities. In separate negative cases, let another item occupy the slot after grant, lose the reply after a commit, expire the grant, supersede Check or close the popup. Record dimensions independently even when the grant was consumed without a commit or a commit has no visible confirmation. Use passive Check on uncertainty. Never treat a missing receipt as proof of no admitted exchange.

## Reporting

Report each criterion as passed, failed or incomplete with the exact tested revision, packages, CI, sanitized comparisons and limitations. A visible clip fails the observation. Missing installed evidence, speech or exact attribution stays incomplete. Distinguish controlled replies from real transport. Close normally and remove only owned test registrations, profiles and fixtures. Record cleanup and keep raw diagnostics and private identifiers out of contributions.

[Specification](spec.md) · [Plan](plan.md) · [Tasks](tasks.md) · [Review checklist](checklists/requirements.md)

## Spoken receipt comparison

Start with a confirmed local receipt and keyboard focus on **Check review status**. Use one activation, allow progress and settlement to finish and record uninterrupted audio as well as accessible names, descriptions, visible focus and the desktop receipt. Verify one status query on the same operation, one meaningful progress announcement when the wait is audible, one complete outcome and no second reading when the visible desktop instruction returns. The instruction must stay discoverable. Keep the receipt distinct from current occupancy.

Compare the named fallback and next Tab, moving focus while waiting, leaving and returning to Check, an earlier same-title send and reading a newer listing. Exercise an occupied, empty and unknown inbox. Confirm no change to dispatch, Retry eligibility, permission or earlier attribution. Repeat on the ordinary installed paired popup. A simulated delay can separate causes. Only the installed recording demonstrates actual product speech.

## Installed announcement comparison

Record ordinary Firefox Read and paired Firefox and Chromium Read, Send and Check with a working speech control in the same profile. Listen from before each trusted key through quiet settlement. Compare one activation, spoken progress during a perceptible wait, the complete outcome, subsequent silence, focus and the keyboard description on return. In Firefox distinguish key echo from the result. In Chromium count the incoming action’s description and any live events together. Keep the visible result and desktop destination. The popup may close and leave a recoverable operation. Do not send again to refresh a recording.

Compare ordinary and enlarged text, constrained and taller popups, both themes, delayed failure, stale context, a previous send with a new preview, Retry and the named fallback. Include leaving the action and selecting text before the reply. Require unchanged authority, operation, status count, archive capabilities and focus rules. Keep mounted and controlled comparisons separate from evidence of actual installed speech.

## Fast delivery and keyboard handoff

Compare a response immediately after progress and one after a perceptible wait. Cover Send to Check and every eligible Retry or Check replacement. At the instant focus moves, the incoming action must have the complete result and its applicable direction. Verify one spoken outcome even if nearby live updates are combined or interrupted. Listen through settlement and Tab away and back. Verify the complete description once on that deliberate return.

Separately exercise stationary Check, a hidden old action, deliberate scrolling or focus change, and the named fallback. Require exactly one presentation route for a changed result. Preserve earlier-attempt attribution, the newer preview, permission state and one intended operation. Do not introduce a timeout, extra request or synthetic refocus to force an announcement.

## Return to an already visible Check

Compare a waiting popup with one where the reader has returned by Shift+Tab then Tab after desktop use. Record the reader’s actual target before the first Check. Require the current result. Any audible progress must describe the pending action without an obsolete warning. Do not press Check twice to obtain a better recording.

In a toolbar comparison with no delivery, show Check and Retry together after a verified empty response. Focus Retry. Give it a quick or delayed unconfirmed response. Also cover success and a late valid correction. Capture the visible result, focus order, computed descriptions and actual audio through the quiet interval before further input. Require one complete outcome and the correct desktop direction only when applicable. Count any later description event separately. Confirm one current Check on keyboard return and the expected next Tab. A retired reference cannot dispatch. Test an earlier receipt, a newer preview, permission loss, deliberate movement or selection, blur and teardown. Keep the stationary Check, incoming Send result, named fallback and Chromium as controls.

Repeat on fresh installed pairs with the [existing evidence rules](#independent-delivery-evidence). Separate attempted messages from admitted exchanges. On uncertainty, record the original operation, grant and receipt state without another delivery action. Do not infer a deadline or transport failure from unchanged records. Verify expired, superseded and forgotten grants separately in controlled broker tests. A toolbar comparison cannot prove native delivery.

## Check after desktop use

At both toolbar heights cross two paths. In one, leave the popup on **Check review status**, finish work in the desktop app and press Space once in Firefox. In the other, leave and return to Check by keyboard before that same activation. Verify the reader's actual window and target, the browser's active control, visible progress and the complete audible terminal result through quiet settlement. Keep a working speech control. Require no further input to hear the result. Compare direct focus without desktop work. On Tab away and return require the ordinary current description once.

Exercise a response in the same event cycle, a delayed response, an unavailable or uncertain answer, timeout with a late reply, a previous send beside a newer preview, permission loss, a later selection, scrolling, focus departure and return, blur, replacement and teardown. Count terminal announcements, changing descriptions, live updates and actual speech separately. Include absent and throwing notification methods and confirm existing behavior in the remaining packages. A transfer from Send or Retry, a retired Check, an unchanged render or a newer owner's result must never use this stationary path.

Use controlled broker comparisons for a short wait, a longer wait across background suspension and explicit loss of in-memory state. Preserve the operation, source, permission and capture comparisons. Keep a fresh grant in memory only. A refusal or unconfirmed send gives no automatic recheck or retry. Reconcile all [installed evidence](#independent-delivery-evidence) separately.

## Named Firefox result

Force a stale first Send in a controlled renderer. Verify the same group, one complete result, the guidance to read again, proper keyboard order, visible focus and recovery without another send. Separately use accepted defensive replies with no eligible delivery control to compare a current and a previous result beside a newer preview. A synthetic reply is no evidence that a broker or native host produced it. Compare an already focused group, an incoming action, later movement or selection, blur, a newer read and teardown. Compare Chromium and the two preview-only browsers.

At both toolbar heights capture the full text, accessible name, description, focus before and after, any notification or live update, reader events and actual audio until quiet and on deliberate return. Require one copy of the message, including any **Previous send** qualification. Count repeated words inside one utterance. Preserve the actual next Tab, Pair and Read actions. Check the original operation, exact call counts and absence of additional permission prompts or writes.

## Return from the Firefox permission prompt

Compare a refused permission request before Read, after an unsuccessful Read and with a verified preview. Repeat with a dismissed request that still has no grant. In the first two states the visible and accessible answer must explain that reading remains possible without claiming a preview exists. With a verified preview, confirm that refusal preserves its identity and text. In every case, keep Allow available, withhold Send and make zero submissions.

1. Reproduce in a fresh paired Firefox profile with speech active before opening. Use the synthetic reference listing. Repeat without reading and after a deliberate Read. Reach Allow by keyboard, listen to the entire disclosure and capture the field names, local destination, three remembered permissions and separate pairing guidance. Keep Send, Check and Retry untouched in these consent trials.
2. In separate profiles allow, deny and dismiss the native request. Establish which prompt is visible before each action. If Escape closes only the extension, record the remaining native prompt and dismiss it separately. Do not infer a choice from a disappearing surface. Record the original and new focus owners, whether the popup survives, the effective permission and first ordinary reopening. Never reuse an incomplete attempt to claim a successful return.
3. When focus belongs to the page, use normal Tab and Shift+Tab navigation. Inspect the visible answer, accessible description and actual speech on the relevant action after each decision. In the original denial case Firefox displayed the off-state recovery but returning to Allow read only the disclosure. On an original grant without a listing, returning to Read omitted the permission result. Compare both cases and Send for an eligible preview against the [state table](plan.md#carry-the-permission-answer-on-a-deliberate-return). Require the correct current answer once, followed by the applicable description. Let long speech finish. Distinguish native Firefox notifications from extension feedback, automatic changes from deliberate revisits and focus on the preview document from focus on a control.
4. Exercise a surviving focused Allow, an owned handoff, pairing help, later scrolling, selected text, later focus and a closed popup in the mounted controls. Include an unavailable API, an unresolved read, request rejection, a repeated identical refresh, reversed replies, removal during an existing operation, regrant and a prior receipt. Verify stale decisions stay retired and automatic feedback uses one path. A user who moved on keeps their place. Count zero implicit permission requests, page reads, submissions, status calls and retries. Preserve ordinary explicit Send, Check and Retry in the separate delivery comparisons.
5. Check full and constrained toolbar height, wrapped text, both themes, ordinary and doubled text and all four sides of the focused control. Compare the earlier and corrected packages, field order, primary action and disclosure. Check the preview-only Firefox, Chromium, Safari and Companion boundaries. Record actual runtime checks separately from source, package and build checks.

## Hear the next action after an active listing changes

1. Use a disposable paired Firefox profile, a separate local inbox, a supported synthetic Odoo listing and a reader active before opening the toolbar. Record the package, fixture, theme, scale and actual painted area. Use a second listing with a different title and employer at the same address. Keep the original open until the test calls for a refresh.
2. With no previous attempt, deliberately allow local delivery, read the first job and reach Send by keyboard. Confirm its identity. Do not activate Send. Replace the fixture, then use the browser's normal reload while the original Send still owns focus. Capture actual audio across the trigger, document load, automatic reader traversal and ensuing quiet. Keep inspection, additional keys and pointer movement out of that interval. Compare the earlier and candidate recordings. Separate focus speech, live status, the browser's new document announcement, automatic reading and a deliberate revisit. Record silence, interruption, replay or missing evidence explicitly.
3. Inspect the painted result and accessibility tree. Confirm the old job and its Send are gone, Read and the warning remain legible and the permission is unchanged. Check the focus outline and containment, keyboard order in both directions and the complete deliberate-return answer. Confirm the warning is not also a following status repeating the same action description. A separate Read must reveal only the second job and restore ordinary feedback. Inspect inbox state independently. Record admission, attempts and process starts only where directly measured.
4. Repeat with compact and ordinary available heights, default and doubled text, both themes, and without the reader. Include repeated notifications for one change, focus elsewhere, removal during a Read, a surviving earlier attempt, and permission loss or refusal. Cover controls that cannot be induced reliably with deterministic event tests and keep those distinct from installed runs. Check other shared packages and their existing permissions using the source and packaging checks.

### Separate focus speech from a queued description change

1. In the mounted popup, record whether Read is connected when its context changes. Inspect its final references, text, siblings, focus count and trusted handler. Check the direct handoff and a browser fallback to the body. Repeat with another focus owner, a selection in surviving text, intentional scroll, permission changes and a prior receipt. A repeated event must cause no extra movement or presentation.
2. In installed Firefox, capture the whole first Read, permission choice, uninterrupted refresh through quiet, both deliberate keyboard returns and the separate revised Read. Begin each recording before input. Match speech to the original action, focus, description changes, live output, document loading and automatic reading. Check for the full warning again after the new title. A clipped recording or an unexplained repeat leaves the result open.
3. Keep the two visible documents distinct and account for hidden loads. Correlate raw key records with delivered events and visible actions. Investigate extra releases or missing ownership. Compare the warning, focus outline and selected text before and after the change. When the short warning fits, exercise deliberate scrolling separately in an overflowing layout. Keep the inbox, permission and process checks from the [installed comparison](#hear-the-next-action-after-an-active-listing-changes).

## Compare the employer, destination and action text

1. At the same desktop display and popup size load each packaged build into a fresh isolated Chromium profile. Record the browser version, scale, archive and local receiver. Open the toolbar on the same local vacancy. Compare the rendered role, employer, Read, destination, no-application explanation, Send, source line and expanded listing details. Use actual text metrics or recorded browser styles. Do not derive a CSS font size from an image. Keep the original smaller text as the baseline.
2. Repeat at a regular height and at 389 CSS pixels, in both palettes, with ordinary and doubled scale. Read deliberately and use Tab, reverse Tab, Enter, Space, Page Down, Page Up and Escape to inspect and return. Check the focused action and outline, readable scroll range to the end of the disclosure and the separation between the last help text and following content. Confirm these actions caused no delivery or new permission and that the isolated pairing was removed. Compare wraps and the action's position relative to the listing separately from absolute screen coordinates.
3. Check paired and preview Firefox, long titles and URLs, absent employer, pending, recovery and a changed page. Verify the actual current keyboard path and speech before and after the style change. Keep the existing local receipt and earlier-attempt checks. Compare capability-specific archives, the independent Companion control and Safari resources. Keep unsigned package review separate from a real Apple installation.
