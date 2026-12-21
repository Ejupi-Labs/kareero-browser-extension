# Implementation plan · Review a listing before local delivery

**Status** Draft for independent review · [Requirements and interaction design](spec.md)

## Integration order

Start with [the focused-action branch](https://github.com/Ejupi-Labs/kareero-browser-extension/tree/229f82e7f1b0bbdf93d3cbbad61c35d9b4ddd39f) from [PR 13](https://github.com/Ejupi-Labs/kareero-browser-extension/pull/13). Obtain independent requirements, architecture, design and quality review before implementation. Reconcile the exact reviewed assembly of that change before merging this one. Repeat affected checks on the combined tree. [Issue 12](https://github.com/Ejupi-Labs/kareero-browser-extension/issues/12) retains its own permission, focus and installed evidence obligations. [Harness issue 41](https://github.com/Ejupi-Labs/kareero-harness/issues/41) owns the paired desktop journey, including deferral, goal linkage and restart. Agree the two package revisions and compatible receiver before measuring that journey.

The Extension maintainer owns the shared toolbar. Follow the [contributor instructions](../../AGENTS.md). Use the current HTML, CSS and JavaScript modules, package builders and test tools. No dependency, message, schema, migration, registration, API or manifest change is needed.

## Presentation boundaries

1. **Layout.** Give [Listing Preview](../../src/popup.html) a dedicated styling scope in [popup.css](../../src/popup.css). Preserve the shared width cap and the other popups. Align source order, keyboard order and visible sections. Keep the short identity ahead of permission and delivery. Place long content and secondary setup guidance below them. The [Firefox consent module](../../src/firefox-transfer-permission.mjs) currently moves permission, delivery and disclosure together ahead of the entire preview. Use an explicit insertion point after the cue so the runtime order matches the design. Keep permission status close to Allow and its owned successor.
2. **Observation.** The [popup controller](../../src/popup.mjs) supplies the verified capture. Keep [extraction](../../src/listing.mjs), normalization and bounds unchanged. Populate cue and details from that capture using inert, directionally isolated text. The clipped cue never supplies the payload. Reuse surviving text nodes and controls across permission, delivery and viewport changes. Clear the full preview and cue together on invalidation. No earlier title, tab or document is reconstructed from recovery metadata.
3. **Interaction.** Keep the existing presentation owner for focus and minimum document scroll. Measure the rendered focus indicator and associated short outcome after reflow against the intersection of the document viewport and the browser’s painted popup. A 600 px document can be clipped to 389 px. Place essential content inside that smaller area through layout and ordinary document scrolling. Keep an existing usable target, then follow the [fallback rules](../keep-focused-listing-action-visible/spec.md#requirements). Retain the focusable named result and its next Tab route. A permission refresh may hide a focused delivery control. Recover that focus only while the popup owns it. Preserve later selection, deliberate scroll, pairing-help position and ordinary keyboard navigation independently. Recheck ownership on every delayed reveal.
4. **Feedback.** Give Read, permission, delivery and previous attempts distinguishable names and descriptions. Keep the observation outside live status. Change only the text for the state that changed. Keep the current read time visible with the role and source, separate from the attribution of an earlier Check. Avoid repeated speech from redundant live regions, re-rendering identical text or echoing the preview. Retain the original operation’s attribution while a newer capture is on screen.
   Keep each delivery update on one polite announcement path. Isolate the changing receipt from sibling visibility changes, action descriptions, earlier-attempt headings and directions to the desktop. Keep the focused result named and the relevant next step visible and readable. Returning to a control after the update must restore its current context. An unchanged message does not generate another announcement.
   Choose one way to convey the change. In the two packaged Firefox popups, a focused action can describe the visible plain feedback paragraph directly. A live status in that popup can be ignored, including when referenced as a description. Use the existing package identity only for presentation, independent of permissions. In either browser, an incoming action taking focus from a retiring delivery control should describe the complete, plain result as it takes focus. Retire the live announcement before changing the text for that transition. A quick response can be coalesced with progress and then interrupted by the focus move. Do not depend on elapsed time. Keep a single live update for a stationary Chromium control and defer only that control’s changing description until return. Keep earlier-send attribution, later intent and the separate fallback for a missing or hidden owner. A named fallback that reads its result on focus must not repeat it through a live update.
   Use the existing focus decision and the same visible wording. Keep ordinary polite feedback available when no action owns the change. Never describe a newer preview with an earlier attempt’s receipt. A moved or background action cannot reclaim focus or change the unrelated control’s description. Keep the original Read scope at opening. No extra focus events, user agent matching, timers, synthetic speech, hidden copies or additional authority.
   For an already visible Check beside Retry, distinguish a changing description from a result read on focus. Both can speak even when the visible paragraph has no live role. In paired Firefox, finish the single plain result and its attribution before the owned handoff. Compare a stable Check with a Check exposed with its complete description. Prefer retaining the node. If the measured duplicate requires replacing it, limit that to an unfocused incoming Check in this handoff. Preserve its ID, tab position, name and trusted action. Retire the old reference and update all focus and action references together. Never replace a stationary control, retake a departed focus or delay for speech. Leave the delivery client, broker and permission flow unchanged.

### Space around delivery help

The Firefox pairing section has two adjacent passages. The setup text is inside the native disclosure. The explanation of the fields sent to the desktop follows it and remains visible even when help is closed. Chromium shows the transfer instructions inside its own disclosure. Keep the existing indicator at its full offset. Reserve a small gap in ordinary flow after the summary when expanded and before the following Firefox explanation when collapsed. Avoid double space on expansion. Scope the rule to the listing preview in `src/popup.css`. Keep the initial action, shared Companion controls, permission UI, document scrolling and keyboard handlers unchanged.

### When Check stays in place

Handle this in [the popup renderer](../../src/popup.mjs). In the paired Firefox package only, when the document supports `ariaNotify`, leave progress visible on a stationary Check without a competing speech request. Defer the changing result part of its description before the text changes. A short progress announcement can suppress the terminal announcement even when each is issued only once.

Use the current delivery presentation and original action position. On an owned Check settlement with the same visible Check still focused in the active document, announce the changed, nonempty visible result once through the document. Include the visible **Previous send** qualification where applicable. Keep the text plain, restore the complete ordinary description for a later visit and leave focus and selection in place. If that API is absent or rejects the call synchronously, use the existing single description path. Do not infer success from dispatch of a speech event.

Keep ordinary behavior for other packages, incoming focus, safe replacements and the named fallback. Leaving and returning to Check, another read, earlier-attempt settlement, changed permission, lost ownership, backgrounding and disposal cannot revive a retired announcement. Never change current-slot or operation evidence, cache a grant across broker lifetimes, trigger a delivery action or request new permissions for feedback.

### When only the result can take focus

Keep the existing group, position and focus decision. In paired Firefox a description pointing to the group's own visible child can repeat the entire child on arrival. Use one accessible name built from the group's own **Delivery result** name, the **Previous send** heading only while it applies, and the visible message. Avoid exposing that message again as a description or announcing it via another route. Prepare the relation before focus. Do not copy the paragraph or encode stale state in the label. Remove any obsolete qualification on the next render.

Preserve unrelated presentations, including Chromium, Read recovery, permission UI, incoming Check, stationary Check and later reading. Test the actual first stale Send separately from accepted defensive reply shapes. Never alter broker projection or make a delivery in order to exercise a fallback.

## State and authority

Preserve the [client](../../src/listing-delivery-client.mjs), [broker](../../src/listing-delivery-background.mjs), [Firefox background](../../src/firefox-listing-background.mjs) and [v1 messages](../../src/listing-delivery-protocol.mjs). Render the existing evidence and eligibility. A visual state never authorizes an action.

| Evidence | Presentation and next step |
| --- | --- |
| No capture, no prior attempt | Make Read primary. Optional Firefox setup stays reachable before Read. Explain the transfer by field name only. Effective permission and recovery metadata can load without inspecting the page. |
| Valid capture | Show the role, employer, source and time, then the relevant action. In delivery packages keep the destination visible. Make the exact outbound values inspectable before Send. Pairing help remains secondary. |
| Firefox checking, off, unavailable or revoked | Keep the current valid preview readable. Explain checking, how to Allow when supported or how to reopen and check again. Withhold transmission until all three permissions are effective. Never infer a grant from prompt closure. Invalidate popup Retry eligibility when permission is lost. Accept no grant from a Check begun before loss, even after regrant. Retain attributable receipt evidence independently. A new explicit eligible Check is required to offer Retry again. |
| Confirmed | “Reached Browser inbox on this device.” Direct the person to review it in Kareero. A subsequent Check separately reports matching, empty, another listing or unknown at the last check. Keep the receipt even if the item has moved. |
| Unconfirmed, matching listing already waiting or different listing waiting | Identify the uncertainty or occupied inbox. Suggest checking the attempt or reviewing the desktop as applicable. These outcomes alone confer no receipt or Retry. |
| First Send refused or locally withheld | Distinguish a proven initial busy refusal from a prepared operation confirmed locally as never dispatched. Offer Check or fresh Read only as the broker permits. Local readback may need no native exchange. |
| Retry refused, stale or invalid | Preserve the original operation and its Check when available. A busy Retry cannot establish that the initial Send was refused or make the operation replaceable. Require a fresh eligible Read for stale evidence. |
| Verified empty and uncommitted | Allow Retry only with the broker’s live grant, original capture and same operation. Check supersedes an earlier grant even if its reply is lost. An empty inbox alone cannot enable Retry. |
| A newer observation or reopened popup | Separate Previous send from the current preview. Keep Check attached to the one operation the broker makes checkable. A bound predecessor refusal restores that Check and fences the superseded Check. Preserve the newer observation. A late ordinary Check cannot restore obsolete occupancy or grant. A closed popup has no continuation. |

### Three simultaneous observations

Use A, B and C as test names only. A was confirmed and is now represented solely by `priorReceived`. Report an earlier receipt without inventing A’s title, time or Check. B is a later unresolved operation with its own Check. C is the current preview, possibly with the same title as B. Bind the visible role, source and read time to C. Distinguish B’s action using the **Previous send** heading and accessible description. A reply for B may update its own outcome. It cannot turn C into a received listing or supply C with Retry. Permit a fresh Send for C only when current capture, permissions and the existing broker replacement decision allow it.

### What an admitted Retry proves

The [receiver’s decision](https://github.com/Ejupi-Labs/kareero-harness/blob/ff4febfde1b317bfef4c4fb49151dbb6748500d6/src-tauri/crates/listing-inbox/src/store.rs#L336-L448) distinguishes admission and grant consumption from a listing commit. An operation the receiver has never seen cannot get a grant from an empty inbox. For an admitted uncommitted operation, a fresh empty STATUS can issue a grant. Converting its exchange to SUBMIT while another listing is waiting can consume that grant without committing a listing. Conversely a commit can survive a lost reply. Render only what the current operation’s verified reply establishes. Keep attempted transport, grant use, committed record, receipt and visible outcome separately attributable.

## Package impact

| Package | Required verification |
| --- | --- |
| Paired Firefox | Preserve opt-in native messaging and both data permissions, trusted request timing, rejection readback, re-entry and loss of permission. Use the actual toolbar at both heights. |
| Chromium Listing Preview | Preserve the live popup and worker checks, paired Send, Check and Retry. Keep Firefox permission UI absent. Measure the installed toolbar. |
| Ordinary Firefox | Keep explicit Read and all fields. Verify no delivery, pairing or native controls become available. |
| Safari preview | Align [Safari markup](../../safari/popup.html) with the shared visual scope while keeping manual copy guidance. Verify the staged JS and CSS without delivery resources. Recompute the deterministic archive and reconcile the [workflow pin](../../.github/workflows/safari-preview-build.yml) when staged bytes change. Distinguish unsigned build from installed layout. |
| Chrome Companion variants | [Browser session](../../src/browser-session.html) shares CSS. Compare its appearance and controls. The [read-only package](../../companion/package.py) has its own interface. Preserve both packages’ capabilities, permissions and behavior. |

[Verification guide](quickstart.md) · [Tasks](tasks.md) · [Review checklist](checklists/requirements.md)

## Carry the permission answer on a deliberate return

In Firefox a live status paragraph can be visible and missing from the description even when the button references it. A native prompt can return focus to the page behind the popup. Changing the live region alone cannot establish what someone hears on coming back to the action.

Use the current permission state and visible message owned by [the Firefox consent panel](../../src/firefox-transfer-permission.mjs). Expose one plain description of the current answer to the relevant action in [the popup](../../src/popup.mjs). Keep the existing action names and Tab order. Use the same text for the visible answer and its accessible equivalent. Avoid a second discoverable copy, a live paragraph as the only description source, or a stale stored result. Preserve the existing Read, delivery and previous-attempt descriptions when they have their own results to convey.

| Current state | Action and context on return |
| --- | --- |
| Off, denied or dismissed without a grant | Allow carries the visible state and next step, then the disclosure, with each part once. The existing preview remains readable while mounted. |
| Allowed before a Read | Read carries the current permission state and the original description of what Read does. Never imply the listing was read. |
| Allowed with a sendable listing | Send carries the permission state, the current listing cue and the existing destination and no-application explanation. Preserve the exact data and visible ordering. |
| Checking or unavailable | Keep the current explanation and recovery step reachable. Remove any obsolete permission description. A missing grant cannot make an action operable. |
| Prior or unresolved delivery | Preserve the earlier operation and its own Check, Retry or result context. Permission is never delivery or receipt evidence. A permission change cannot erase or displace that outcome. |

A genuinely owned handoff may convey the decision on focus. If a surviving focused control already receives a live answer, avoid a second automatic description change and make the result available on the next visit. Preserve later focus, scroll, selection, blur and disposal. A later site focus or native dialog stays in control. Do not repair it with a timer or an automatic focus jump. An ordinary reopening derives only the current state from the existing permission and recovery reads. Preserve effective readback, trusted activation, request rejection, grant revocation and operation eligibility. No new permission, persistent state, command, storage read or transport change.

Scope any change to these presentation modules and their focused tests. Reconcile the staged Safari resource digest only if the existing build comparison requires it. Recheck all package boundaries when shared code changes. A Firefox-specific description must be absent in unpaired or non-Firefox variants.

## Present one explanation when a page replaces Send

Reproduce the ordinary paired Firefox toolbar transition with no receipt pending. The old action loses its listing and the active popup falls back to Read. The earlier layout used the changed-page text both to describe that destination and as a separate live status immediately following it. During automatic reading of the loaded document this leaves a second copy directly ahead of the same reader.

- Keep invalidation in the existing controller. Determine ownership using the actual pre-render focus and the existing post-render choice of a usable destination. Do not infer it from the grant or the action name. Limit the presentation change to the affected path. Preserve normal Read progress, live feedback away from a handoff, the existing permission answers and any independently surviving earlier transaction.
- When Read owns this handoff, put the visible explanation in reading order with the action it explains. Give the correction one source for the warning and one product announcement path. Retain the delivery decision in the accessible context. Coordinate visible and computed order so reading forward from the described control does not encounter the same explanation again. Reuse an existing visible plain description if possible. Avoid focus churn, live updates of an already described answer and equivalent text written through multiple product channels.
- Do not use timed muting, temporary removal of accessible information, per-reader detection or intervention in the browser's own reader or page-loading behavior. Handle repeated notifications, blur and a subsequent explicit Read with current state. Clear obsolete relations and restore the usual ordering and feedback on exit. Maintain the shared popup packages, disclosure, stale result and delivery boundaries. No new permission, extraction, transport, storage or host behavior.

### Prepare Read before moving focus

In the original paired Firefox comparison, a single plain warning preceded Read. The reader spoke that warning on focus and again on a description-change event after the new document loaded. A single text write before focus can still generate that later event.

Use the existing focus owner and replacement decision in `src/popup.mjs`. Limit the correction to the first owned Send-to-Read transition with a current grant and no surviving delivery or earlier receipt. Check the active document, keyboard owner and selection again. The document body may inherit focus when Send disappears. Preserve a new owner, a surviving selection and any deliberate scroll.

Prepare the same unfocused native Read button synchronously outside the document. Finish the plain warning, current permission reference and description before restoring that button at its exact sibling position, including any intervening hidden feedback element. Guarantee restoration on error. Keep its original trusted handler. Never detach a focused control, expose two Read actions or yield, measure or move focus while the button is absent. After restoration, use the existing single focus transfer and scroll checks. Repeated notifications and passive grants must not replay preparation. Keep permission loss, manual return, a subsequent explicit Read and all other packages on their existing paths.

Inspect the actual Firefox accessibility events and the complete recording before accepting this design. If Firefox reuses a cached accessible and still repeats the warning, keep acceptance open and review the next design separately.

## Match listing text to the document reading size

The first installed comparison showed a smaller employer and primary Send label than adjacent supporting copy in Chromium. The root already defines a reading size. Body defaults supplied by the browser can differ. Use a scoped rule on the listing surface to derive its base text size from the root, with the existing line height and system font. Preserve rem-based subordinate and heading styles and native text scaling. The shared stylesheet also serves other surfaces. Do not change global body or generic button defaults to address this difference.

Keep the existing single scroll owner. Do not enlarge the popup, truncate values, shrink explanations, add a fixed footer or reposition the user's selection to make a bigger label fit. No new extraction, permission or transport behavior. Check for changes in a real browser with an ordinary and a smaller inherited body size. Measure rendered text independently from viewport and zoom settings. Keep the original action and disclosure comparisons, including a complete painted focus outline and no unexpected submission.
