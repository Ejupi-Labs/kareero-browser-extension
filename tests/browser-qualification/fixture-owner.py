#!/usr/bin/env python3
"""Draft owned stock-fixture lifecycle for the reviewed hosted controller.

This module intentionally has no CLI. A caller must first bind the reviewed
source, fresh host, Docker engine and isolated browser scope. It must treat a
timeout or mismatched inventory as unknown and preserve its first failure.
"""
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import resource
import secrets
import shutil
import signal
import stat
import subprocess
import tempfile
import time

BASE = Path(__file__).resolve().parent
ASSETS = {
    'fixture.compose.yml': '24b61f6e3caa3822396b98bbbf1f8ef103a5a54b75b0663075d6b4e3e55f0bfb',
    'fixture-gateway.conf': 'e1ebe3486349bb8b14272e56b9cc0a918d1e042ddb03dbeb0acf4451fc0a3b15',
    'fixture-bootstrap.sql': '7fab5f1d54574129ea4cca174c2ab11b174c74e913e57de27a1c790eeb600ff2',
    'fixture-seed.py': '2f3bba3762795bfb22b02dc1eba8a516ec298a26357f7ed0364129e48d77bfd3',
    'fixture-config.py': '69323d8fe07d4e1fb5e4c0640e3636a6ed72a94ef5790bed3884c448c77b1f5c',
}
IMAGES = {
    'db': 'docker.io/library/postgres@sha256:a5891b08b971e6763d167887261f5586089a91ca57443437ba73cfbf72ac7776',
    'app': 'docker.io/library/odoo@sha256:f8b1ed5936de5b71c3be7a244fcd179ad1b9baae2b3054e76c2272607645124b',
    'gateway': 'docker.io/library/nginx@sha256:4bd7abff67b3541b9f2ff905196b1f29d204c167c238af6f05f49f2fb061788f',
}
CONFIG_IDS = {
    'db': 'sha256:7c95c8328f1eee2ceb332c907cdb390e0375ed12fe12d35d64a3a3a124bcec66',
    'app': 'sha256:03a72c54e4a10f3878890b6efceb57675525f46f584b84f85737b63e7825c08c',
    'gateway': 'sha256:1d470c503b923f348600398423c1cd4b0bb0681cc53336ad286704e8df448f82',
}
TOKEN = re.compile(r'[0-9a-f]{32}\Z')
NONSECRET_BIND_MODES = {'fixture.compose.yml': 0o600, 'fixture-gateway.conf': 0o644,
                        'fixture-bootstrap.sql': 0o644}
APP_ROLE_SQL = ("SELECT current_user,current_database(),r.rolsuper,r.rolcreatedb,r.rolcreaterole,"
                "d.datdba=r.oid FROM pg_roles r JOIN pg_database d ON d.datname=current_database() "
                "WHERE r.rolname=current_user")
APP_ROLE_COMMAND = ('PGPASSWORD="$(cat /run/secrets/app_password)" '
                    'PGOPTIONS="-c default_transaction_read_only=on" '
                    'exec psql -h 127.0.0.1 -U listing_fixture_app -d listing_fixture -Atc "' + APP_ROLE_SQL + '"')
SQL_READ_COMMAND = "id -u; sha256sum /docker-entrypoint-initdb.d/10-listing-fixture.sql | cut -d ' ' -f1"


class FixtureUnavailable(Exception):
    def __init__(self, stage, *, unknown=False):
        super().__init__(stage)
        self.stage, self.unknown = stage, unknown


def checked_assets():
    output = {}
    for leaf, expected in ASSETS.items():
        item = BASE / leaf
        data = item.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise FixtureUnavailable('FIXTURE_SOURCE_MISMATCH')
        output[leaf] = data
    return output


def validate_image(data, ref, config_id):
    digest = ref.rsplit('@', 1)[1]
    aliases = {ref, ref.removeprefix('docker.io/'), ref.removeprefix('docker.io/library/')}
    descriptor = data[0].get('Descriptor') or {} if len(data) == 1 else {}
    if not (len(data) == 1 and data[0].get('Os') == 'linux'
            and data[0].get('Architecture') == 'arm64'
            and bool(aliases.intersection(data[0].get('RepoDigests') or []))):
        return None
    if descriptor:
        return 'descriptor' if (descriptor.get('digest') == digest
                and descriptor.get('mediaType') == 'application/vnd.oci.image.manifest.v1+json'
                and type(descriptor.get('size')) is int and descriptor['size'] > 0) else None
    return 'legacy' if data[0].get('Id') == config_id else None


def validate_gateway(data, project):
    if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
        return False
    item = data[0]
    config = item.get('Config') or {}
    if not isinstance(config, dict):
        return False
    labels = config.get('Labels') or {}
    net_settings = item.get('NetworkSettings') or {}
    host = item.get('HostConfig') or {}
    state = item.get('State') or {}
    if not all(isinstance(value, dict) for value in (labels, net_settings, host, state)):
        return False
    ports = net_settings.get('Ports')
    bindings = host.get('PortBindings')
    ports = {} if ports is None else ports
    bindings = {} if bindings is None else bindings
    return (labels.get('com.docker.compose.project') == project
            and labels.get('com.docker.compose.service') == 'gateway'
            and config.get('Image') == IMAGES['gateway']
            and state.get('Running') is True
            and host.get('Privileged') is False and host.get('PublishAllPorts') is False
            and isinstance(bindings, dict) and not bindings
            and isinstance(ports, dict) and not any(ports.values()))


