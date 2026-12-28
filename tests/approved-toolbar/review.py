"""Verify the cases, run a new offline browser for each, and keep only known frames."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

import browser
import packages
import subjects
import recovery


FILES = Path(__file__).resolve().parent
CASES = ('light', 'dark')
CHECKPOINTS = ("identity", "prepare", "build", "verify-package", "scope", "display",
               "window-manager", "startup", "inventory", "closed", "publish")
CHECKPOINTS += recovery.STAGES + tuple(browser.FAILURE_STAGES)
CHECKPOINTS += ("account", "session-bus", "bus-child", "bus-address", "bus-ready",
                "display-account", "display-interfaces", "display-files", "display-ready")
SETUP = {
    31: "offline-namespace", 32: "private-name", 33: "private-root",
    34: "private-filesystems", 35: "display-devices", 36: "read-only-system",
    37: "browser-files", 38: "output-access", 39: "account-files", 40: "bus-identity",
    41: "scope-limits", 42: "change-root", 43: "retire-outer-root", 44: "account-transition",
}
CHECKPOINTS += tuple(SETUP.values())
CHECKPOINTS += ("accessibility-enable", "accessibility-address", "accessibility-display",
                "accessibility-registry", "accessibility-ready")
HASH = re.compile(r"[a-f0-9]{64}")


def require(ok):
    if not ok:
        raise ValueError("toolbar evidence unavailable")


def read(path, limit):
    details = path.lstat()
    require(stat.S_ISREG(details.st_mode) and details.st_nlink == 1 and 0 < details.st_size <= limit)
    with path.open("rb") as stream:
        raw = stream.read(limit + 1)
    require(len(raw) == details.st_size)
    return raw


def invoke(*args, deadline):
    subprocess.run(args, timeout=deadline, check=True, stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def fingerprint(root):
    require(root.resolve(strict=True) == root and root.is_dir())
    files = {}
    for path in root.rglob("*"):
        require(not path.is_symlink())
        if path.is_dir():
            require(path == root / "icons")
            continue
        files[path.relative_to(root).as_posix()] = sha256(read(path, packages.MAX_MEMBER)).hexdigest()
    return files


def snapshot(repo, outer, revision, package, change):
    destination = outer / "checkout"
    head = subjects.revisions()[revision]
    change("build")
    subjects.git(repo, "worktree", "add", "--detach", str(destination), head)
    try:
        require(subjects.git(destination, "rev-parse", "HEAD").decode().strip() == head)
        require(subjects.git(destination, "status", "--porcelain", "--ignored") == b"")
        change("verify-package")
        proofs = packages.prepare(destination, outer / "extension", "full", attachment=True)
        require(subjects.git(destination, "status", "--porcelain", "--ignored") == b"")
        replica = packages.prepare(destination, outer / "replica", "full", attachment=True)
        require(proofs == replica and fingerprint(outer / "extension") == fingerprint(outer / "replica"))
        require(subjects.git(destination, "status", "--porcelain", "--ignored") == b"")
        require(set(proofs) == {"archive", "manifest", "membership"}
                and all(HASH.fullmatch(value) for value in proofs.values()))
        return proofs
    finally:
        subjects.git(repo, "worktree", "remove", str(destination))


def failure_boundary(output, error):
    fallback = SETUP.get(error.returncode, "scope") if isinstance(error, subprocess.CalledProcessError) else "scope"
    try:
        raw = read(output / "status", 64)
        marker = raw.decode("ascii").removesuffix("\n")
        if marker in CHECKPOINTS and raw == (marker + "\n").encode() and fallback in ("scope", "account-transition"):
            return marker
    except (OSError, ValueError):
        pass
    return fallback


def run(repo, work, tools, package, revision, change):
    require(package in CASES and revision in subjects.revisions())
    proof = snapshot(repo, work, revision, package, change)
    output = work / "result"
    output.mkdir(mode=0o700)
    (work / "root").mkdir(mode=0o700)
    original = fingerprint(work / "extension")
    change("scope")
    try:
        invoke("/usr/bin/sudo", "-n", "/usr/bin/env", "-i", "PATH=/usr/bin:/bin", "LC_ALL=C",
               "/usr/bin/timeout", "--kill-after=5", "122", "/usr/bin/unshare", "--mount",
               "--propagation", "private", "--mount-proc", "--ipc", "--uts", "--pid", "--net",
               "--fork", "--kill-child", "--", "/usr/bin/bash", str(FILES / "scope.sh"),
               str(tools), str(FILES), str(work), package, revision, deadline=135)
    except Exception as error:
        change(failure_boundary(output, error))
        raise
    change("inventory")
    require((work / "root").is_dir() and not list((work / "root").iterdir()))
    report, verified = recovery.visit_output(output, package, revision, read)
    require(fingerprint(work / "extension") == original == fingerprint(work / "replica"))
    report.update(tree=subjects.TREES[subjects.revisions()[revision]], run=os.environ["GITHUB_RUN_ID"],
                      attempt=1, workflowSha=os.environ["GITHUB_WORKFLOW_SHA"], package="full",
                      popup=original["browser-session.html"], worker=original["browser-session.mjs"],
                      script=original["browser-session-popup.mjs"])
    report.update(proof)
    report["source"] = subjects.revisions()[revision]
    return report, verified


def inspect(revision, package):
    require(package in CASES and revision in subjects.revisions())
    repo = FILES.parents[1]
    require(repo == Path.cwd() and os.geteuid() >= 1000)
    base = Path(os.environ["RUNNER_TEMP"])
    require(base.is_absolute() and base.resolve(strict=True) == base)
    parts = base / "approved-toolbar"
    require(not parts.exists() and not parts.is_symlink())
    os.umask(0o077)
    stage = "identity"

    def change(value):
        nonlocal stage
        require(value in CHECKPOINTS)
        stage = value

    try:
        subjects.check(repo)
        change("prepare")
        with tempfile.TemporaryDirectory(dir=base) as empty:
            work = Path(empty)
            tools = work / "tools"
            subjects.chrome(base / "toolbar-browser.zip", tools)
            report, frames = run(repo, work, tools, package, revision, change)
            change("closed")
        require(not work.exists())
        subjects.check(repo)
        report["verifier"] = os.environ["GITHUB_SHA"]
        report["browser"] = subjects.CHROME_SHA256
        change("publish")
        parts.mkdir(mode=0o700)
        for name, content in frames.items():
            with (parts / name).open("xb") as target:
                target.write(content)
        body = json.dumps(report, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"
        with (parts / "summary.json").open("xb") as target:
            target.write(body)
        require({p.name for p in parts.iterdir()} == set(frames) | {"summary.json"})
        require(read(parts / "summary.json", 32768) == body)
        for name, content in frames.items():
            require(read(parts / name, 2097152) == content)
        print("Verified toolbar frames", revision, package, report["failure"] or report["stages"][-1], sha256(body).hexdigest())
    except Exception:
        print("Toolbar stopped at", stage)
        return 1
    return 0


if __name__ == "__main__":
    try:
        sys.exit(inspect(*sys.argv[1:]))
    except Exception:
        sys.exit("Unexpected toolbar inputs")
