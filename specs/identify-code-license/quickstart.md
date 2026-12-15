# Verify browser code terms

Use independent clean checkouts of the base and exact candidate, with Node, PowerShell 7, Python and applicable platform tooling. Record source SHAs, tool versions and each artifact digest. These are instructions for a future implementation, not evidence that it passed.

In each checkout run:

```sh
git status --short
git rev-parse HEAD
git archive HEAD | tar -tf - | sort
curl -fsSL https://www.gnu.org/licenses/agpl-3.0.txt -o /tmp/kareero-agpl-reference.txt
wc -c /tmp/kareero-agpl-reference.txt
sha256sum /tmp/kareero-agpl-reference.txt
if test -f LICENSE; then sha256sum LICENSE; cmp /tmp/kareero-agpl-reference.txt LICENSE; else printf "No root LICENSE in this checkout\n"; fi
node --test tests/*.test.mjs
out="$(mktemp -d)"
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$out/default"
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$out/paired" -FirefoxDelivery
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$out/session" -BrowserSession
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$out/companion" -Companion
find "$out" -type f -exec sha256sum {} +
```

The base may lack `LICENSE`: run the license comparison on the candidate and record that expected baseline difference. Require the candidate reference size and digest in SC-001 and `cmp` success. Check root README and license links in the candidate. Unpack each base and candidate archive into separate fresh directories and compare sorted member names, content bytes and parsed manifests, including permissions and optional permissions; explain documented deterministic build transformations. Verify runtime icons and copied assets against source and the extension and Companion notices. Compare unrelated notices with base. Inventory origins, notices and unresolved distribution obligations by component, distinguishing source, build-only, installed system and bundled material. Run `node --test tests/safari/source.test.mjs` and `python3 -B tests/safari/bundle_shape.py`; where eligible run the documented Safari build and compare its staged resources. Mark unavailable Safari or other artifacts incomplete. Record evidence per criterion and candidate; reconcile README links again on the assembled tree.
