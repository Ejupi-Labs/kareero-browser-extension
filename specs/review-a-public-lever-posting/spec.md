# Review a public Lever posting in this tab

[User task](https://github.com/Ejupi-Labs/kareero-browser-extension/issues/27) · [Desktop](https://github.com/Ejupi-Labs/kareero-harness/issues/120) · [Shared contract](contracts/lever-posting.md)

## Read the listing I found

I am reading a public job on Lever. When I open Kareero I can see what reading will do. I choose **Read this listing**. I can recognize the job by its title and address before anything is shared. I can close the popup and keep browsing.

**Independent check.** Start on a controlled canonical job, a decorated URL, an application form and a different page. Opening performs no page read. Only a deliberate, eligible read on the exact detail page can show its title and complete original address. The unsupported states explain what to open. No native message, remote request or new permission is required to read.

## Keep the job in Kareero

I want to save this observation locally. In a paired browser I see that sending is separate from applying. I understand the effect on earlier desktop versions. I can allow local delivery, then deliberately send once. The result tells me whether to open Browser inbox, check an ambiguous outcome, update the desktop, or review the job already waiting. I can check the original receipt after closing the popup.

**Independent check.** Change the job during a slow compatibility answer, then try again with an incompatible host. The old receipt remains intact and no payload is sent. With a compatible host, lose the actual Send response. Verify Check after restart, one arrival and the original goal assignment.

## Requirements

- **FR-01.** Keep the [existing review and focus behavior](../review-listing-before-delivery/spec.md) and original Odoo example. Extend the earlier source restriction only for this reviewed public job and its [exact wire format](contracts/lever-posting.md). Keep preview-only builds read-only. Reuse current tab and native permissions. Leave both separate Chrome Companion surfaces unchanged.
- **FR-02.** Inspect only the active top document after an explicit Read. Require the exact full supported original address, one visible posting heading in the job header and a visible link to the same posting's application form. The job header is the single `.posting-header` block. It holds one `.posting-headline` with the heading, and the application link beside it. Never open the link, read an application, scrape fields or use a background request. Reject ambiguous, hidden or editable headings. An identity or content change removes eligibility until a fresh review.
- **FR-03.** Put the job title and actual destination first. Preserve the full address, posting ID and read time. Explain which fields were not captured. Never present an inferred employer. Render text literally. Pair local permission and recovery controls with the current observation. Avoid disclosing the title in status announcements. Show a short compatibility warning before Send and tell the person where to find the job afterwards.
- **FR-04.** After a deliberate permitted Send or Retry, require a matching content-free receiver answer before touching the previous delivery record or sending the observation. Keep the existing identity, freshness and final decision checks across every wait. Deny a stale response or unsupported pairing without guessing whether another send arrived. Preserve the original Check, explicit retry, timeout and single-slot behavior. No check, refresh, automatic return or permission grant may submit.
- **FR-05.** Preserve keyboard order, visible focus, the current result with its action and intentional later focus. Verify narrow and short popups, increased text and both themes. Retain the old supported-site behavior. No applicant data, application action, arbitrary origin permission or new network operation.
- **FR-06.** When a deliberate Firefox grant returns focus to Send for the current listing, keep the full local destination, no-application statement and any inbox upgrade warning beside the outlined action whenever they fit. Include the permission answer and listing identity when space allows. Preserve full readable details and accessible descriptions at larger sizes. Keep any later reading position or selection. Granting access must never send a job.

- **FR-07.** The Safari preview reads the same public Lever job through the shared popup, so its own page must say so. Before a read it names a public Lever job and the Odoo example and states that reading stays in the browser. The 1,000 character excerpt note accompanies an Odoo excerpt and is hidden for a Lever job, which has no captured description, as in the other toolbar builds. Safari stays preview-only. Verify both sources against the staged page with `node --test tests/safari/source.test.mjs`.

## Success measures

Only the exact reviewed job reaches the selected local inbox, once. The person can find it after reopening both products and linking it to one goal. A different listing with the same title cannot succeed on the first observation. Verify [the actual paired walkthrough](quickstart.md) separately from controlled source checks.
