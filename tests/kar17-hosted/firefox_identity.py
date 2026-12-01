"""Draft predicates only; caller must independently bind the owned process,
window, focused accessible, archive file identity and live popup ancestry.
No browser or filesystem actions are performed here.
"""
import hashlib
import io
import json
import re
import uuid
import zipfile

XPI_SHA256 = '15f7a5131f1739cea4f34e6ef9805f2e0f3b25b004ae385324daac7778b6108f'
EXTENSION_ID = 'listing-preview@kareero.org'
EXTENSION_NAME = 'Kareero Listing Preview'


def approved_xpi(raw):
    if type(raw) is not bytes or not 0 < len(raw) <= 131072 or hashlib.sha256(raw).hexdigest() != XPI_SHA256:
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if archive.namelist().count('manifest.json') != 1:
                return False
            manifest = json.loads(archive.read('manifest.json'))
        gecko = manifest['browser_specific_settings']['gecko']
        action = manifest['action']
        return (manifest['manifest_version'] == 3 and manifest['name'] == EXTENSION_NAME
                and gecko['id'] == EXTENSION_ID and gecko['strict_min_version'] == '153.0'
                and type(manifest['permissions']) is list and set(manifest['permissions']) == {'activeTab','scripting'}
                and action['default_popup'] == 'popup.html')
    except (ValueError, KeyError, TypeError, zipfile.BadZipFile, UnicodeError):
        return False


def qualified_card(name, extension_id, location, expected_path, internal_uuid, manifest_url):
    if (name != EXTENSION_NAME or extension_id != EXTENSION_ID or type(expected_path) is not str
            or re.fullmatch(r'/[A-Za-z0-9_./-]+\.xpi', expected_path) is None
            or '//' in expected_path or '/./' in expected_path or '/../' in expected_path
            or location != expected_path or type(internal_uuid) is not str):
        return False
    try:
        parsed = uuid.UUID(internal_uuid)
    except (ValueError, AttributeError):
        return False
    return str(parsed) == internal_uuid and manifest_url == 'moz-extension://' + internal_uuid + '/manifest.json'


def qualified_popup(internal_uuid, document_uri, showing, active_window, focused_read):
    try:
        valid_uuid = type(internal_uuid) is str and str(uuid.UUID(internal_uuid)) == internal_uuid
    except (ValueError, AttributeError):
        return False
    return (valid_uuid and document_uri == 'moz-extension://' + internal_uuid + '/popup.html'
            and showing is True and active_window is True and focused_read is True)
