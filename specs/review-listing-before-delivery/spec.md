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
- **FR-004 · Focus and reading.** Retain the focused control while usable. If it disappears while the popup still owns the transition, reach eligible Send or Read after Allow, Check after Send when available, otherwise the appropriate enabled action, fresh Read or a named result with a usable next Tab stop. Show the whole focused target, indicator and actionable outcome together before corrective input. Use minimum scroll, none when already visible. Respect native prompt ownership, later focus, text selection and intentional scroll independently, including scroll with unchanged focus. Preserve reading position through unrelated reflow. Cancel stale reveals on newer interaction, render, blur, replacement or disposal.
- **FR-005 · Accessible feedback.** Provide stable visible and computed action names, distinct context for earlier attempts, descriptive state and a logical Tab and Shift+Tab sequence. Announce each meaningful change once. Keep repeated cues and unchanged status out of new announcements. Retain selection in surviving text. Reach all details with keyboard, pointer and enlarged text, without horizontal scrolling, nested scroll areas, obscuring overlays or clipped controls.
- **FR-006 · Explicit delivery.** Only trusted **Send to Kareero** on the eligible, current reviewed capture starts a new send. Keep pending controls stable and guard against duplicate activation. Distinguish confirmed receipt from the last observation of inbox occupancy. Identify the local Browser inbox and the next desktop step on confirmation. An occupied slot, matching title, rejection or uncertain reply cannot establish receipt. Do not promise an item still awaits review after it has moved.
- **FR-007 · Recovery.** **Check review status** inspects the original operation without submitting. Reopening uses only retained recovery evidence. Attribute any confirmed receipt to its own attempt. Require a new Check for occupancy and never restore a Retry grant from storage. A new Check supersedes the prior occupancy and grant. If an earlier receipt, a later uncertain send and a fresh same-title preview coexist, only the uncertain send owns Check. The fresh preview follows the existing replacement rules. Permit **Retry send** only on trusted activation with the same still-live capture after Check confirms an empty inbox and an uncommitted attempt with a valid one-use grant. Keep the original operation and payload. Revocation, expiry, stale preview, newer capture or closure preclude that Retry. Preserve an attributed late result or bound predecessor refusal. Never let an obsolete Check confer authority on a newer preview.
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
