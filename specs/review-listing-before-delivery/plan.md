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
