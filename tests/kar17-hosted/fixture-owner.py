#!/usr/bin/env python3
"""Draft owned stock-fixture lifecycle for the reviewed hosted controller.

This module intentionally has no CLI. A caller must first bind the reviewed
source, fresh host, Docker engine and isolated browser scope. It must treat a
timeout or mismatched inventory as unknown and preserve its first failure.
"""
import hashlib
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
    'fixture.compose.yml': '841f7effc36021ac1330f0594eaa0b0cbc324358bfc2bc50655a69909b693683',
    'fixture-gateway.conf': 'e1ebe3486349bb8b14272e56b9cc0a918d1e042ddb03dbeb0acf4451fc0a3b15',
    'fixture-bootstrap.sql': '2f312857bd7a81a92c5fff9412294ad9de0bdc36ffe6a5ae0bf18d6fc6fa6e92',
    'fixture-seed.py': '7434e6cad93283ff9e1f349f1900e0e72b0aeb54e7c8c5046bc66d54916d464e',
    'fixture-config.py': 'ffa1e8bdb14801139f680a0600349b26e9cb2028d91e3661adf1ce24e005fbd2',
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
    if len(data) != 1:
        return False
    item = data[0]
    config = item.get('Config') or {}
    labels = config.get('Labels') or {}
    ports = (item.get('NetworkSettings') or {}).get('Ports') or {}
    return (labels.get('com.docker.compose.project') == project
            and labels.get('com.docker.compose.service') == 'gateway'
            and config.get('Image') == IMAGES['gateway']
            and (item.get('State') or {}).get('Running') is True
            and (item.get('HostConfig') or {}).get('Privileged') is False
            and ports.get('8080/tcp') == [{'HostIp': '127.0.0.1', 'HostPort': '18669'}]
            and not any(value for key, value in ports.items() if key != '8080/tcp'))


