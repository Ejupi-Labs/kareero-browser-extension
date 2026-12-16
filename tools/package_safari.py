#!/usr/bin/env python3
"""Stage Safari Read/Preview, generate its macOS project, or inspect a built .app."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

if __package__ in (None, ""):
    from package_source import license_bytes, mapped_member, normalize_lf, sha256, source_record
else:
    from .package_source import license_bytes, mapped_member, normalize_lf, sha256, source_record

ROOT = Path(__file__).resolve().parents[1]
APP = "Kareero Listing Preview"
APP_ID = "com.ejupilabs.kareero.listingpreview"
EXT_ID = APP_ID + ".Extension"
SHARED = ("popup.css", "popup.mjs", "listing.mjs", "icons/kareero-16.png", "icons/kareero-32.png",
          "icons/kareero-48.png", "icons/NOTICE.md")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def source_members():
    result = {name: ROOT / "src" / name for name in SHARED}
    result.update({name: ROOT / "safari" / name for name in ("manifest.json", "popup.html")})
    return result


def source_bytes(path):
    require(path.is_file() and not path.is_symlink(), "Missing or linked extension source.")
    data = path.read_bytes()
    # Windows commonly checks text out with CRLF. Package the repository's LF form everywhere.
    return data if path.suffix == ".png" else normalize_lf(data)


def resource_bytes():
    members = {}
    evidence = {}
    for name, source in source_members().items():
        members[name] = source_bytes(source)
        kind = "raw" if source.suffix == ".png" else "lf"
        evidence[name] = mapped_member(source.relative_to(ROOT).as_posix(), members[name], kind)
    members["LICENSE"] = license_bytes(ROOT)
    evidence["LICENSE"] = mapped_member("LICENSE", members["LICENSE"], "lf")
    members["SOURCE.json"] = source_record(ROOT, "safari", "tools/package_safari.py", evidence)
    return members


def pins():
    return {name: sha256(data) for name, data in resource_bytes().items()}


def fresh(path):
    if path.exists() or path.is_symlink():
        raise ValueError("Choose a new output directory.")
    path.mkdir(parents=True, mode=0o700)


def stage(path):
    members = resource_bytes()
    fresh(path)
    for name, data in members.items():
        dest = path / name
        dest.parent.mkdir(exist_ok=True)
        with dest.open("xb") as file:
            file.write(data)
    return resource_check(path, exact=True, expected={name: sha256(data) for name, data in members.items()})


def archive_resources(path):
    if path.exists() or path.is_symlink():
        raise ValueError("Choose a new resources archive.")
    members = resource_bytes()
    expected = {name: sha256(data) for name, data in members.items()}
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".safari-resources-", dir=path.parent) as tmp:
        staged = Path(tmp) / "extension.zip"
        with zipfile.ZipFile(staged, "x") as archive:
            for name, data in sorted(members.items()):
                member = zipfile.ZipInfo(name, (2000, 1, 1, 0, 0, 0))
                member.create_system = 3
                member.external_attr = 0o100644 << 16
                archive.writestr(member, data)
        with zipfile.ZipFile(staged) as check:
            require(sorted(check.namelist()) == sorted(expected)
                    and all(hashlib.sha256(check.read(k)).hexdigest() == v for k, v in expected.items()),
                    "Incomplete Safari resources archive.")
        os.link(staged, path)
    return {"path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "bytes": path.stat().st_size, "resources": expected, "channel": "web resources only"}


def resource_check(directory, exact, expected=None):
    if expected is None:
        expected = pins()
    found = set()
    for path in directory.rglob("*"):
        require(not path.is_symlink(), "Unexpected linked Safari resource.")
        if path.is_file():
            found.add(path.relative_to(directory).as_posix())
    require(set(expected) <= found, "Required Safari resources are missing.")
    if exact:
        require(set(expected) == found, "Unexpected staged resource.")
    else:
        for name in found - expected.keys():
            localized_info = re.fullmatch(r"[A-Za-z0-9_-]+\.lproj/InfoPlist\.strings", name)
            require(name in ("Assets.car", "InfoPlist.loctable") or localized_info,
                    "Unexpected native bundle resource in the extension.")
    for name, value in expected.items():
        require(hashlib.sha256((directory / name).read_bytes()).hexdigest() == value,
                "Packaged Safari resources differ from the approved sources.")
    manifest = json.loads((directory / "manifest.json").read_bytes())
    require(set(manifest) == {"manifest_version", "name", "version", "description", "permissions", "action", "icons"}
            and manifest["manifest_version"] == 3 and sorted(manifest["permissions"]) == ["activeTab", "scripting"]
            and manifest["action"]["default_popup"] == "popup.html", "Unexpected Safari permissions or entry.")
    return expected


def output(args):
    return subprocess.check_output(args, text=True, timeout=120).strip()


def apple_worker():
    require(sys.platform == "darwin" and platform.machine() == "arm64", "A native Apple Silicon Mac with Xcode is required.")
    require(all(shutil.which(x) for x in ("xcrun", "xcodebuild", "lipo", "codesign")), "Xcode tools are unavailable.")


def executable(info, root):
    name = info.get("CFBundleExecutable", "")
    require(isinstance(name, str) and name not in ("", ".", "..") and "/" not in name, "Invalid native executable name.")
    file = root / "MacOS" / name
    require(file.is_file() and not file.is_symlink() and (sys.platform != "darwin" or os.access(file, os.X_OK)), "Native executable missing.")
    return file


def bundle_identity(app):
    require(app.is_dir() and app.suffix == ".app" and not app.is_symlink(), "Select the containing .app.")
    root = app / "Contents"
    require(root.is_dir() and not root.is_symlink() and (root / "PlugIns").is_dir()
            and not (root / "PlugIns").is_symlink(), "Missing or linked app bundle directory.")
    info = plistlib.loads((root / "Info.plist").read_bytes())
    require(info.get("CFBundleIdentifier") == APP_ID and info.get("CFBundlePackageType") == "APPL",
            "Wrong Safari containing app.")
    extensions = list((root / "PlugIns").glob("*.appex"))
    require(len(extensions) == 1 and not extensions[0].is_symlink(), "Expected one embedded Apple extension.")
    nested = extensions[0] / "Contents"
    require(nested.is_dir() and not nested.is_symlink() and (nested / "Resources").is_dir()
            and not (nested / "Resources").is_symlink(), "Missing or linked embedded bundle directory.")
    info_ext = plistlib.loads((nested / "Info.plist").read_bytes())
    require(info_ext.get("CFBundleIdentifier") == EXT_ID and info_ext.get("CFBundlePackageType") == "XPC!"
            and info_ext.get("NSExtension", {}).get("NSExtensionPointIdentifier") == "com.apple.Safari.web-extension"
            and info_ext["NSExtension"].get("NSExtensionPrincipalClass", "").endswith(".SafariWebExtensionHandler"),
            "The embedded bundle is not the expected Safari web extension.")
    resource_check(nested / "Resources", exact=False)
    return extensions[0], [executable(info, root), executable(info_ext, nested)]


def inspect(app, signed):
    apple_worker()
    extension, files = bundle_identity(app)
    for file in files:
        require("arm64" in output(["lipo", "-archs", file]).split(), "Missing ARM64 native code.")
    receipt = {"containingApp": APP_ID, "extension": EXT_ID, "nativeARM64": True, "resources": pins(),
               "signature": "unchecked", "safariEnablement": "unmeasured", "actualRead": "unmeasured"}
    if signed:
        teams = set()
        for bundle, ident in ((app, APP_ID), (extension, EXT_ID)):
            subprocess.run(["codesign", "--verify", "--strict", bundle], check=True, timeout=120)
            report = subprocess.run(["codesign", "-d", "--verbose=4", bundle], check=True, capture_output=True,
                                    text=True, timeout=120).stderr.splitlines()
            team = [r.removeprefix("TeamIdentifier=") for r in report if r.startswith("TeamIdentifier=")]
            require("Identifier=" + ident in report and len(team) == 1 and re.fullmatch(r"[A-Z0-9]{10}", team[0])
                    and "Signature=adhoc" not in report, "A matching non-ad-hoc team signature is required.")
            teams.add(team[0])
        require(len(teams) == 1, "The signed app and extension belong to different teams.")
        receipt.update(signature="matching signed team", signingTeam=next(iter(teams)),
                       distributionEligibility="notarization or App Store delivery unmeasured")
    return receipt


def settings_for_target(xcode, target):
    rows = json.loads(output(xcode + ["-target", target, "-showBuildSettings", "-json"]))
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows),
            "Xcode did not report target settings as a list.")
    matches = [row["buildSettings"] for row in rows
               if row.get("target") == target and row.get("buildSettings", {}).get("TARGET_NAME") == target]
    if len(matches) != 1:
        print(json.dumps({"requestedTarget": public_name(target),
                          "reportedTargets": [public_name(row.get("target")) for row in rows]}),
              file=sys.stderr, flush=True)
        raise ValueError("Xcode did not report unique settings for the requested target.")
    return matches[0]


def public_name(value):
    # Only public, generated names and identifiers belong in the hosted receipt.
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9._ ()+-]{1,128}", value) else "<unavailable>"


def macos_products(project, xcode):
    inventory = json.loads(output(["xcodebuild", "-project", str(project), "-list", "-json"]))["project"]
    names = inventory["targets"]
    require(isinstance(names, list) and names and len(names) == len(set(names)),
            "Xcode did not list distinct project targets.")
    print(json.dumps({"targets": [public_name(name) for name in names],
                      "schemes": [public_name(name) for name in inventory.get("schemes", [])]}),
          file=sys.stderr, flush=True)
    by_type = {}
    for name in names:
        settings = settings_for_target(xcode, name)
        selected = {key: public_name(settings.get(key)) for key in
                    ("TARGET_NAME", "PRODUCT_TYPE", "PLATFORM_NAME", "WRAPPER_EXTENSION", "PRODUCT_BUNDLE_IDENTIFIER")}
        print(json.dumps({"generatedTarget": selected}), file=sys.stderr, flush=True)
        if settings.get("PLATFORM_NAME") == "macosx":
            by_type.setdefault(settings.get("PRODUCT_TYPE"), []).append(name)
    apps = by_type.get("com.apple.product-type.application", [])
    extensions = by_type.get("com.apple.product-type.app-extension", [])
    require(len(apps) == len(extensions) == 1, "Expected a unique macOS application and app-extension target.")
    return apps[0], extensions[0]


def effective_product(xcode, target, suffix, product_type, identifier):
    settings = settings_for_target(xcode, target)
    name = settings.get("FULL_PRODUCT_NAME")
    require(settings.get("PLATFORM_NAME") == "macosx" and settings.get("PRODUCT_TYPE") == product_type
            and settings.get("WRAPPER_EXTENSION") == suffix and settings.get("PRODUCT_BUNDLE_IDENTIFIER") == identifier
            and isinstance(name, str) and Path(name).name == name and Path(name).suffix == "." + suffix,
            "The effective native product, platform or bundle identifier differs from the reviewed target.")
    return name


def build(dest):
    apple_worker()
    fresh(dest)
    source = dest / "ExtensionResources"
    stage(source)
    project_root = dest / "Project"
    project_root.mkdir(mode=0o700)
    command = ["xcrun", "safari-web-extension-packager", str(source), "--macos-only", "--swift",
               "--project-location", str(project_root), "--app-name", APP, "--bundle-identifier", APP_ID,
               "--copy-resources", "--no-open", "--no-prompt"]
    subprocess.run(command, check=True, timeout=180)
    projects = list(project_root.rglob("*.xcodeproj"))
    handlers = list(project_root.rglob("SafariWebExtensionHandler.swift"))
    require(len(projects) == 1 and len(handlers) == 1, "Generated project or Apple extension handler is ambiguous.")
    shutil.copyfile(ROOT / "safari/PreviewRequestHandler.swift", handlers[0])
    project = projects[0]
    xcode = ["xcodebuild", "-project", str(project), "-configuration", "Release", "-sdk", "macosx"]
    app_target, extension_target = macos_products(project, xcode)
    products = dest / "Products"
    # Xcode evaluates the wrapper suffix in each target's scope, including the embedded dependency.
    build_command = xcode + ["CODE_SIGNING_ALLOWED=NO", "CODE_SIGNING_REQUIRED=NO", "ARCHS=arm64",
                             "ONLY_ACTIVE_ARCH=NO", "CONFIGURATION_BUILD_DIR=" + str(products),
                             "KAREERO_BUNDLE_IDENTIFIER_app=" + APP_ID, "KAREERO_BUNDLE_IDENTIFIER_appex=" + EXT_ID,
                             "PRODUCT_BUNDLE_IDENTIFIER=$(KAREERO_BUNDLE_IDENTIFIER_$(WRAPPER_EXTENSION))"]
    app_name = effective_product(build_command, app_target, "app", "com.apple.product-type.application", APP_ID)
    extension_name = effective_product(build_command, extension_target, "appex", "com.apple.product-type.app-extension", EXT_ID)
    subprocess.run(build_command + ["-target", app_target, "build"], check=True, timeout=900)
    app = products / app_name
    require(list(products.glob("*.app")) == [app], "Native build did not produce the selected unique containing app.")
    require((app / "Contents" / "PlugIns" / extension_name).is_dir(),
            "The embedded product does not match the selected extension target.")
    return {"build": inspect(app, False), "project": str(project), "bundle": str(app),
            "xcode": output(["xcodebuild", "-version"]), "channel": "unsigned build verification"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    for mode in ("stage", "archive", "build", "inspect"):
        sub = modes.add_parser(mode)
        sub.add_argument("path", type=Path)
        if mode == "inspect":
            sub.add_argument("--signed", action="store_true", help="Require a verified matching non-ad-hoc team signature.")
    args = parser.parse_args()
    path = args.path.absolute()
    if args.action == "stage":
        receipt = {"resources": stage(path), "channel": "web resources only"}
    elif args.action == "archive":
        receipt = archive_resources(path)
    elif args.action == "build":
        receipt = build(path)
    else:
        receipt = inspect(path, args.signed)
    print(json.dumps(receipt, sort_keys=True, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
