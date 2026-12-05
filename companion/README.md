# Approved listing reader

This package provides Kareero Companion's approved-listing read for a designated Chrome profile. The toolbar opens the page approved in the installed Harness. Use **Open approved page** for a reviewed listing or an official application form inspection. Results appear in Harness. End the session from the toolbar when needed. A Chrome site-access prompt applies to the origin shown in the toolbar.

## Build checks

Use the [normal package command](../README.md#kareero-companion). Run the same reader and package checks as CI from the repository root with Node.js, Python 3 and PowerShell 7. Use `python` on Windows if `python3` is unavailable.

```sh
node --test companion/tests/*.test.mjs
python3 -B -m unittest discover -s companion/tests -p 'test_*.py'
```

The development ID identifies one Companion installation per Chrome profile. The separately pinned qualification ZIP uses that same ID. In a runner, build from its exact Git object and compare the expected package SHA-256 before loading it into the test profile.

## Removal

End the current session from the toolbar. For this pairing, run `kareero-cli browser-session unpair ecmebohahpppjkdmbelpjhgjajogncjk` from the installed Harness and check `kareero-cli browser-session status`. Use Chrome's extension controls to remove the reader or its site grants.
