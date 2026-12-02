"""Passive observations of the installed extension in Firefox's own browser chrome."""
import firefox_identity

NAME = firefox_identity.EXTENSION_NAME
WIDGET = 'listing-preview_kareero_org-browser-action'
BUTTON = 'listing-preview_kareero_org-BAP'
MENU = 'Open menu for ' + NAME
SITE_MESSAGES = {
    'Permission needed to read and change data': 'PERMISSION_NEEDED',
    'Run for this visit only': 'RUN_THIS_VISIT',
    'Can read and change data for this visit': 'TEMPORARY_ACCESS',
    'Can always read and change data on this site': 'SITE_ACCESS',
    'Can’t read and change data on this site': 'NO_ACCESS',
    'Open extension': 'OPEN_EXTENSION',
    'Run extension': 'RUN_EXTENSION',
}
COUNTS = ('NONE', 'ONE', 'MULTIPLE')
ROLES = ('PUSH_BUTTON', 'PUSH_BUTTON_MENU', 'MENU_ITEM', 'TOGGLE_BUTTON', 'LABEL', 'OTHER')
NAMES = ('UNAVAILABLE', 'EMPTY', 'TITLE', 'TITLE_AND_SITE_MESSAGE', 'OTHER')
FIELDS = ('widget', 'action', 'namedControl', 'showingTitle', 'showingTitleLabel', 'showingManagement', 'markedManagement')
INSTALL = {'view':'ABOUT_SUPPORT', 'before':'ABSENT', 'after':'ACTIVE_MATCH', 'popupOrigin':'PROFILE_MAPPING_ONLY'}


def count(items):
    return COUNTS[min(2, len(items))]


def surface(driver, root, excluded=None):
    """Count only subject-specific identities. Ignore any document and nested excluded panel."""
    found = {key: [] for key in FIELDS}
    details = []
    statuses = set()
    widget_nodes = set()
    for node in driver.panel_walk(root, excluded=excluded):
        attrs = node.get_attributes()
        if type(attrs) is not dict:
            raise ValueError('attributes')
        classes = (attrs.get('class') or '').split()
        marker = attrs.get('id')
        raw_name = node.get_name()
        # Only known literal names ever leave this function.
        if raw_name is not None and type(raw_name) is not str:
            raise ValueError('name')
        name = ' '.join(raw_name.split()) if raw_name is not None and len(raw_name) <= 512 else None
        site = next((status for text, status in SITE_MESSAGES.items()
                     if name == NAME + ' ' + text), None)
        name_kind = ('TITLE_AND_SITE_MESSAGE' if site else 'TITLE' if name == NAME
                     else 'UNAVAILABLE' if raw_name is None else 'EMPTY' if name == '' else 'OTHER')
        ax_role = node.get_role()
        role = next((key for key in ROLES[:-1] if ax_role == getattr(driver.ax.Role, key, None)), 'OTHER')
        if marker == WIDGET:
            found['widget'].append(node)
        has_action_classes = {'unified-extensions-item-action-button', 'webextension-browser-action'}.issubset(classes)
        is_management = 'unified-extensions-item-menu-button' in classes
        # The widget ancestor must actually lie within this surface.
        in_widget = marker == WIDGET or (node != root and node.get_parent() in widget_nodes)
        if in_widget:
            widget_nodes.add(node)
        if (marker == BUTTON or (in_widget and has_action_classes)) and not is_management:
            found['action'].append(node)
            state = node.get_state_set()
            details.append({'role':role, 'name':name_kind, 'id':marker == BUTTON,
                            'classes':has_action_classes, 'showing':driver.shown(node),
                            'enabled':state.contains(driver.ax.StateType.ENABLED),
                            'sensitive':state.contains(driver.ax.StateType.SENSITIVE),
                            'focused':state.contains(driver.ax.StateType.FOCUSED)})
            if site and driver.shown(node):
                statuses.add(site)
        if role in ROLES[:4] and name_kind in ('TITLE','TITLE_AND_SITE_MESSAGE') and driver.shown(node):
            found['namedControl'].append(node)
        if name == NAME and driver.shown(node):
            found['showingTitle'].append(node)
            if role == 'LABEL' or 'unified-extensions-item-name' in classes:
                found['showingTitleLabel'].append(node)
        if name == MENU and driver.shown(node):
            found['showingManagement'].append(node)
            if is_management and role in ROLES[:4]:
                found['markedManagement'].append(node)
        if in_widget and name in SITE_MESSAGES and driver.shown(node):
            statuses.add(SITE_MESSAGES[name])
    result = {key:count(nodes) for key,nodes in found.items()}
    result['site'] = sorted(statuses)
    if len(details) == 1:
        result['actionDetail'] = details[0]
    return result


