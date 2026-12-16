# Plan · Identify the browser code license

[Specification](spec.md) · [Tasks](tasks.md) · [Verification](quickstart.md)

## Approach

Review the written package before implementation. Establish official bytes and inspect `README.md`, `src/icons/NOTICE.md`, `companion/src/icons/NOTICE.md`, package scripts, manifests and copied assets. Make a minimal root license and scope statement. Preserve the GNU example, existing browser permissions and package contents, third-party notices and separately held rights. Coordinate README integration with the separately owned contributor guide and verify links again on the assembled tree.

## Compatibility and verification

Use [quickstart](quickstart.md) in independent clean base and candidate trees. Compare the package archive member sets, file bytes, manifest semantics and permission sets, accounting for documented build transformations; inspect icons and copied assets against their sources. Run source and package tests and applicable Safari checks. Retain exact source and artifact identities and record unavailable platform prerequisites as incomplete. Independent reviewers assess the exact assembled candidate. Artifact-specific inventories and cross-repository distribution acceptance belong to the parent; source adoption alone does not establish redistribution rights or release readiness.

## Browser archive source record

Use the existing explicit member sets and transformations. Keep the two package documents outside the runtime source directories. Read the one root license and require its known LF text before creating any package. The SHA-256 of that text is `0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0`. Preserve the existing Companion source checks and Safari resource checks. Keep the tools usable with a source export and reproducible from separate checkout locations.

Use one documented format in the Python and PowerShell paths. Encode SOURCE.json as UTF-8 without a BOM and use LF. Its first format identifies the repository, target, AGPL-3.0-only for Kareero project code, the relative artwork notice, the builder and the SHA-256 of each relevant source input. Cover the working package script and any shared generation helper. Report one source mapping and delivered SHA-256 for each delivered file except the receipt itself, including LICENSE. Source input names are explicit repository-relative paths with forward slashes. Use a logical name for an external public key, with a fingerprint of its decoded public bytes. Never put a user path in the archive. Explain the source and delivery byte rules in the contributor guide, including where normalized LF form is used. Keep binary data exact.

Record the assembled script's ordered source inputs and the manifest's selected public identity. Bind the evidence to the bytes actually packaged. Reject missing or incorrect project text. Keep the normal builder invocation and generated payload unchanged. Verify the extra files in the staged Safari resources, the active archive pin and any available native build. Preserve historical qualification values at their original revisions.
