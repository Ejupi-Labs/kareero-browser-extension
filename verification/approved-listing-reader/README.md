# Approved listing reader

This package provides Kareero Companion's approved-listing read for a designated Chrome profile. The toolbar opens a listing already approved in the installed Harness and can end that read session. A Chrome site-access prompt applies to the origin shown in the toolbar.

## Runner input

The carrier supplies the immutable Companion commit and expected package SHA-256. Extract the verification directory from the exact Git object with `git archive` so checkout line-ending settings cannot change any member. From that extracted directory run:

```sh
node --test tests/*.test.mjs
python3 -B -m unittest discover -s tests -p 'test_*.py'
python3 -B package.py "$RUNNER_TEMP/approved-listing-reader.zip" --expected-sha256 "$APPROVED_READER_SHA256"
```

In the authorized test or operational Chrome profile, the extracted package has the development extension ID `ecmebohahpppjkdmbelpjhgjajogncjk`. The two packages with that identity cannot coexist in one profile. The carrier uses a fresh test profile. The installed Harness pairs to that exact ID with its existing `browser-session pair` command and verifies it with `browser-session status`.

## Removal

End the current session from the toolbar. For this pairing, run `kareero-cli browser-session unpair ecmebohahpppjkdmbelpjhgjajogncjk` from the installed Harness and check `kareero-cli browser-session status`. Use Chrome's extension controls to remove the reader or its site grants.
