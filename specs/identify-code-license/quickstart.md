# Verify browser code terms

Use independent clean checkouts of the base and exact candidate, with Node, PowerShell 7, Python and applicable platform tooling. Record source SHAs, tool versions and each artifact digest. These are instructions for a candidate review, not evidence that it passed. In the candidate checkout run:

```sh
set -eu
umask 077
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
test -f LICENSE
git status --short
git rev-parse HEAD
git archive HEAD LICENSE README.md > "$work/source.tar"
tar -xOf "$work/source.tar" LICENSE > "$work/archive-license"
tar -xOf "$work/source.tar" README.md > "$work/archive-readme"
cmp LICENSE "$work/archive-license"
cmp README.md "$work/archive-readme"
curl -fsSL https://www.gnu.org/licenses/agpl-3.0.txt -o "$work/gnu-agpl.txt"
test "$(wc -c < "$work/gnu-agpl.txt")" -eq 34523
printf '%s  %s\n' '0d96a4ff68ad6d4b6f1f30f713b18d5184912ba8dd389f86aa7710db079abcb0' "$work/gnu-agpl.txt" | sha256sum -c -
cmp "$work/gnu-agpl.txt" "$work/archive-license"
node --test tests/*.test.mjs
node --test companion/tests/*.test.mjs
python3 -B -m unittest discover -s companion/tests -p 'test_*.py'
node --test tests/safari/source.test.mjs
python3 -B tests/safari/bundle_shape.py
python3 -B tools/package_safari.py archive "$work/safari-resources.zip"
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$work/default"
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$work/paired" -FirefoxDelivery
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$work/session" -BrowserSession
pwsh -NoProfile -File tools/package.ps1 -OutputDirectory "$work/companion" -Companion
find "$work" -type f -exec sha256sum {} +
# Inspect and retain the package artifacts before this shell exits.
```

Require a clean candidate, the digest and byte comparisons above, and the root README and license links to resolve. Run the same source, Companion and package checks on the independent base with its own fresh private output directory; the base may lack `LICENSE`, so record that expected difference without treating it as a candidate pass. Preserve needed artifacts and digests before each temporary directory is removed. Unpack each base and candidate archive into separate fresh directories and compare sorted member names, content bytes and parsed manifests, including permissions and optional permissions; explain documented deterministic build transformations. Verify runtime icons and copied assets against source and the extension and Companion notices. Compare unrelated notices with base. Inventory origins, notices and unresolved distribution obligations by component, distinguishing source, build-only, installed system and bundled material. Where eligible run the documented Safari build and compare its staged resources; mark unavailable Safari or other artifacts incomplete. Record evidence per criterion and candidate; reconcile README links again on the assembled tree.
