# Plan · Identify the browser code license

[Specification](spec.md) · [Tasks](tasks.md) · [Verification](quickstart.md)

## Approach

Review the written package before implementation. Establish official bytes and inspect `README.md`, `src/icons/NOTICE.md`, `companion/src/icons/NOTICE.md`, package scripts, manifests and copied assets. Make a minimal root license and scope statement. Preserve the GNU example, existing browser permissions and package contents, third-party notices and separately held rights. Coordinate README integration with the separately owned contributor guide and verify links again on the assembled tree.

## Compatibility and verification

Use [quickstart](quickstart.md) in independent clean base and candidate trees. Compare the package archive member sets, file bytes, manifest semantics and permission sets, accounting for documented build transformations; inspect icons and copied assets against their sources. Run source and package tests and applicable Safari checks. Retain exact source and artifact identities and record unavailable platform prerequisites as incomplete. Independent reviewers assess the exact assembled candidate. Artifact-specific inventories and cross-repository distribution acceptance belong to the parent; source adoption alone does not establish redistribution rights or release readiness.