def gateway_endpoint(gateway, network, project):
    """Join the exact gateway's inspected ingress attachment and network member."""
    if not validate_gateway([gateway], project):
        raise FixtureUnavailable('FIXTURE_GATEWAY_MISMATCH')
    if not isinstance(network, dict):
        raise FixtureUnavailable('FIXTURE_GATEWAY_ENDPOINT_MISMATCH')
    identifier = gateway.get('Id') or ''
    net_id, name = network.get('Id') or '', network.get('Name')
    labels = network.get('Labels') or {}
    if not (isinstance(identifier, str) and isinstance(net_id, str)
            and re.fullmatch(r'[0-9a-f]{64}', identifier) and re.fullmatch(r'[0-9a-f]{64}', net_id)
            and name == project + '_ingress' and network.get('Internal') is True
            and network.get('Driver') == 'bridge' and network.get('EnableIPv6') is False
            and isinstance(labels, dict) and labels.get('com.docker.compose.project') == project):
        raise FixtureUnavailable('FIXTURE_GATEWAY_ENDPOINT_MISMATCH')
    members = network.get('Containers') or {}
    attachments = (gateway.get('NetworkSettings') or {}).get('Networks') or {}
    if not isinstance(members, dict) or not isinstance(attachments, dict) or set(members) != {identifier}:
        raise FixtureUnavailable('FIXTURE_GATEWAY_ENDPOINT_MISMATCH')
    attachment = attachments.get(name) or {}
    if not isinstance(members[identifier], dict) or not isinstance(attachment, dict):
        raise FixtureUnavailable('FIXTURE_GATEWAY_ENDPOINT_MISMATCH')
    member = members[identifier]
    endpoint = attachment.get('EndpointID') or ''
    if not (attachment.get('NetworkID') == net_id and isinstance(endpoint, str) and re.fullmatch(r'[0-9a-f]{64}', endpoint)
            and member.get('EndpointID') == endpoint and not member.get('IPv6Address')):
        raise FixtureUnavailable('FIXTURE_GATEWAY_ENDPOINT_MISMATCH')
    ipam = network.get('IPAM') or {}
    configs = ipam.get('Config') or [] if isinstance(ipam, dict) else []
    if not isinstance(configs, list) or len(configs) != 1 or not isinstance(configs[0], dict):
        raise FixtureUnavailable('FIXTURE_GATEWAY_ENDPOINT_MISMATCH')
    try:
        subnet = ipaddress.IPv4Network(configs[0]['Subnet'], strict=True)
        interface = ipaddress.IPv4Interface(member['IPv4Address'])
        router = ipaddress.IPv4Address(configs[0]['Gateway'])
        address = interface.ip
        permitted = tuple(ipaddress.IPv4Network(value) for value in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
        if not (any(subnet.subnet_of(block) for block in permitted) and interface.network == subnet
                and address not in (subnet.network_address, subnet.broadcast_address, router)
                and router in subnet and router not in (subnet.network_address, subnet.broadcast_address)
                and attachment.get('IPAddress') == str(address)
                and attachment.get('Gateway') in ('', str(router))
                and not attachment.get('GlobalIPv6Address') and not attachment.get('IPv6Gateway')
                and type(attachment.get('IPPrefixLen')) is int and attachment['IPPrefixLen'] == subnet.prefixlen):
            raise ValueError('address')
    except (KeyError, ValueError, TypeError):
        raise FixtureUnavailable('FIXTURE_GATEWAY_ENDPOINT_MISMATCH')
    default_bridge = 'br-' + net_id[:12]
    options = network.get('Options')
    options = {} if options is None else options
    if not isinstance(options, dict) or options.get('com.docker.network.bridge.name', default_bridge) != default_bridge:
        raise FixtureUnavailable('FIXTURE_GATEWAY_ENDPOINT_MISMATCH')
    return {'address': str(address), 'network': net_id, 'endpoint': endpoint,
            'bridge': default_bridge, 'subnet': str(subnet), 'router': str(router)}


def validate_host_route(endpoint, routes, links):
    if not (isinstance(routes, list) and len(routes) == 1 and isinstance(routes[0], dict)
            and isinstance(links, list) and len(links) == 1 and isinstance(links[0], dict)):
        return False
    route, link = routes[0], links[0]
    try:
        subnet = ipaddress.IPv4Network(endpoint['subnet'], strict=True)
        local = {(value.get('local'), value.get('prefixlen')) for value in link.get('addr_info', []) if value.get('family') == 'inet'}
        return (route.get('dst') in (endpoint['address'], endpoint['address'] + '/32')
                and route.get('dev') == endpoint['bridge'] and not route.get('gateway')
                and (route.get('prefsrc') or route.get('src')) == endpoint['router']
                and link.get('ifname') == endpoint['bridge'] and isinstance(link.get('flags'), list)
                and 'UP' in link['flags']
                and (link.get('linkinfo') or {}).get('info_kind') == 'bridge'
                and (endpoint['router'], subnet.prefixlen) in local)
    except (KeyError, ValueError, TypeError, AttributeError):
        return False


def container_image_matches(item, service, image_modes):
    desc = item.get('ImageManifestDescriptor') or {}
    mode = image_modes.get(service)
    descriptor_matches = (desc.get('digest') == IMAGES.get(service, '@').rsplit('@', 1)[1]
                          and desc.get('mediaType') == 'application/vnd.oci.image.manifest.v1+json'
                          and type(desc.get('size')) is int and desc['size'] > 0)
    return ((mode == 'descriptor' and descriptor_matches)
            or (mode == 'legacy' and item.get('Image') == CONFIG_IDS.get(service)
                and (not desc or descriptor_matches)))


def database_observation(items, project, image_modes):
    if not items:
        return {'state': 'NOT_OBSERVED'}
    if len(items) != 1 or not isinstance(items[0], dict):
        return {'state': 'UNKNOWN'}
    item = items[0]
    config = item.get('Config') or {}
    labels = config.get('Labels') or {}
    state = item.get('State') or {}
    identifier = item.get('Id') or ''
    if not (labels.get('com.docker.compose.project') == project
            and labels.get('com.docker.compose.service') == 'db'
            and config.get('Image') == IMAGES['db'] and re.fullmatch(r'[0-9a-f]{64}', identifier)
            and container_image_matches(item, 'db', image_modes)
            and (item.get('HostConfig') or {}).get('Privileged') is False):
        return {'state': 'UNKNOWN'}
    status, running = state.get('Status'), state.get('Running')
    valid = {'created': 'CREATED', 'running': 'RUNNING', 'exited': 'EXITED',
             'restarting': 'RESTARTING', 'paused': 'PAUSED', 'dead': 'DEAD'}
    if status not in valid or type(running) is not bool or running != (status in ('running', 'restarting', 'paused')):
        return {'state': 'UNKNOWN'}
    result = {'state': valid[status]}
    if status == 'exited':
        code = state.get('ExitCode')
        if type(code) is not int or not 0 <= code <= 255:
            return {'state': 'UNKNOWN'}
        result['exitCode'] = code
    health = (state.get('Health') or {}).get('Status')
    if health is not None:
        if health not in ('starting', 'healthy', 'unhealthy'):
            return {'state': 'UNKNOWN'}
        result['health'] = health.upper()
    return result


def allowed_mounts(scope, project, service):
    values = {
        'db': {('volume', project + '_database', '/var/lib/postgresql/data', True),
               ('bind', str(scope / 'fixture-bootstrap.sql'), '/docker-entrypoint-initdb.d/10-listing-fixture.sql', False),
               ('bind', str(scope / 'runtime' / 'app-password'), '/run/secrets/app_password', False),
               ('bind', str(scope / 'runtime' / 'bootstrap-password'), '/run/secrets/bootstrap_password', False)},
        'app': {('volume', project + '_odoo', '/var/lib/odoo', True),
                ('volume', project + '_addons', '/mnt/extra-addons', False),
                ('bind', str(scope / 'runtime' / 'odoo.conf'), '/etc/odoo/odoo.conf', False)},
        'gateway': {('bind', str(scope / 'fixture-gateway.conf'), '/etc/nginx/nginx.conf', False)},
    }
    return values.get(service, set())


def observed_mounts(item):
    mounts = item.get('Mounts') or []
    observed = {(m.get('Type'), m.get('Name') if m.get('Type') == 'volume' else m.get('Source'),
                 m.get('Destination'), m.get('RW')) for m in mounts}
    return observed if len(observed) == len(mounts) else None


def validate_container(item, project, image_modes):
    config = item.get('Config') or {}
    labels = config.get('Labels') or {}
    service = labels.get('com.docker.compose.service')
    identifier = item.get('Id') or ''
    actual_networks = set(((item.get('NetworkSettings') or {}).get('Networks') or {}).keys())
    wanted_networks = {project + '_backend'}
    if service == 'gateway':
        wanted_networks.add(project + '_ingress')
    ports = (item.get('NetworkSettings') or {}).get('Ports')
    host = item.get('HostConfig') or {}
    bindings = host.get('PortBindings')
    ports = {} if ports is None else ports
    bindings = {} if bindings is None else bindings
    valid = (service in IMAGES and labels.get('com.docker.compose.project') == project
             and re.fullmatch(r'[0-9a-f]{64}', identifier) is not None
             and config.get('Image') == IMAGES.get(service)
             and container_image_matches(item, service, image_modes)
             and (item.get('State') or {}).get('Running') is True
             and host.get('Privileged') is False and host.get('PublishAllPorts') is False
             and isinstance(bindings, dict) and not bindings and isinstance(ports, dict)
             and actual_networks == wanted_networks)
    if not valid:
        return None
    if service == 'gateway':
        if not validate_gateway([item], project):
            return None
    elif any(value for value in ports.values()):
        return None
    return service, identifier


class FixtureOwner:
    def __init__(self, parent):
        self.assets = checked_assets()
        self.docker = shutil.which('docker')
        if not self.docker:
            raise FixtureUnavailable('DOCKER_UNAVAILABLE')
        parent = Path(parent).resolve(strict=True)
        entry = parent.stat()
        if not stat.S_ISDIR(entry.st_mode) or entry.st_uid != os.geteuid():
            raise FixtureUnavailable('FIXTURE_PARENT_UNAVAILABLE')
        self.token = secrets.token_hex(16)
        self.project = 'listing-fixture-' + self.token
        self.scope = Path(tempfile.mkdtemp(prefix='listing-fixture-', dir=parent))
        os.chmod(self.scope, 0o700)
        self.unknown = False
        self.started = False
        self.inventory = None
        self.db_observation = None
        self.role_observation = 'NOT_OBSERVED'
        self.sql_read_observation = 'NOT_OBSERVED'
        self.preflight_qualified = False
        self.mutation_attempted = False
        self.image_modes = {}
        if not TOKEN.fullmatch(self.token):
            raise FixtureUnavailable('DOCKER_UNAVAILABLE')
        runtime = self.scope / 'runtime'
        runtime.mkdir(mode=0o700)
        for leaf, mode in NONSECRET_BIND_MODES.items():
            self.write_new(self.scope / leaf, self.assets[leaf], mode)
        # Container users require read permission. The enclosing host directory
        # is owner-only; files are mounted only into the fixed owned containers.
        app_pass, bootstrap_pass = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        config_module = {}
        exec(compile(self.assets['fixture-config.py'], '<approved-fixture-config>', 'exec'), config_module)
        self.write_new(runtime / 'app-password', app_pass.encode(), 0o644)
        self.write_new(runtime / 'bootstrap-password', bootstrap_pass.encode(), 0o644)
        self.write_new(runtime / 'odoo.conf', config_module['render'](app_pass).encode(), 0o644)
        self.scope_snapshot = self.scope_identity()

    @staticmethod
    def write_new(path, data, mode):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
        with os.fdopen(fd, 'wb') as target:
            target.write(data)
        os.chmod(path, mode)

    def command(self, args, stage, *, timeout=60, stdin=None, read=False):
        # Outputs are private and bounded after the command. No raw diagnostics
        # or secret-bearing Docker inspect/environment data reach receipts.
        with tempfile.TemporaryFile(dir=self.scope) as output:
            try:
                def limit_file():
                    resource.setrlimit(resource.RLIMIT_FSIZE, (2 * 1024 * 1024, 2 * 1024 * 1024))
                child = subprocess.Popen([self.docker, *args], cwd=self.scope, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                                         stdout=output if read else subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                         close_fds=True, start_new_session=True, preexec_fn=limit_file)
                try:
                    child.communicate(input=stdin, timeout=timeout)
                except subprocess.TimeoutExpired:
                    self.unknown = True
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    try:
                        child.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        pass
                    raise FixtureUnavailable(stage, unknown=True)
            except OSError:
                raise FixtureUnavailable(stage, unknown=self.unknown)
            if child.returncode != 0:
                raise FixtureUnavailable(stage, unknown=self.unknown)
            if not read:
                return b''
            if output.tell() > 2 * 1024 * 1024:
                raise FixtureUnavailable(stage)
            output.seek(0)
            return output.read(2 * 1024 * 1024 + 1)

    def compose(self, *args, stage, timeout=60, stdin=None, read=False):
        if self.scope_identity() != self.scope_snapshot:
            raise FixtureUnavailable('FIXTURE_SCOPE_MISMATCH', unknown=True)
        result = self.command(['compose', '-p', self.project, '-f', 'fixture.compose.yml', *args],
                              stage, timeout=timeout, stdin=stdin, read=read)
        if self.scope_identity() != self.scope_snapshot:
            raise FixtureUnavailable('FIXTURE_SCOPE_MISMATCH', unknown=True)
        return result

    def scope_identity(self):
        expected = {'fixture.compose.yml', 'fixture-gateway.conf', 'fixture-bootstrap.sql', 'runtime'}
        if set(os.listdir(self.scope)) != expected or set(os.listdir(self.scope / 'runtime')) != {'app-password', 'bootstrap-password', 'odoo.conf'}:
            raise FixtureUnavailable('FIXTURE_SCOPE_MISMATCH', unknown=True)
        output = {}
        for path in [self.scope, self.scope / 'runtime', *(self.scope / name for name in sorted(expected - {'runtime'})),
                     *(self.scope / 'runtime' / name for name in ('app-password', 'bootstrap-password', 'odoo.conf'))]:
            info = path.lstat()
            if info.st_uid != os.geteuid() or stat.S_ISLNK(info.st_mode):
                raise FixtureUnavailable('FIXTURE_SCOPE_MISMATCH', unknown=True)
            if path in (self.scope, self.scope / 'runtime'):
                if not stat.S_ISDIR(info.st_mode) or stat.S_IMODE(info.st_mode) != 0o700:
                    raise FixtureUnavailable('FIXTURE_SCOPE_MISMATCH', unknown=True)
            else:
                relative = str(path.relative_to(self.scope)).replace(os.sep, '/')
                expected_mode = NONSECRET_BIND_MODES.get(relative, 0o644 if relative.startswith('runtime/') else None)
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or expected_mode is None
                        or stat.S_IMODE(info.st_mode) != expected_mode):
                    raise FixtureUnavailable('FIXTURE_SCOPE_MISMATCH', unknown=True)
            value = (info.st_dev, info.st_ino, stat.S_IMODE(info.st_mode))
            if stat.S_ISREG(info.st_mode):
                value += (hashlib.sha256(path.read_bytes()).hexdigest(),)
            output[str(path.relative_to(self.scope))] = value
        return output

    def list_ids(self, kind):
        args = [kind, 'ls', '-q']
        if kind == 'container':
            args.append('--all')
        raw = self.command([*args, '--filter', 'label=com.docker.compose.project=' + self.project],
                           'FIXTURE_INVENTORY_UNAVAILABLE', read=True)
        ids = raw.decode('ascii', 'strict').splitlines()
        if len(set(ids)) != len(ids) or len(ids) > 3:
            raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
        return ids

    def inspect(self, kind, name):
        raw = self.command([kind, 'inspect', name], 'FIXTURE_INVENTORY_UNAVAILABLE', read=True)
        try:
            data = json.loads(raw)
        except ValueError:
            raise FixtureUnavailable('FIXTURE_INVENTORY_UNAVAILABLE', unknown=True)
        if not isinstance(data, list) or len(data) != 1 or not isinstance(data[0], dict):
            raise FixtureUnavailable('FIXTURE_INVENTORY_UNAVAILABLE', unknown=True)
        return data[0]

    def host_route(self, endpoint):
        try:
            binary = Path('/usr/sbin/ip').resolve(strict=True)
            info = binary.stat()
        except OSError:
            raise FixtureUnavailable('FIXTURE_GATEWAY_ROUTE_UNAVAILABLE')
        if not (stat.S_ISREG(info.st_mode) and info.st_uid == 0 and not stat.S_IMODE(info.st_mode) & 0o022):
            raise FixtureUnavailable('FIXTURE_GATEWAY_ROUTE_UNAVAILABLE')
        def query(args):
            try:
                result = subprocess.run([str(binary), '-j', *args], stdin=subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=3, check=False)
                if result.returncode != 0 or len(result.stdout) > 65536:
                    raise ValueError('route')
                return json.loads(result.stdout)
            except (OSError, ValueError, subprocess.SubprocessError):
                raise FixtureUnavailable('FIXTURE_GATEWAY_ROUTE_UNAVAILABLE')
        routes = query(['-4', 'route', 'get', endpoint['address']])
        links = query(['-details', '-4', 'address', 'show', 'dev', endpoint['bridge']])
        if not validate_host_route(endpoint, routes, links):
            raise FixtureUnavailable('FIXTURE_GATEWAY_ROUTE_UNAVAILABLE')

    def snapshot(self, *, require_route=True):
        containers = {}
        gateway_item = ingress = None
        for identifier in self.list_ids('container'):
            item = self.inspect('container', identifier)
            bound = validate_container(item, self.project, self.image_modes)
            if not bound or bound[0] in containers:
                raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
            if observed_mounts(item) != allowed_mounts(self.scope, self.project, bound[0]):
                raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
            containers[bound[0]] = bound[1]
            if bound[0] == 'gateway':
                gateway_item = item
        if set(containers) != set(IMAGES):
            raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
        volumes = {}
        for name in self.list_ids('volume'):
            item = self.inspect('volume', name)
            labels = item.get('Labels') or {}
            if (name not in {self.project + '_' + x for x in ('database', 'odoo', 'addons')}
                    or item.get('Name') != name or item.get('Driver') != 'local'
                    or labels.get('com.docker.compose.project') != self.project
                    or not isinstance(item.get('CreatedAt'), str) or not item['CreatedAt']):
                raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
            volumes[name] = item['CreatedAt']
        if len(volumes) != 3:
            raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
        networks = {}
        for identifier in self.list_ids('network'):
            item = self.inspect('network', identifier)
            name, full_id = item.get('Name'), item.get('Id')
            expected_members = set(containers.values()) if name == self.project + '_backend' else {containers['gateway']}
            if (name not in {self.project + '_backend', self.project + '_ingress'}
                    or (item.get('Labels') or {}).get('com.docker.compose.project') != self.project
                    or item.get('Internal') is not True or item.get('Driver') != 'bridge'
                    or set((item.get('Containers') or {}).keys()) != expected_members
                    or not re.fullmatch(r'[0-9a-f]{64}', full_id or '')):
                raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
            networks[name] = full_id
            if name == self.project + '_ingress':
                ingress = item
        if len(networks) != 2:
            raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
        if gateway_item is None or ingress is None:
            raise FixtureUnavailable('FIXTURE_GATEWAY_ENDPOINT_MISMATCH')
        endpoint = gateway_endpoint(gateway_item, ingress, self.project)
        if require_route:
            self.host_route(endpoint)
        return {'containers': containers, 'volumes': volumes, 'networks': networks, 'gatewayEndpoint': endpoint}

    def preflight(self):
        for service, ref in IMAGES.items():
            self.command(['pull', '--platform', 'linux/arm64', ref], 'FIXTURE_IMAGE_UNAVAILABLE', timeout=300)
            try:
                raw = self.command(['image', 'inspect', '--platform', 'linux/arm64', ref], 'FIXTURE_IMAGE_UNAVAILABLE', read=True)
            except FixtureUnavailable as exc:
                if exc.unknown:
                    raise
                raw = self.command(['image', 'inspect', ref], 'FIXTURE_IMAGE_UNAVAILABLE', read=True)
            try:
                valid = validate_image(json.loads(raw), ref, CONFIG_IDS[service])
            except (ValueError, TypeError):
                valid = False
            if not valid:
                raise FixtureUnavailable('FIXTURE_IMAGE_MISMATCH')
            self.image_modes[service] = valid
        # Unique project names must be absent in every resource class.
        for kind in ('container', 'volume', 'network'):
            raw = self.command([kind, 'ls', '-q', '--filter', 'label=com.docker.compose.project=' + self.project],
                               'FIXTURE_INITIAL_INVENTORY_UNAVAILABLE', read=True)
            if raw.strip():
                raise FixtureUnavailable('FIXTURE_INITIAL_INVENTORY_CONFLICT')
        # A colliding pre-existing object might not carry a Compose label.
        expected = {
            'container': {self.project + '-' + x + '-1' for x in IMAGES},
            'volume': {self.project + '_' + x for x in ('database', 'odoo', 'addons')},
            'network': {self.project + '_' + x for x in ('backend', 'ingress')},
        }
        for kind in ('container', 'volume', 'network'):
            args = [kind, 'ls', '--format', '{{.Names}}' if kind == 'container' else '{{.Name}}']
            if kind == 'container':
                args.append('--all')
            raw = self.command(args, 'FIXTURE_INITIAL_INVENTORY_UNAVAILABLE', read=True)
            try:
                names = raw.decode('utf-8', 'strict').splitlines()
            except UnicodeError:
                raise FixtureUnavailable('FIXTURE_INITIAL_INVENTORY_UNAVAILABLE')
            if len(names) > 4096 or expected[kind].intersection(names):
                raise FixtureUnavailable('FIXTURE_INITIAL_INVENTORY_CONFLICT')
        self.preflight_qualified = True

    def partial_snapshot(self):
        if not self.preflight_qualified or self.unknown:
            raise FixtureUnavailable('FIXTURE_PARTIAL_INVENTORY_UNAVAILABLE', unknown=True)
        containers = {}
        for short_id in self.list_ids('container'):
            item = self.inspect('container', short_id)
            config = item.get('Config') or {}
            labels = config.get('Labels') or {}
            service, identifier = labels.get('com.docker.compose.service'), item.get('Id') or ''
            networks = set(((item.get('NetworkSettings') or {}).get('Networks') or {}).keys())
            permitted = {self.project + '_backend'}
            if service == 'gateway':
                permitted.add(self.project + '_ingress')
            mounts = observed_mounts(item)
            if not (service in IMAGES and labels.get('com.docker.compose.project') == self.project
                    and re.fullmatch(r'[0-9a-f]{64}', identifier) and identifier.startswith(short_id)
                    and config.get('Image') == IMAGES[service] and container_image_matches(item, service, self.image_modes)
                    and (item.get('HostConfig') or {}).get('Privileged') is False
                    and (item.get('HostConfig') or {}).get('NetworkMode') in permitted
                    and networks <= permitted and mounts is not None
                    and mounts <= allowed_mounts(self.scope, self.project, service) and identifier not in containers):
                raise FixtureUnavailable('FIXTURE_PARTIAL_INVENTORY_MISMATCH', unknown=True)
            containers[identifier] = service
        volumes = {}
        allowed_volumes = {self.project + '_' + x for x in ('database', 'odoo', 'addons')}
        for name in self.list_ids('volume'):
            item = self.inspect('volume', name)
            if not (name in allowed_volumes and item.get('Name') == name and item.get('Driver') == 'local'
                    and (item.get('Labels') or {}).get('com.docker.compose.project') == self.project
                    and isinstance(item.get('CreatedAt'), str) and item['CreatedAt']):
                raise FixtureUnavailable('FIXTURE_PARTIAL_INVENTORY_MISMATCH', unknown=True)
            volumes[name] = item['CreatedAt']
        networks = {}
        allowed_networks = {self.project + '_backend', self.project + '_ingress'}
        for short_id in self.list_ids('network'):
            item = self.inspect('network', short_id)
            name, identifier = item.get('Name'), item.get('Id') or ''
            if not (name in allowed_networks and re.fullmatch(r'[0-9a-f]{64}', identifier)
                    and identifier.startswith(short_id) and item.get('Internal') is True
                    and item.get('Driver') == 'bridge'
                    and (item.get('Labels') or {}).get('com.docker.compose.project') == self.project
                    and set((item.get('Containers') or {}).keys()) <= set(containers)):
                raise FixtureUnavailable('FIXTURE_PARTIAL_INVENTORY_MISMATCH', unknown=True)
            networks[name] = identifier
        return {'containers': containers, 'volumes': volumes, 'networks': networks}

    def start(self):
        self.preflight()
        self.mutation_attempted = True
        try:
            self.compose('up', '-d', '--wait', 'db', stage='FIXTURE_DATABASE_START_UNAVAILABLE', timeout=180)
        except FixtureUnavailable:
            try:
                self.db_observation = self.observe_database()
            except Exception:
                self.db_observation = {'state': 'UNKNOWN'}
            raise
        self.started = True
        # Readiness is independently checked as the unprivileged application role;
        # the entrypoint may briefly expose a temporary bootstrap server.
        deadline = time.monotonic() + 60
        while True:
            try:
                out = self.compose('exec', '-T', 'db', 'psql', '-U', 'postgres', '-d', 'postgres', '-Atc',
                                   "SELECT rolname || ':' || rolsuper || ':' || rolcreatedb || ':' || rolcreaterole FROM pg_roles WHERE rolname='listing_fixture_app'",
                                   stage='FIXTURE_ROLE_UNAVAILABLE', timeout=5, read=True)
                if out.strip() == b'listing_fixture_app:false:false:false':
                    break
            except FixtureUnavailable as exc:
                if exc.unknown:
                    raise
            if time.monotonic() >= deadline:
                raise FixtureUnavailable('FIXTURE_ROLE_UNAVAILABLE')
            time.sleep(1)
        database_anchor = self.database_binding()
        app_role = self.bound_database_read('exec', '-T', 'db', 'sh', '-c', APP_ROLE_COMMAND,
                                            anchor=database_anchor, stage='FIXTURE_APP_ROLE_UNAVAILABLE', timeout=10)
        if app_role.strip() != b'listing_fixture_app|listing_fixture|f|f|f|t':
            raise FixtureUnavailable('FIXTURE_APP_ROLE_MISMATCH')
        self.role_observation = 'APP_TCP_READ_MATCHED'
        sql_read = self.bound_database_read('exec', '-T', 'db', 'gosu', 'postgres', 'sh', '-c', SQL_READ_COMMAND,
                                           anchor=database_anchor, stage='FIXTURE_SQL_READ_UNAVAILABLE', timeout=10)
        expected_sql = ('999\n' + ASSETS['fixture-bootstrap.sql']).encode()
        if sql_read.strip() != expected_sql:
            raise FixtureUnavailable('FIXTURE_SQL_READ_MISMATCH')
        self.sql_read_observation = 'POSTGRES_UID_SQL_READ_MATCHED'
        self.compose('run', '--rm', '--no-deps', '-T', 'app', 'odoo', '-d', 'listing_fixture',
                     '-i', 'website,hr_recruitment,website_hr_recruitment', '--without-demo=all',
                     '--no-http', '--stop-after-init', stage='FIXTURE_INITIALIZE_UNAVAILABLE', timeout=420)
        out = self.compose('run', '--rm', '--no-deps', '-T', 'app', 'odoo', 'shell', '-d', 'listing_fixture',
                           '--no-http', stage='FIXTURE_SEED_UNAVAILABLE', timeout=180,
                           stdin=self.assets['fixture-seed.py'], read=True)
        if b'SYNTHETIC_SEED_COMMITTED' not in out.splitlines():
            raise FixtureUnavailable('FIXTURE_SEED_UNAVAILABLE')
        self.compose('up', '-d', 'app', 'gateway', stage='FIXTURE_SERVICE_UNAVAILABLE', timeout=180)
        gateway = self.compose('ps', '-q', 'gateway', stage='FIXTURE_GATEWAY_UNAVAILABLE', read=True).strip()
        if not re.fullmatch(rb'[0-9a-f]{12,64}', gateway):
            raise FixtureUnavailable('FIXTURE_GATEWAY_UNAVAILABLE')
        inspected = self.command(['inspect', gateway.decode()], 'FIXTURE_GATEWAY_UNAVAILABLE', read=True)
        try:
            valid = validate_gateway(json.loads(inspected), self.project)
        except (ValueError, TypeError):
            valid = False
        if not valid:
            raise FixtureUnavailable('FIXTURE_GATEWAY_MISMATCH')
        self.inventory = self.snapshot()
        # The final controller must add backend isolation, all container/network
        # identities and fixture-evidence before allowing a browser launch.
        return 'PRIVATE_GATEWAY_MATCHED'

    def database_binding(self):
        raw = self.command(['container', 'ls', '-q', '--all', '--filter',
                            'label=com.docker.compose.project=' + self.project, '--filter',
                            'label=com.docker.compose.service=db'], 'FIXTURE_DATABASE_BINDING_UNAVAILABLE',
                           timeout=5, read=True)
        identifiers = raw.decode('ascii', 'strict').splitlines()
        if len(identifiers) != 1 or not re.fullmatch(r'[0-9a-f]{12,64}', identifiers[0]):
            raise FixtureUnavailable('FIXTURE_DATABASE_BINDING_UNAVAILABLE')
        item = self.inspect('container', identifiers[0])
        state = item.get('State') or {}
        identifier, started, pid = item.get('Id'), state.get('StartedAt'), state.get('Pid')
        if not (isinstance(identifier, str) and identifier.startswith(identifiers[0])
                and database_observation([item], self.project, self.image_modes) == {'state': 'RUNNING', 'health': 'HEALTHY'}
                and isinstance(started, str) and started and type(pid) is int and pid > 0
                and observed_mounts(item) == allowed_mounts(self.scope, self.project, 'db')
                and set(((item.get('NetworkSettings') or {}).get('Networks') or {}).keys()) == {self.project + '_backend'}):
            raise FixtureUnavailable('FIXTURE_DATABASE_BINDING_UNAVAILABLE')
        return identifier, started, pid

    def bound_database_read(self, *args, anchor, stage, timeout):
        before = self.database_binding()
        if before != anchor:
            raise FixtureUnavailable('FIXTURE_DATABASE_BINDING_CHANGED')
        value = self.compose(*args, stage=stage, timeout=timeout, read=True)
        if self.database_binding() != before:
            raise FixtureUnavailable('FIXTURE_DATABASE_BINDING_CHANGED')
        return value

    def observe_database(self):
        try:
            raw = self.command(['container', 'ls', '-q', '--all', '--filter',
                                'label=com.docker.compose.project=' + self.project, '--filter',
                                'label=com.docker.compose.service=db'], 'FIXTURE_DATABASE_INSPECT_UNAVAILABLE',
                               timeout=5, read=True)
            identifiers = raw.decode('ascii', 'strict').splitlines()
            if len(identifiers) > 1 or any(not re.fullmatch(r'[0-9a-f]{12,64}', item) for item in identifiers):
                return {'state': 'UNKNOWN'}
            items = [self.inspect('container', identifier) for identifier in identifiers]
            if items and not str(items[0].get('Id', '')).startswith(identifiers[0]):
                return {'state': 'UNKNOWN'}
            return database_observation(items, self.project, self.image_modes)
        except (FixtureUnavailable, OSError, UnicodeError, ValueError, TypeError, KeyError, AttributeError, IndexError):
            return {'state': 'UNKNOWN'}

    def close(self):
        if self.unknown or self.scope_identity() != self.scope_snapshot:
            raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
        recovery = self.inventory is None
        if self.inventory is not None:
            if self.snapshot(require_route=False) != self.inventory:
                raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
            bound = {'containers': {identifier: service for service, identifier in self.inventory['containers'].items()},
                     'volumes': self.inventory['volumes'], 'networks': self.inventory['networks']}
        elif self.mutation_attempted:
            bound = self.partial_snapshot()
            if self.partial_snapshot() != bound:
                raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
        else:
            bound = {'containers': {}, 'volumes': {}, 'networks': {}}
        # Delete only the fully rebound scope-owned IDs; never use compose down.
        for identifier, service in bound['containers'].items():
            item = self.inspect('container', identifier)
            config = item.get('Config') or {}
            labels = config.get('Labels') or {}
            permitted = {self.project + '_backend'}
            if service == 'gateway':
                permitted.add(self.project + '_ingress')
            networks = set(((item.get('NetworkSettings') or {}).get('Networks') or {}).keys())
            if not (item.get('Id') == identifier and labels.get('com.docker.compose.project') == self.project
                    and labels.get('com.docker.compose.service') == service and config.get('Image') == IMAGES[service]
                    and container_image_matches(item, service, self.image_modes)
                    and (item.get('HostConfig') or {}).get('Privileged') is False
                    and (item.get('HostConfig') or {}).get('NetworkMode') in permitted and networks <= permitted
                    and observed_mounts(item) is not None
                    and observed_mounts(item) <= allowed_mounts(self.scope, self.project, service)):
                raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
            self.command(['container', 'rm', '-f', identifier], 'FIXTURE_CLEANUP_UNAVAILABLE', timeout=30)
        if self.mutation_attempted and self.list_ids('container'):
            raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
        for name, created in bound['volumes'].items():
            item = self.inspect('volume', name)
            if (item.get('Name') != name or item.get('Driver') != 'local' or item.get('CreatedAt') != created
                    or (item.get('Labels') or {}).get('com.docker.compose.project') != self.project):
                raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
            self.command(['volume', 'rm', name], 'FIXTURE_CLEANUP_UNAVAILABLE', timeout=30)
        for name, identifier in bound['networks'].items():
            item = self.inspect('network', identifier)
            if (item.get('Id') != identifier or item.get('Name') != name or item.get('Internal') is not True
                    or item.get('Driver') != 'bridge' or (item.get('Labels') or {}).get('com.docker.compose.project') != self.project):
                raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
            self.command(['network', 'rm', identifier], 'FIXTURE_CLEANUP_UNAVAILABLE', timeout=30)
        if self.mutation_attempted and any(self.list_ids(kind) for kind in ('container', 'volume', 'network')):
            raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
        if self.scope_identity() != self.scope_snapshot:
            raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
        for name in ('app-password', 'bootstrap-password', 'odoo.conf'):
            os.unlink(self.scope / 'runtime' / name)
        os.rmdir(self.scope / 'runtime')
        for name in ('fixture.compose.yml', 'fixture-gateway.conf', 'fixture-bootstrap.sql'):
            os.unlink(self.scope / name)
        os.rmdir(self.scope)
        return 'FIXTURE_RECOVERY_CLOSED' if recovery else 'FIXTURE_CLOSED'