def validate_container(item, project, image_modes):
    config = item.get('Config') or {}
    labels = config.get('Labels') or {}
    service = labels.get('com.docker.compose.service')
    identifier = item.get('Id') or ''
    desc = item.get('ImageManifestDescriptor') or {}
    actual_networks = set(((item.get('NetworkSettings') or {}).get('Networks') or {}).keys())
    wanted_networks = {project + '_backend'}
    if service == 'gateway':
        wanted_networks.add(project + '_ingress')
    ports = (item.get('NetworkSettings') or {}).get('Ports') or {}
    mode = image_modes.get(service)
    descriptor_matches = (desc.get('digest') == IMAGES.get(service, '@').rsplit('@', 1)[1]
                          and desc.get('mediaType') == 'application/vnd.oci.image.manifest.v1+json'
                          and type(desc.get('size')) is int and desc['size'] > 0)
    bound_image = ((mode == 'descriptor' and descriptor_matches)
                   or (mode == 'legacy' and item.get('Image') == CONFIG_IDS.get(service)
                       and (not desc or descriptor_matches)))
    valid = (service in IMAGES and labels.get('com.docker.compose.project') == project
             and re.fullmatch(r'[0-9a-f]{64}', identifier) is not None
             and config.get('Image') == IMAGES.get(service)
             and bound_image
             and (item.get('State') or {}).get('Running') is True
             and (item.get('HostConfig') or {}).get('Privileged') is False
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
        self.project = 'kar17' + self.token
        self.scope = Path(tempfile.mkdtemp(prefix='kar17-fixture-', dir=parent))
        os.chmod(self.scope, 0o700)
        self.unknown = False
        self.started = False
        self.inventory = None
        self.image_modes = {}
        if not TOKEN.fullmatch(self.token):
            raise FixtureUnavailable('DOCKER_UNAVAILABLE')
        runtime = self.scope / 'runtime'
        runtime.mkdir(mode=0o700)
        for leaf in ('fixture.compose.yml', 'fixture-gateway.conf', 'fixture-bootstrap.sql'):
            self.write_new(self.scope / leaf, self.assets[leaf], 0o600)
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
            elif (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                  or stat.S_IMODE(info.st_mode) not in (0o600, 0o644)):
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

    def snapshot(self):
        containers = {}
        for identifier in self.list_ids('container'):
            item = self.inspect('container', identifier)
            bound = validate_container(item, self.project, self.image_modes)
            if not bound or bound[0] in containers:
                raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
            expected = {
                'db': {('volume', self.project + '_database', '/var/lib/postgresql/data', True),
                       ('bind', str(self.scope / 'fixture-bootstrap.sql'), '/docker-entrypoint-initdb.d/10-kar17.sql', False),
                       ('bind', str(self.scope / 'runtime' / 'app-password'), '/run/secrets/app_password', False),
                       ('bind', str(self.scope / 'runtime' / 'bootstrap-password'), '/run/secrets/bootstrap_password', False)},
                'app': {('volume', self.project + '_odoo', '/var/lib/odoo', True),
                        ('volume', self.project + '_addons', '/mnt/extra-addons', False),
                        ('bind', str(self.scope / 'runtime' / 'odoo.conf'), '/etc/odoo/odoo.conf', False)},
                'gateway': {('bind', str(self.scope / 'fixture-gateway.conf'), '/etc/nginx/nginx.conf', False)},
            }
            mounts = item.get('Mounts') or []
            actual = {(m.get('Type'), m.get('Name') if m.get('Type') == 'volume' else m.get('Source'),
                       m.get('Destination'), m.get('RW')) for m in mounts}
            if len(actual) != len(mounts) or actual != expected[bound[0]]:
                raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
            containers[bound[0]] = bound[1]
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
        if len(networks) != 2:
            raise FixtureUnavailable('FIXTURE_INVENTORY_MISMATCH', unknown=True)
        return {'containers': containers, 'volumes': volumes, 'networks': networks}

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

    def start(self):
        self.preflight()
        self.compose('up', '-d', '--wait', 'db', stage='FIXTURE_DATABASE_START_UNAVAILABLE', timeout=180)
        self.started = True
        # Readiness is independently checked as the unprivileged application role;
        # the entrypoint may briefly expose a temporary bootstrap server.
        deadline = time.monotonic() + 60
        while True:
            try:
                out = self.compose('exec', '-T', 'db', 'psql', '-U', 'postgres', '-d', 'postgres', '-Atc',
                                   "SELECT rolname || ':' || rolsuper || ':' || rolcreatedb || ':' || rolcreaterole FROM pg_roles WHERE rolname='kar17'",
                                   stage='FIXTURE_ROLE_UNAVAILABLE', timeout=5, read=True)
                if out.strip() == b'kar17:false:false:false':
                    break
            except FixtureUnavailable as exc:
                if exc.unknown:
                    raise
            if time.monotonic() >= deadline:
                raise FixtureUnavailable('FIXTURE_ROLE_UNAVAILABLE')
            time.sleep(1)
        self.compose('run', '--rm', '--no-deps', '-T', 'app', 'odoo', '-d', 'kar17_fixture',
                     '-i', 'website,hr_recruitment,website_hr_recruitment', '--without-demo=all',
                     '--no-http', '--stop-after-init', stage='FIXTURE_INITIALIZE_UNAVAILABLE', timeout=420)
        out = self.compose('run', '--rm', '--no-deps', '-T', 'app', 'odoo', 'shell', '-d', 'kar17_fixture',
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
        return 'GATEWAY_MAPPING_MATCHED'

    def close(self):
        if self.unknown or self.inventory is None or self.snapshot() != self.inventory or self.scope_identity() != self.scope_snapshot:
            raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
        # Delete only the fully rebound scope-owned IDs; never use compose down.
        for identifier in self.inventory['containers'].values():
            self.command(['container', 'rm', '-f', identifier], 'FIXTURE_CLEANUP_UNAVAILABLE', timeout=30)
        if self.list_ids('container'):
            raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
        for name, created in self.inventory['volumes'].items():
            item = self.inspect('volume', name)
            if item.get('CreatedAt') != created or (item.get('Labels') or {}).get('com.docker.compose.project') != self.project:
                raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
            self.command(['volume', 'rm', name], 'FIXTURE_CLEANUP_UNAVAILABLE', timeout=30)
        for name, identifier in self.inventory['networks'].items():
            item = self.inspect('network', identifier)
            if item.get('Id') != identifier or item.get('Name') != name or (item.get('Labels') or {}).get('com.docker.compose.project') != self.project:
                raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
            self.command(['network', 'rm', identifier], 'FIXTURE_CLEANUP_UNAVAILABLE', timeout=30)
        if any(self.list_ids(kind) for kind in ('container', 'volume', 'network')):
            raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
        if self.scope_identity() != self.scope_snapshot:
            raise FixtureUnavailable('FIXTURE_CLEANUP_UNAVAILABLE', unknown=True)
        for name in ('app-password', 'bootstrap-password', 'odoo.conf'):
            os.unlink(self.scope / 'runtime' / name)
        os.rmdir(self.scope / 'runtime')
        for name in ('fixture.compose.yml', 'fixture-gateway.conf', 'fixture-bootstrap.sql'):
            os.unlink(self.scope / name)
        os.rmdir(self.scope)
        return 'FIXTURE_CLOSED'