def valid_surface(data):
    if type(data) is not dict or any(data.get(key) not in COUNTS for key in FIELDS):
        return False
    if (COUNTS.index(data['showingTitleLabel']) > COUNTS.index(data['showingTitle'])
            or COUNTS.index(data['markedManagement']) > COUNTS.index(data['showingManagement'])):
        return False
    keys = {*FIELDS, 'site'}
    if data['action'] == 'ONE':
        keys.add('actionDetail')
        detail = data.get('actionDetail')
        flags = ('id','classes','showing','enabled','sensitive','focused')
        if (type(detail) is not dict or set(detail) != {'role','name',*flags}
                or detail['role'] not in ROLES or detail['name'] not in NAMES
                or any(type(detail[key]) is not bool for key in flags)
                or not (detail['id'] or (detail['classes'] and data['widget'] != 'NONE'))):
            return False
        if detail['showing'] and detail['name'] == 'TITLE' and data['showingTitle'] == 'NONE':
            return False
        if (detail['showing'] and detail['role'] in ROLES[:4] and detail['name'] in ('TITLE','TITLE_AND_SITE_MESSAGE')
                and data['namedControl'] == 'NONE'):
            return False
    sites = data['site'] if 'site' in data else None
    return (set(data) == keys and type(sites) is list and len(sites) <= len(SITE_MESSAGES)
            and all(type(site) is str and site in SITE_MESSAGES.values() for site in sites)
            and sites == sorted(set(sites))
            and (not sites or data['widget'] != 'NONE' or data['action'] != 'NONE'))


def valid_sample(value):
    return (type(value) is dict and set(value) == {'panel','toolbar'}
            and valid_surface(value['panel']) and (value['toolbar'] in ('NOT_FOUND','AMBIGUOUS')
                                                   or valid_surface(value['toolbar'])))


def driver_readback(value):
    """Closed projection, shared by both process boundaries; no unreviewed content or actions."""
    fields = {'outcome':'PANEL_INSPECTED','stage':'PANEL_INSPECTION','inputVariant':'INSPECTION',
              'packageChannel':'ABOUT_DEBUGGING_TEMPORARY_XPI', 'installEvidence':INSTALL,
              'pointerProgress':'EXTENSIONS_CLICK_RETURNED','return':'ESCAPE_TO_SAME_LISTING'}
    if type(value) is not dict or set(value) != {*fields,'sample','pointerGateDiagnostic'}:
        return None
    gate = value['pointerGateDiagnostic']
    if (any(value[key] != expected for key,expected in fields.items()) or not valid_sample(value['sample'])
            or type(gate) is not dict or set(gate) != {'phase','box','point','mask','topology','xres','reason'}
            or any(gate[key] != expected for key,expected in
                   {'phase':'READY','box':'CONTAINED','mask':'CLEAR','xres':'OWNED','reason':'PREMOVE_PASSED'}.items())
            or gate['point'] not in ('ELSEWHERE','AT_TARGET')
            or gate['topology'] not in ('CLIENT_LEAF','CLIENT_WITH_DEEPER_LEAF')):
        return None
    return value.copy()
