"""Run closed checks without starting the browser or printing its environment."""

import io
from pathlib import Path
import sys
import unittest

import subjects


def controls(root):
    here = Path(__file__).resolve().parent
    listing = unittest.defaultTestLoader.discover(str(here), "test_*.py")
    results = unittest.TextTestRunner(stream=io.StringIO()).run(listing)
    failure = []
    for case, _ in results.errors + results.failures:
        method = case.id().split(".")[-1]
        if method.isidentifier() and method.startswith("test_") and len(method) < 100:
            failure.append(method)
    print("Inert controls", results.testsRun, "failures", len(results.errors) + len(results.failures))
    if failure:
        print("Review these controls", *sorted(set(failure))[:6])
    if not results.wasSuccessful() or results.skipped or results.testsRun < 20:
        raise ValueError("incomplete toolbar controls")
    # Verify both archive builders on both exact trees before starting a display.
    import tempfile
    import review

    for revision in subjects.revisions():
        for package in review.CASES:
            with tempfile.TemporaryDirectory() as work:
                print("Checking", revision, package, flush=True)
                review.snapshot(root, Path(work), revision, package, lambda _: None)


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2 or sys.argv[1] not in ("controls", "identity"):
            raise ValueError("invalid mode")
        source = Path.cwd()
        subjects.check(source)
        if sys.argv[1] == "controls":
            controls(source)
            subjects.check(source)
        print("Approved toolbar sources verified")
    except Exception:
        sys.exit("Toolbar check did not complete")
