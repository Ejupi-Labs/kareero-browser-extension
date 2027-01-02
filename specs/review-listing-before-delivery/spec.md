# Feature specification · Review a listing before local delivery

**Status** Draft for independent review · [Extension issue 14](https://github.com/Ejupi-Labs/kareero-browser-extension/issues/14) · `review-listing-before-delivery`

A person opening the toolbar can see what Read will do, recognize the vacancy beside the next action and tell whether it reached the desktop. A successful delivery places a listing in Kareero’s **Browser inbox** on this device for review. Only the desktop can link it to a goal. This action never applies to an employer.

On the [starting revision](https://github.com/Ejupi-Labs/kareero-browser-extension/tree/229f82e7f1b0bbdf93d3cbbad61c35d9b4ddd39f), paired Firefox places the first title more than 500 pixels down a 352 × 600 popup. At 352 × 389, Send can be in focus with the entire listing below the viewport. Preserve the [focused-action contract](../keep-focused-listing-action-visible/spec.md) throughout this redesign.

## User scenarios and testing

### US1 · Decide what to read and recognize the result (P1)

I open the toolbar on a listing. I can preview it without pairing. The role, employer and source tell me whether I have the right listing. I can read and select the entire captured text before making a decision.

**Independent test.** Open without a previous send. Confirm no page read. Choose **Read this listing** on the supported synthetic Odoo page. Compare the visible cue and all six fields with the observation. Repeat with missing information, an unsupported page and a replaced document. Only a successful current read supplies a new transferable preview.

### US2 · Allow local delivery and deliberately send (P1)

I can tell what stays in my browser, what Firefox remembers and what Send will pass to Kareero. I can decline permission and continue reading. If I grant permission, I still decide whether to send.

**Independent test.** In separate paired profiles, deny, dismiss, grant and revoke. Compare the effective permissions and next visible action after normal return. Verify zero submissions until a trusted, eligible Send. Confirm one arrival and a distinct desktop next step. Repeat the delivery path on paired Chromium with its own permissions.

### US3 · Resolve a previous send without confusing two listings (P1)

I can check an uncertain result after reopening. If I read another observation with the same title, I can tell which send the result belongs to. I can retry only when Kareero has established that the original attempt is eligible.

**Independent test.** Check a confirmed receipt, a genuinely lost reply and an occupied inbox separately. Compare the original operation and the newer preview after late replies. Verify that reopening preserves recovery but removes the live preview and Retry. In a separate still-open case, deliberately activate an eligible Retry once. Compare what the receiver admitted, what it committed, which receipt exists and what the person saw.

## Interaction and visual design

Use one vertically scrolling document. Lead with the existing 32 px mark and “Kareero” alongside a compact **Listing preview** heading. The mark is decorative. On first use, explain “Preview the supported Odoo listing in this tab. Reading keeps it in your browser.” Keep Read available after success, with secondary emphasis while a delivery decision is available.

| Area in reading order | Decision |
| --- | --- |
| Current listing | Lead with the role in the strongest type, then employer and a quieter source line such as “Odoo Recruitment · Job 1”. Put the current read time beside the source. Keep both with the current role when an older result arrives. Give the source and time their own space when they wrap. |
| Next action | In delivery packages place the destination, concise state and applicable control together directly after the cue. For example, “To Browser inbox on this device. No application will be sent.” Keep the field list and **Pair with the desktop** easy to find without putting setup instructions above the role. Preview-only packages proceed to details. |
| Earlier attempt, when present | Use a separate **Previous send** heading with its own status. When the previous operation is the one available to check, associate Check with that heading. If required before Send, explain why and make Check primary. An earlier receipt carried alongside a newer attempt gets no invented controls. |
| Listing details | Show the full observation in reading order, including the exact URL, precise UTC read time and available excerpt. A compact cue may shorten long names with a visible ellipsis only if the complete identity is directly reachable and selectable. Long detail stays in normal flow below the controls. |

Keep one strongest available action at each step. Use Read on first use, Allow for an eligible preview needing Firefox consent, Send when ready, Check for unresolved delivery and Retry only when eligible. A confirmed receipt gives priority to the desktop instruction. Keep optional controls quieter. Avoid duplicate active Read controls in the same group.

Use the warm neutral canvas and existing light and dark palettes, system type, a clear left edge and modest section rules. Aim for 16–20 px side insets, 8 px between related controls, 16 px between groups, 15 px body text and a 19–21 px semibold role at default scale. Allow a minimum 44 px action height and room for the complete offset focus ring. Let labels wrap and actions stack. Use 4.5 to 1 text contrast and 3 to 1 focus contrast or better. Preserve system colors in forced-colors mode. Use words for outcomes and distinguish primary and secondary actions by shape or fill as well as color.

## Requirements

- **FR-001 · Explicit read.** Opening may load existing recovery metadata and effective permission. It performs no page extraction, permission request or submission. Explain the supported scope before a trusted Read. Mark reading in progress, suppress repeats and retain a clear Read path. Distinguish unsupported, inaccessible, unverifiable, timed-out and changed pages. Explain how to open the supported listing, retry Read or read the changed page again. Invalidate the old preview and its Send while retaining independent recovery.
- **FR-002 · Faithful preview.** Derive the cue and details from one verified observation. Preserve title, employer, source and listing ID, original URL, read time and the complete captured excerpt. Say “Employer not identified” or “Excerpt unavailable” when absent. Keep the 1,000-character excerpt limit visible. Treat all values as inert text, including markup-like strings, long tokens and URLs. Never infer missing facts or identify a capture by title alone.
- **FR-003 · Consent.** Before Read disclose only the field names and destination, without inspecting the page. After Read make the exact captured values available before Send. Identify the Firefox profile’s remembered native messaging, browsing activity and website content permissions and the separate desktop pairing for the OS account. Only trusted **Allow local delivery** may request them. Keep permission checking, allowed, off and unavailable distinct. Denial, dismissal without a grant and loss of permission leave Read available and withhold delivery. A rejected request can still require an effective permission check. Preserve pending feedback and show the actual state on return. Losing permission invalidates the ability to use any earlier Retry grant, including a reply still in flight. Regrant alone never restores Retry. Require a new eligible Check. Pairing and permission never submit.
  - When I [come back from a Firefox permission decision](quickstart.md#return-from-the-firefox-permission-prompt), I can hear the current, visible result on the relevant action. If delivery is off, I hear how to proceed before the list of fields shared by Send. If it is allowed, I hear that before the next applicable step. My listing, earlier receipt and decision to send remain separate. A native prompt or an action I moved to keeps control of focus. A refusal before a successful Read cannot claim that I have a preview. Refusing permission leaves any actual preview intact.
- **FR-004 · Focus and reading.** Retain the focused control while usable. If it disappears while the popup still owns the transition, reach eligible Send or Read after Allow, Check after Send when available, otherwise the appropriate enabled action, fresh Read or a named result with a usable next Tab stop. Show the whole focused target, indicator and actionable outcome together before corrective input. Use minimum scroll, none when already visible. Respect native prompt ownership, later focus, text selection and intentional scroll independently, including scroll with unchanged focus. Preserve reading position through unrelated reflow. Cancel stale reveals on newer interaction, render, blur, replacement or disposal.
  - The keyboard outline on **Pair with the desktop** and **What goes to Kareero** needs space on both sides of the stroke. When collapsed, leave a visible gap before the next caption. When expanded, keep the first line of help clear. Preserve the native disclosure, existing focus treatment and 44 px minimum target. Compare [the letters next to the outline](quickstart.md#read-help-with-the-keyboard) under SC-001 through SC-003.
- **FR-005 · Accessible feedback.** Provide stable visible and computed action names, distinct context for earlier attempts, descriptive state and a logical Tab and Shift+Tab sequence. Announce each meaningful change once. Keep repeated cues and unchanged status out of new announcements. Retain selection in surviving text. Reach all details with keyboard, pointer and enlarged text, without horizontal scrolling, nested scroll areas, obscuring overlays or clipped controls.
  - When the completed action gives focus to a different action, that new control must convey the result and any desktop direction once, even if progress and completion arrive within one speech event cycle. Keep the prior-attempt cue with the result it qualifies. A stationary control or deliberate departure must not trigger a focus transfer to convey feedback.
  - Check may already be visible when Retry starts. If an owned Retry leaves Check as the next action, present the current outcome exactly once even when the browser reports a change to the incoming button’s description after focus. Count both events. An unconfirmed result leaves one usable Check for the same attempt, without claiming a receipt or an empty inbox. Never reuse the previous grant.
  - After desktop work the browser may still show **Check review status** focused while the reader has returned only to the browser frame. One deliberate Check must give the complete current outcome without further keys. Keep visible progress and a stable control. Preserve the previous-send cue when the newer preview is unrelated. Do not require an extra focus change, wait or repeated Check.
  - When the old action disappears and no eligible delivery control can take its place, retain the named **Delivery result** group. Convey its visible previous-send qualification, outcome and any next step once. Count repetitions inside one spoken sentence as well as multiple speech requests. Keep the next safe keyboard destination.
  With a keyboard action still in control, the installed reader must convey one complete Read, Send, Check or Retry outcome, including the applicable next step. Count both a description spoken on focus and a live announcement. A silent result and a repeated receipt both fail. Preserve later focus, scrolling, selection and the description available on returning to an action.
- **FR-006 · Explicit delivery.** Only trusted **Send to Kareero** on the eligible, current reviewed capture starts a new send. Keep pending controls stable and guard against duplicate activation. Distinguish confirmed receipt from the last observation of inbox occupancy. Identify the local Browser inbox and the next desktop step on confirmation. An occupied slot, matching title, rejection or uncertain reply cannot establish receipt. Do not promise an item still awaits review after it has moved.
- **FR-007 · Recovery.** **Check review status** inspects the original operation without submitting. Reopening uses only retained recovery evidence. Attribute any confirmed receipt to its own attempt. Require a new Check for occupancy and never restore a Retry grant from storage. A new Check supersedes the prior occupancy and grant. If an earlier receipt, a later uncertain send and a fresh same-title preview coexist, only the uncertain send owns Check. The fresh preview follows the existing replacement rules. Permit **Retry send** only on trusted activation with the same still-live capture after Check confirms an empty inbox and an uncommitted attempt with a valid one-use grant. Keep the original operation and payload. Revocation, expiry, stale preview, newer capture or closure preclude that Retry. Preserve an attributed late result or bound predecessor refusal. Never let an obsolete Check confer authority on a newer preview. A Check that verifies an empty inbox, with this send’s receipt or with proof that it was not recorded, allows a newly reviewed send to replace the attempt, as [Settle a send that left no record](#settle-a-send-that-left-no-record) states.
- **FR-008 · Compatibility.** Preserve preview-only Firefox and Safari, paired Firefox and Chromium, each package’s existing capability checks and the two separate Chrome Companion interfaces. Retain existing extraction, validation, manifests, storage, protocol, host and installed data. No new site access, persistence, telemetry, desktop action or application authority.

## Success criteria

| Criterion | Pass condition |
| --- | --- |
| **SC-001** | With the reference listing and no earlier attempt, the complete role, employer, source, read time and applicable Allow or Send including focus outline fit together at both 352 × 600 and 352 × 389 before scrolling at default text size. The role begins in the upper half of each viewport after Read. All six fields match and remain reachable for long and missing-value cases. Opening and failed Read produce zero transfers. |
| **SC-002** | Each Firefox permission case shows the effective state, correct actual focus owner and a usable next step on settlement or first ordinary re-entry. Count zero requests from non-consent events and zero submissions from any permission outcome. |
| **SC-003** | At both heights verify full owned focus and outcome after consent, Send, Check, eligible Retry and named fallback inside the actual painted popup area, including any outer browser clipping. Verify both themes, enlarged text, complete details, stable later focus, selection and scroll, and one spoken update per meaningful change. Measure actual paint, semantics and speech separately. |
| **SC-004** | The confirmed case admits one original submission and one matching receipt. One Check adds only a same-operation status exchange. Restart preserves the receipt and single item. In a separate lost-reply case, passive recovery finds the original receipt with no second submission. |
| **SC-005** | Across occupied, stale, same-title, delayed, superseded and reopened cases there are zero unintended submissions or misattributed results. For installed Retry success at each height require the original grant used once for the admitted submission, a commit on that same operation and payload, its own receipt linked to one new item and a visible confirmation with the correct focus. Record each separately. An admitted Retry may encounter another occupant and create no receipt. A committed Retry may lose its reply. Neither satisfies the complete success case. |
| **SC-006** | The exact candidate passes source and package checks. The applicable installed preview and delivery routes preserve their capabilities and visual behavior. Both Chrome Companion variants retain their existing interfaces and permissions. Record any unobserved platform or interaction as incomplete. |

[Implementation plan](plan.md) · [Verification guide](quickstart.md) · [Tasks](tasks.md) · [Review checklist](checklists/requirements.md)

## When the current page replaces a focused Send

A reader who refreshes a vacancy while reviewing Send needs to know why that action disappeared, whether their permission still applies and what they can do next. A replacement at the same address can be a different job. Preserve the existing changed-page warning and the explicit Read action. The prior title, earlier Read and delivery permission never authorize a new Read or Send.

- With no earlier attempt and local delivery allowed, a page change that removes the focused Send in the active paired Firefox popup must convey the change and recovery action through one product presentation. Preserve the permission state. Keep Read reachable with its visible name, full context on a deliberate revisit and a visible focus outline. Keep the warning visible and accessible while it applies. The reader must not immediately encounter another copy of that same warning after the described control on a forward read.
- If the user or browser has moved elsewhere, respect the new position. Preserve surviving choices, reading position and selection. Do not recover focus from a different window, tab surface, prompt or hidden popup. Never erase an earlier receipt or take its Check or Retry action away to simplify feedback.
- Measure one product announcement per change under FR-005. Listen through the following document load and uninterrupted reader traversal. Separately report repeated speech caused by an independent browser document read, the exact message heard on deliberate return and any clipped interval. A focus event, a computed description or a truncated recording cannot prove the listening outcome. Keep any unexplained duplicate or missed answer open.

### Hear the recovery once, including delayed description events

When Firefox returns focus from the disappearing Send to **Read this listing**, the first presentation must name the action and convey the current local permission and the whole visible recovery instruction. A second reading of the warning from a queued description event on that button fails FR-005, even if an intervening document announcement separates the two readings. Check the actual speech and the event that caused each reading. Report independent document traversal separately.

On a later deliberate visit, hear the full current context once again. Keep one usable Read in its original tab position. A genuine permission change must retire the old answer. Another notification for the same document change must leave focus, the current text selection and intentional scroll alone. No automatic Read, permission request or delivery follows from this transition.

## Read the employer and the main action together

When reviewing a listing in the toolbar, a person can compare its employer with the job title and see what the primary action will do. In particular, the employer, local destination, main action and review text must stay legible together when a browser supplies a smaller body font to its extensions. Do not rely on the reader guessing the employer from the URL or inferring the destination from the button.

Use the document's ordinary reading size on the listing surface. Keep the role heading prominent, source and observation time secondary, and the permission or delivery explanation next to its decision. Keep the existing wrapping, disclosure, focus and recovery rules in FR-004 through FR-008. The separate Companion, local-only preview and delivery options retain their current capabilities.

## Keep the first Read and the return from pairing help in view

When I open a short toolbar at doubled text size, I can read what **Read this listing** does and reach it by the first Tab without adjusting the view. When a listing changes while Send is focused, I can read the warning, check pairing guidance and return to Read by keyboard without losing the explanation.

Apply FR-001 through FR-005 and FR-008 with these layout requirements at an actual painted 352 × 389 and 352 × 600 CSS pixels, in both themes and at ordinary and measured doubled text size.

- On opening, show the complete “Preview the supported Odoo listing in this tab. Reading keeps it in your browser.” and the whole Read control, with clearance for its focus outline. On the first Tab keep the scope and complete focused outline in view without corrective input or unnecessary scroll. Field names and the delivery destination remain reachable before a Read in the delivery packages. Captured values appear only after a deliberate successful Read. Browser inbox is the destination of Send. Read retains its original browser-local explanation.
- After a same-address replacement removes focused Send in the allowed paired Firefox case with no earlier attempt, keep the full existing changed-page warning, Read, permission answer and **Pair with the desktop** summary in their existing reading and Tab order. They fit together in the short toolbar on automatic Read focus, on the next Tab to the summary and on reverse Tab to Read, including the complete active outline. Keep the current permission followed by the warning in Read's accessible description. Retain the native disclosure, the existing Chromium Read, status and disclosure order and each package's ordinary recovery path. Long expanded help remains available through ordinary document scrolling.
- Preserve the 32 px decorative mark, one column, one document scroller, 18 px reference side insets and room for the full 2 px outline with 3 px offset, including where a scrollbar reduces the available width. Keep 44 px minimum targets, native text scaling and at least two clear CSS pixels between a focused disclosure outline and adjacent text ink, open and closed. Keep the existing words, role emphasis, employer, quieter source and read time, secondary Read and primary decision. Allow wrapping and ordinary scrolling for long values and narrower views. Keep explanations, details and the exact six observation fields complete and selectable. No fixed or sticky action bar, nested scroll area, reduced text scale or truncated guidance.
- After the first successful Read preserve SC-001 at ordinary text size. At doubled text size the complete local destination, no-application line, applicable permission answer and focused Send including its outline must fit together before an additional gesture. Inspect the complete current identity separately through the ordinary reading route. Keep the existing exact observation description on Send and all six full values reachable before delivery.
- Preserve existing keyboard order, focus ownership, selected text, deliberate scroll, native permission state, trusted action, disclosure text and single feedback path. Opening may load existing recovery metadata and effective permission under FR-001. Opening, focus, layout, help, a page replacement and the quiet interval cause no extraction, permission request, send, delivery status exchange or retry. A fresh explicit Read after the warning supplies the new capture. Preserve independent earlier-attempt evidence, the one current product announcement, permission and preview privacy boundaries, and manual copying in Safari.

Under SC-001, SC-003 and SC-006, compare first opening, first Tab, first Tab after Read, automatic recovery, quiet, disclosure opening and closing, reverse return and fresh Read without corrective input. Measure actual painted controls, all four edges of the outline and relevant text, scroll and selection, computed descriptions and native speech independently. Use the [short-toolbar comparison](quickstart.md#keep-the-first-read-and-the-return-from-pairing-help-in-view). This is a layout-only change. Existing JavaScript, action ownership, feedback, permission and delivery behavior are the reference. If layout alone cannot meet a criterion, retain the finding for separate review.

## Keep the current action and its answer together

When I Tab from a preview to Send, I can see the destination before deciding. If the page changes while I am there, I can tell what happened and read the new listing. When I read it, I see the new role before deciding whether to send it.

This is the separate presentation follow-up to the [short-toolbar layout](#keep-the-first-read-and-the-return-from-pairing-help-in-view). Keep its opening improvements and existing toolbar requirements. Apply FR-004, FR-005 and FR-008 on both heights, themes and text scales under SC-001, SC-003 and SC-006.

- On the first uninterrupted forward Tab from Read to its enabled Send, show the complete Browser inbox destination, no-application line, applicable visible permission answer and Send outline together in both delivery packages.
- On the existing automatic paired return to Read, show the whole warning, Read, permission answer and collapsed pairing summary together at 352 px. Keep them visible on Tab to the summary and Shift+Tab back, including after closing help. If the group is too tall at 320 px, show the warning through the permission answer with the whole Read outline. Show the complete summary outline on Tab and restore the Read group on reverse travel. Keep open help normally scrollable.
- On a fresh explicit Read after the change, show the retained Read control and new role, employer and source together where they fit. Prioritize Read with its full outline and the start of the role for a longer identity. Keep all original values accessible and selectable in document order.
- Use only the smallest necessary movement. An intentional reading gesture or newer action takes priority. Never restore an old position solely because focus returned. Preserve one focus handoff, the existing description and announcement paths, and all current limits on reading, delivery and permissions.

## Recover the focused action after reading pairing help

A person who has just read pairing help can close it from the keyboard, see where focus remains and return to Read to understand why another reading is needed. Keep the existing [changed-page requirements](#keep-the-current-action-and-its-answer-together), including the visible warning and permission answer at 320 px.

- When keyboard activation collapses help after scrolling, reveal the focused summary's outline if it has left the viewport. Preserve ordinary reading when help is open. Do not move focus, open help, clear a selection or change permission.
- Honor completed native reverse navigation from the collapsed summary to Read even when a browser labels the shifted Tab press as unidentified. Require corroborating physical input, reciprocal focus travel and the matching named Tab release. An ambiguous key alone never permits movement. No other shortcut, action or delivery gains this exception.
- Keep the entire source label with an explicitly refreshed identity when the complete group fits, including fractional text bounds. Preserve the existing priority for longer identities and the user's later input.

## Keep the reason for rereading beside the action

After a change at the same address, the person returning from pairing help needs to read why the previous listing is gone. In the measured paired Firefox layout at 320 × 389 and doubled text, keep the full warning, Read, permission answer and collapsed summary together, including the complete active outline. Verify the initial recovery, the collapsed guide after scrolling and both reverse release orders in both themes. This is the existing [changed-page return](#recover-the-focused-action-after-reading-pairing-help). A release the browser cannot identify still authorizes no scripted movement.

Keep all wording, text size, normal scaling, selection, margins between controls, minimum targets, focus clearance and the original disclosure. Longer content still scrolls in the document. Preserve the existing priority when a group genuinely cannot fit. Keep ordinary first use, other permission states, the refreshed identity and the decision to Send unchanged.

## Settle a send that left no record

Kareero on the desktop can be stopped while it saves, or a send can fail to reach it at all. The browser then holds an attempt with no answer. When I check it, I learn whether it arrived, and I can go on without clearing any data.

### Rules

- **Verified means replaceable.** Only a verified Check reply can report an empty inbox for an attempt: either with the receipt of that send, or with proof that it was not recorded. Either reply allows one newly reviewed, explicitly sent listing to replace the attempt. This holds for an attempt of any age. A reply that reports another listing waiting, an unknown inbox, no answer, an answer for another exchange or a receipt that differs from the retained one allows nothing.
- **A retained receipt stays true.** A verified reply without a receipt does not contradict a receipt the browser already holds. The popup keeps saying that the send reached Kareero and reports what the Check saw in the inbox. This covers desktop data that was removed or restored after the send.
- **Nothing new is stored.** The permission to replace lives in the memory of the background script, like a Retry grant. After the popup is reopened, or the browser unloads the script, I press Check once more. The stored record keeps its present fields, so the previous extension can still read it.
- **Retry keeps its limits.** Retry needs the original preview in the same popup, a live one-use grant and an approval less than 24 hours old. An older attempt can be verified as not recorded and replaced, with no Retry. A new send discards any earlier grant before it sends anything.
- **One action at a time.** A popup offers either Send for a newly read listing or Retry for the original preview, never both.
- **No second copy by itself.** Nothing is sent without a click. The browser reports “not recorded” only from a verified reply. Kareero keeps a record of a Check before it answers, so a copy of the original send that arrives later is refused. One limit remains: removing or restoring the Kareero inbox file removes these records. A send still held by a stalled program at that same moment could then be saved into the new file.

### What the popup says and permits

“Checked” means that I pressed **Check review status**. Send means that I read a listing and send that one.

| What happened to the send | Answer to a Check | Popup says | Next step |
| --- | --- | --- | --- |
| Held back before it left the browser | Not asked | This send didn’t reach Kareero. | Send |
| Held back because the page changed, and the earlier send must be checked again | Not asked | This preview couldn’t be sent. Read the listing again before trying. After the reading: Check the previous send before sending this listing. | Read, Check, then Send |
| Never reached Kareero, stopped while saving, or could not be saved | Not recorded, inbox empty | A | Same popup: Retry. Another reading: Send |
| Older than 24 hours, or the computer clock changed | Not recorded, inbox empty | A | Send. Retry only while the approval is less than 24 hours old |
| Any unsaved send while another listing waits | Another listing waits | B | File that listing in Kareero, Check, then Send |
| Saved, answer lost, still waiting | Receipt, inbox occupied | This send reached Kareero on this device. The listing was waiting at the last check. | Review the Browser inbox, Check, then Send |
| Saved, answer lost, already filed | Receipt, inbox empty | This send reached Kareero on this device. No listing was waiting at the last check. | Send |
| Receipt held, but Kareero’s data was removed or restored | Not recorded, inbox empty | This send reached Kareero on this device. No listing was waiting at the last check. | Send |
| Kareero still busy, missing, or unable to answer | No verified answer | D | Check again |

| | When | Text |
| --- | --- | --- |
| A | Verified as not recorded | “This send was not recorded and no listing was waiting at the last check.” With another listing read, add “You can send this listing.” With nothing read and no Retry, add “Read a listing to start a new send.” With Retry, add nothing. A Read that begins while Retry is offered adds nothing until it ends. |
| B | Another listing waits | “A listing was waiting in Kareero when this send was checked, so this one was not saved. Review the Browser inbox in Kareero, then check again.” For an identical listing: “A matching listing was waiting in Kareero when this send was checked. Review the Browser inbox in Kareero, then check again.” |
| D | A Check could not settle it | “Couldn’t confirm this send. Check again. If this stays, update Kareero and pair this browser again.” With another listing read, say “the previous send”. When the reply still saw the inbox, keep the sentence that says whether a listing was waiting. |
| D with a receipt | A Check could not settle the inbox, and another listing is read | “This send reached Kareero on this device.” Then the sentence about the inbox, then “Check again. If this stays, update Kareero and pair this browser again.” |

Each answer replaces the visible result once. Keyboard focus stays on Check, and a newly offered Send or Retry is reached in the ordinary Tab order. Permission, focus and announcement rules in FR-003 to FR-005 are unchanged.

### Older Kareero

An installed Kareero that does not keep a record of a Check answers as before. It verifies only attempts it already knows, and leaves the others unconfirmed with text D, which leads to the update. Pairing again is part of the update, because the browser pairing keeps its own copy of the desktop program. This extension is released before the Kareero version that records a Check.

| Criterion | Pass condition |
| --- | --- |
| **SC-007** | In `tests/listing-delivery.test.mjs` a verified answer allows exactly one newly reviewed send, for an attempt of 30 hours, after a background restart, in a second popup on another page and with a retained receipt whose data was removed. An answer with a different receipt allows nothing. In `tests/popup.test.mjs` texts A, B and D appear as above, exactly one of Send and Retry is offered, focus stays on Check and the changed result is announced once. A Check that sees a waiting listing allows nothing. After a send held back because the page changed, a new reading says to check the previous send. A Read that begins without Retry leaves the result unchanged while it runs. |
