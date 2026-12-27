# Describe the changed listing on return to Read

Extension 14 continues the focused action work in the delivery popup. A person leaving Help for Read after the page changes must be able to tell why the previous preview disappeared. In the compact Chromium popup the warning survives on screen while Read has no description.

## One owner for feedback

For the supported Chromium delivery path, when the changed unsent document removes the currently focused Send and Read is its valid destination, keep the visible warning and its exact text. Associate it once with Read before the automatic focus handoff. Keep the association on ordinary focus movement to Help and back while the same warning remains current. Render no second warning or simultaneous live announcement of the same handoff. Do not alter the wording, layout or focus policy. Keep normal live feedback for unrelated changes. Clear the association when the state changes, including on an explicit fresh Read, and restore the usual current feedback behavior.

Use the existing presentation and description functions. Limit any state to the current popup and warning. Recheck ownership using existing rules. A hidden or unfocused popup, a deliberate change of destination, prior receipt, retained send result or ordinary stale preview cannot acquire a new handoff on this route. Preserve the Firefox permission and warning treatment and the local preview without delivery. No new read, retry, activation, persisted state, request, permission, delivery, network or native message follows from showing, describing or revisiting the warning.

## Verification

- Check source and packaged behavior for Chromium on handoff, Help and return, repeated rendering and explicit fresh Read. Assert the exact current visible description and the single feedback channel in each state.
- Exercise ordinary live changes, ownership loss, previously recorded delivery and the existing Firefox and preview-only paths. Preserve the current conservative treatment of unrecognized key releases. No extra scroll or focus may follow those events.
- Inspect the running compact popup before and after the change. Review the warning, focus, description, independent physical key edges and logical key names separately. A physical release does not establish a named release. Keep missing or refused observations distinct from confirmed results. Check speech separately. Stop before any permission or delivery.
- Keep independent implementation and visual review on the exact candidate. Retain the earlier evidence and all outstanding acceptance checks.
