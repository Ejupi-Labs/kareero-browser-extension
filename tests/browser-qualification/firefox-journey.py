#!/usr/bin/env python3
"""Owned Firefox action-popup verification; no browser is launched here."""
import json
import ctypes
import socket
import struct
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import sys
import time
import uuid as uuidlib

try:
    import firefox_identity as identity
except Exception:
    identity = None

SCOPE_KEYS = frozenset({'firefoxPid', 'profileDir', 'xpiPath', 'display', 'xauthority', 'binaryPath'})
XDO = '/usr/bin/xdotool'
XPROP = '/usr/bin/xprop'
XWININFO = '/usr/bin/xwininfo'
LISTING = 'http://127.0.0.1:18669/jobs/kareero-fixture-synthetic-research-associate-1'
TITLE = 'Kareero Fixture — Synthetic Research Associate'
EXCERPT = 'Synthetic vacancy for the local Kareero recruitment fixture.'
UTC_READ = re.compile(r'20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z \(UTC\)\Z')
MAX_NODES = 3200
SUPPORT_URL = 'about:support#addons'
DEBUGGING_URLS = ('about:debugging', 'about:debugging#/setup', 'about:debugging#/runtime/this-firefox')


class Stop(Exception):
    pass


def need(condition, reason):
    if not condition:
        raise Stop(reason)


def unique_json(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate key')
        result[key] = value
    return result


def session_bus_path(value):
    match = re.fullmatch(r'unix:path=([^,;]+)(?:,guid=[0-9a-fA-F]{32})?', value or '')
    if not match or not PurePosixPath(match[1]).is_absolute():
        return None
    return match[1]


def owned_file(path, limit, private=False):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as leaf:
            info = os.fstat(leaf.fileno())
            need(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_uid == os.geteuid()
                 and 0 < info.st_size <= limit and (not private or stat.S_IMODE(info.st_mode) == 0o600),
                 'SCOPED_FILE_UNAVAILABLE')
            value = leaf.read(limit + 1)
    except OSError as exc:
        raise Stop('SCOPED_FILE_UNAVAILABLE') from exc
    need(len(value) == info.st_size, 'SCOPED_FILE_UNAVAILABLE')
    return value


def profile_uuid_from_bytes(raw):
    """Return only this ID's canonical UUID or None; never return prefs text."""
    try:
        text=raw.decode('utf-8')
        if not text.endswith('\n'): raise ValueError()
        lines=[line.strip() for line in text.splitlines() if '"extensions.webextensions.uuids"' in line]
        if not lines:return None
        if len(lines)!=1:raise ValueError()
        match=re.fullmatch(r'user_pref\("extensions\.webextensions\.uuids",\s*("(?:\\.|[^"\\])*")\);',lines[0])
        if not match:raise ValueError()
        mapping=json.loads(json.loads(match.group(1)),object_pairs_hook=unique_json)
        if type(mapping) is not dict:raise ValueError()
        if identity.EXTENSION_ID not in mapping:return None
        value=mapping[identity.EXTENSION_ID]
        if type(value) is not str or str(uuidlib.UUID(value))!=value:raise ValueError()
        return value
    except (UnicodeError,ValueError,TypeError,AttributeError):
        raise Stop('PROFILE_UUID_UNAVAILABLE') from None


def stable_profile_uuid(profile):
    """One fixed owner-only prefs leaf; no preferences printed or modified."""
    try:
        flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK
        directory=os.open(profile,flags|os.O_DIRECTORY)
        try:
            root=os.fstat(directory);current=Path(profile).lstat()
            need(stat.S_ISDIR(root.st_mode) and root.st_uid==os.geteuid() and stat.S_IMODE(root.st_mode)&0o077==0
                 and (root.st_dev,root.st_ino)==(current.st_dev,current.st_ino),'PROFILE_UUID_UNAVAILABLE')
            fd=os.open('prefs.js',flags,dir_fd=directory)
            with os.fdopen(fd,'rb') as leaf:
                before=os.fstat(leaf.fileno())
                need(stat.S_ISREG(before.st_mode) and before.st_nlink==1 and before.st_uid==os.geteuid()
                     and stat.S_IMODE(before.st_mode)&0o077==0 and 0<before.st_size<=1048576,'PROFILE_UUID_UNAVAILABLE')
                raw=leaf.read(1048577);after=os.fstat(leaf.fileno())
            again=os.stat('prefs.js',dir_fd=directory,follow_symlinks=False)
            sig=lambda v:(v.st_dev,v.st_ino,v.st_size,v.st_mtime_ns,v.st_ctime_ns,v.st_mode,v.st_uid,v.st_nlink)
            final_root=Path(profile).lstat()
            need(sig(before)==sig(after)==sig(again) and len(raw)==before.st_size
                 and (root.st_dev,root.st_ino)==(final_root.st_dev,final_root.st_ino),'PROFILE_UUID_UNAVAILABLE')
            return profile_uuid_from_bytes(raw)
        finally:os.close(directory)
    except (OSError,ValueError,TypeError):raise Stop('PROFILE_UUID_UNAVAILABLE') from None


class XResClient(ctypes.Structure):
    _fields_=[('resource_base',ctypes.c_ulong),('resource_mask',ctypes.c_ulong)]

class XResClientIdSpec(ctypes.Structure):
    _fields_=[('client',ctypes.c_ulong),('mask',ctypes.c_uint)]

class XResClientIdValue(ctypes.Structure):
    _fields_=[('spec',XResClientIdSpec),('length',ctypes.c_long),('value',ctypes.c_void_p)]


class NativePointer:
    """Strict root-to-owned-client leaf proof on the existing X display."""
    def __init__(self, display, window, pid, binary, profile, start):
        self.display_name=display;self.window=int(window);self.pid=pid;self.binary=binary;self.profile=profile;self.start=start
        self.display=None;self.lib=None;self.error=False;self.handler_installed=False

    def __enter__(self):
        try:
            lib=ctypes.CDLL('libX11.so.6');P=ctypes.c_void_p;W=ctypes.c_ulong;I=ctypes.c_int
            lib.XOpenDisplay.argtypes=[ctypes.c_char_p];lib.XOpenDisplay.restype=P
            lib.XDefaultRootWindow.argtypes=[P];lib.XDefaultRootWindow.restype=W
            lib.XConnectionNumber.argtypes=[P];lib.XConnectionNumber.restype=I
            lib.XTranslateCoordinates.argtypes=[P,W,W,I,I,ctypes.POINTER(I),ctypes.POINTER(I),ctypes.POINTER(W)];lib.XTranslateCoordinates.restype=I
            lib.XQueryPointer.argtypes=[P,W,ctypes.POINTER(W),ctypes.POINTER(W),ctypes.POINTER(I),ctypes.POINTER(I),ctypes.POINTER(I),ctypes.POINTER(I),ctypes.POINTER(ctypes.c_uint)];lib.XQueryPointer.restype=I
            lib.XSync.argtypes=[P,I];lib.XSync.restype=I
            lib.XCloseDisplay.argtypes=[P];lib.XCloseDisplay.restype=I
            lib.XFree.argtypes=[P];lib.XFree.restype=I
            lib.XSetErrorHandler.argtypes=[P];lib.XSetErrorHandler.restype=P
            display=lib.XOpenDisplay(self.display_name.encode('ascii'))
            need(bool(display),'POINTER_NATIVE_UNAVAILABLE')
            self.lib=lib;self.display=display
            handler_type=ctypes.CFUNCTYPE(I,P,P)
            def on_error(_display,_event):self.error=True;return 0
            self.handler=handler_type(on_error);self.old_handler=lib.XSetErrorHandler(ctypes.cast(self.handler,P));self.handler_installed=True
            self.root=lib.XDefaultRootWindow(display)
            need(bool(self.root),'POINTER_NATIVE_UNAVAILABLE')
            return self
        except Stop:
            if self.display:self.__exit__(None,None,None)
            raise
        except Exception:
            if self.display:self.__exit__(None,None,None)
            raise Stop('POINTER_NATIVE_UNAVAILABLE') from None

    def __exit__(self, *_):
        if self.display:
            try:
                self.lib.XSync(self.display,0)
            finally:
                try:
                    if self.handler_installed:self.lib.XSetErrorHandler(self.old_handler)
                finally:
                    self.lib.XCloseDisplay(self.display);self.display=None

    def server_identity(self):
        """Bind the actual local X socket peer and shared PID namespace."""
        try:
            fd=self.lib.XConnectionNumber(self.display)
            need(type(fd) is int and fd>=0,'POINTER_XRES_NAMESPACE_UNAVAILABLE')
            with socket.socket(fileno=os.dup(fd)) as peer:
                need(peer.family==socket.AF_UNIX,'POINTER_XRES_NAMESPACE_UNAVAILABLE')
                raw=peer.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i'))
            pid,uid,gid=struct.unpack('3i',raw)
            need(pid>0 and uid==os.geteuid(),'POINTER_XRES_NAMESPACE_UNAVAILABLE')
            process=Path('/proc')/str(pid);info=process.stat()
            exe=(process/'exe').stat();expected=Path('/usr/bin/Xvfb').stat()
            need(info.st_uid==uid and (exe.st_dev,exe.st_ino)==(expected.st_dev,expected.st_ino),'POINTER_XRES_NAMESPACE_UNAVAILABLE')
            fields=(process/'stat').read_text(encoding='ascii').rsplit(')',1)[1].split()
            need(len(fields)>19 and fields[0]!='Z','POINTER_XRES_NAMESPACE_UNAVAILABLE')
            def namespace(path):
                value=path.stat();return (value.st_dev,value.st_ino)
            own_ns=namespace(Path('/proc/self/ns/pid'))
            need(namespace(process/'ns/pid')==own_ns and namespace(Path('/proc')/str(self.pid)/'ns/pid')==own_ns,
                 'POINTER_XRES_NAMESPACE_UNAVAILABLE')
            return (pid,uid,fields[19],exe.st_dev,exe.st_ino,own_ns)
        except Stop:raise
        except Exception:raise Stop('POINTER_XRES_NAMESPACE_UNAVAILABLE') from None

    def verify_owners(self, path):
        diag=getattr(self,'diagnostic',None)
        try:
            need(process_start(self.pid,self.binary,self.profile)==self.start,'FIREFOX_IDENTITY_CHANGED')
            peer=self.server_identity()
            try:
                xres=ctypes.CDLL('libXRes.so.1');P=ctypes.c_void_p;I=ctypes.c_int;L=ctypes.c_long
                xres.XResQueryExtension.argtypes=[P,ctypes.POINTER(I),ctypes.POINTER(I)];xres.XResQueryExtension.restype=I
                xres.XResQueryVersion.argtypes=[P,ctypes.POINTER(I),ctypes.POINTER(I)];xres.XResQueryVersion.restype=I
                xres.XResQueryClients.argtypes=[P,ctypes.POINTER(I),ctypes.POINTER(ctypes.POINTER(XResClient))];xres.XResQueryClients.restype=I
                xres.XResQueryClientIds.argtypes=[P,L,ctypes.POINTER(XResClientIdSpec),ctypes.POINTER(L),ctypes.POINTER(ctypes.POINTER(XResClientIdValue))];xres.XResQueryClientIds.restype=I
                xres.XResGetClientPid.argtypes=[ctypes.POINTER(XResClientIdValue)];xres.XResGetClientPid.restype=I
                xres.XResClientIdsDestroy.argtypes=[L,ctypes.POINTER(XResClientIdValue)];xres.XResClientIdsDestroy.restype=None
            except Exception:raise Stop('POINTER_XRES_UNAVAILABLE') from None
            major,minor,event,error=I(),I(),I(),I();self.error=False
            supported=xres.XResQueryExtension(self.display,ctypes.byref(event),ctypes.byref(error))
            version=xres.XResQueryVersion(self.display,ctypes.byref(major),ctypes.byref(minor)) if supported else 0
            self.lib.XSync(self.display,0)
            need(bool(supported) and bool(version) and not self.error and major.value==1 and minor.value>=2,'POINTER_XRES_UNAVAILABLE')
            def client_range(xid):
                # Query the same connected X server; range records are CARD32.
                need(type(xid) is int and 0<xid<=0xffffffff,'POINTER_XRES_AMBIGUOUS')
                count=I();clients=ctypes.POINTER(XResClient)();self.error=False
                status=xres.XResQueryClients(self.display,ctypes.byref(count),ctypes.byref(clients))
                self.lib.XSync(self.display,0)
                try:
                    need(bool(status) and not self.error,'POINTER_XRES_UNAVAILABLE')
                    need(0<count.value<=512 and bool(clients),'POINTER_XRES_AMBIGUOUS')
                    ranges=[]
                    for i in range(count.value):
                        base,mask=clients[i].resource_base,clients[i].resource_mask
                        need(0<=base<=0xffffffff and 0<mask<=0xffffffff and not base & mask,'POINTER_XRES_AMBIGUOUS')
                        for old_base,old_mask in ranges:
                            need(bool((base ^ old_base) & (~(mask | old_mask) & 0xffffffff)), 'POINTER_XRES_AMBIGUOUS')
                        ranges.append((base,mask))
                    matches=[(base,mask) for base,mask in ranges if (xid & (~mask & 0xffffffff))==base]
                    need(len(matches)==1 and matches[0][0]!=0,'POINTER_XRES_AMBIGUOUS')
                    return matches[0]
                finally:
                    if bool(clients):self.lib.XFree(ctypes.cast(clients,P))
            owned=path[path.index(self.window):]
            for xid in owned:
                need(process_start(self.pid,self.binary,self.profile)==self.start,'FIREFOX_IDENTITY_CHANGED')
                need(self.server_identity()==peer,'POINTER_XRES_NAMESPACE_UNAVAILABLE')
                expected_range=client_range(xid)
                need(self.server_identity()==peer,'POINTER_XRES_NAMESPACE_UNAVAILABLE')
                spec=XResClientIdSpec(xid,2);count=L();values=ctypes.POINTER(XResClientIdValue)();self.error=False
                status=xres.XResQueryClientIds(self.display,1,ctypes.byref(spec),ctypes.byref(count),ctypes.byref(values))
                self.lib.XSync(self.display,0)
                try:
                    need(status==0 and not self.error,'POINTER_XRES_UNAVAILABLE')
                    need(count.value==1 and bool(values),'POINTER_XRES_AMBIGUOUS')
                    value=values[0]
                    need(value.spec.mask==2 and value.spec.client in (xid,expected_range[0]) and value.length==4 and bool(value.value),'POINTER_XRES_AMBIGUOUS')
                    owner=xres.XResGetClientPid(ctypes.byref(values[0]))
                    need(owner>0,'POINTER_XRES_AMBIGUOUS')
                    need(owner==self.pid,'POINTER_XRES_FOREIGN')
                finally:
                    if bool(values) and 0<=count.value<=16:xres.XResClientIdsDestroy(count.value,values)
                need(client_range(xid)==expected_range,'POINTER_XRES_AMBIGUOUS')
                need(process_start(self.pid,self.binary,self.profile)==self.start,'FIREFOX_IDENTITY_CHANGED')
                need(self.server_identity()==peer,'POINTER_XRES_NAMESPACE_UNAVAILABLE')
            if diag is not None:diag['xres']='OWNED'
        except Stop as exc:
            if diag is not None:diag['xres']=('FOREIGN' if str(exc)=='POINTER_XRES_FOREIGN' else
                'AMBIGUOUS' if str(exc)=='POINTER_XRES_AMBIGUOUS' else
                'NAMESPACE_UNAVAILABLE' if str(exc)=='POINTER_XRES_NAMESPACE_UNAVAILABLE' else 'UNAVAILABLE')
            raise
        except Exception:
            if diag is not None:diag['xres']='UNAVAILABLE'
            raise Stop('POINTER_XRES_UNAVAILABLE') from None

    def raw_path(self,x,y):
        I,W=ctypes.c_int,ctypes.c_ulong;path=[];dest=self.root
        for _ in range(16):
            dx,dy,child=I(),I(),W();self.error=False
            ok=self.lib.XTranslateCoordinates(self.display,self.root,dest,x,y,ctypes.byref(dx),ctypes.byref(dy),ctypes.byref(child))
            self.lib.XSync(self.display,0)
            need(bool(ok) and not self.error,'POINTER_NATIVE_UNAVAILABLE')
            if child.value==0:break
            need(child.value not in path and child.value != self.root,'POINTER_HIT_UNAVAILABLE')
            path.append(child.value);dest=child.value
        else:raise Stop('POINTER_HIT_UNAVAILABLE')
        return tuple(path)

    def path(self,x,y,expected_path=None):
        path=self.raw_path(x,y);diag=getattr(self,'diagnostic',None)
        if expected_path is not None and path != expected_path:
            if diag is not None:diag['xres']='PATH_CHANGED'
            raise Stop('POINTER_XRES_PATH_CHANGED')
        if diag is not None:
            diag['topology']=('NO_LEAF' if not path else 'CLIENT_LEAF' if path[-1]==self.window
                              else 'CLIENT_WITH_DEEPER_LEAF' if self.window in path else 'OUTSIDE_OR_FOREIGN')
        need(bool(path) and self.window in path,'POINTER_HIT_UNAVAILABLE')
        self.verify_owners(path)
        if self.raw_path(x,y)!=path:
            if diag is not None:diag['xres']='PATH_CHANGED'
            raise Stop('POINTER_XRES_PATH_CHANGED')
        return path

    def pointer(self):
        I,W=ctypes.c_int,ctypes.c_ulong;root,child=W(),W();rx,ry,wx,wy=I(),I(),I(),I();mask=ctypes.c_uint();self.error=False
        ok=self.lib.XQueryPointer(self.display,self.root,ctypes.byref(root),ctypes.byref(child),ctypes.byref(rx),ctypes.byref(ry),ctypes.byref(wx),ctypes.byref(wy),ctypes.byref(mask))
        self.lib.XSync(self.display,0)
        need(bool(ok) and not self.error and root.value==self.root,'POINTER_NATIVE_UNAVAILABLE')
        diag=getattr(self,'diagnostic',None)
        if diag is not None:
            diag['point']='AT_TARGET' if (rx.value,ry.value)==getattr(self,'target_point',None) else 'ELSEWHERE'
            diag['mask']='CLEAR' if (mask.value & 0x1fff)==0 else 'HELD'
        need((mask.value & 0x1fff)==0,'POINTER_HIT_UNAVAILABLE')
        return rx.value,ry.value,child.value

    def before_move(self,x,y,expected_path=None):
        diag=getattr(self,'diagnostic',None);self.target_point=(x,y)
        if diag is not None:diag['phase']='NATIVE_CURRENT'
        px,py,_=self.pointer() # Reject held buttons/modifiers before any pointer input.
        if diag is not None:diag['phase']='NATIVE_TOPOLOGY'
        return self.path(x,y,expected_path),(px,py)

    def after_move(self,x,y,path):
        px,py,child=self.pointer()
        need((px,py)==(x,y) and bool(path) and child==path[0],'POINTER_HIT_UNAVAILABLE')
        self.path(x,y,path)
        px,py,child=self.pointer()
        need((px,py)==(x,y) and child==path[0],'POINTER_HIT_UNAVAILABLE')


def checked_xpi(path):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as leaf:
            before = os.fstat(leaf.fileno())
            need(stat.S_ISREG(before.st_mode) and before.st_nlink == 1 and before.st_uid == os.geteuid()
                 and not stat.S_IMODE(before.st_mode) & 0o022 and 0 < before.st_size <= 131072, 'XPI_UNAVAILABLE')
            raw = leaf.read(131073); after = os.fstat(leaf.fileno())
        current = Path(path).lstat()
        signature = lambda x: (x.st_dev,x.st_ino,x.st_size,x.st_mtime_ns,x.st_ctime_ns,x.st_uid,x.st_mode,x.st_nlink)
        need(signature(before) == signature(after) == signature(current) and len(raw) == before.st_size
             and identity.approved_xpi(raw), 'XPI_UNAVAILABLE')
        return signature(before)
    except OSError as exc:
        raise Stop('XPI_UNAVAILABLE') from exc


def checked_scope(path):
    need(os.geteuid() > 0 and Path(path).is_absolute(), 'NONROOT_SCOPE_UNAVAILABLE')
    try: scope = json.loads(owned_file(path, 4096, private=True), object_pairs_hook=unique_json)
    except (ValueError, UnicodeError) as exc: raise Stop('SCOPE_UNAVAILABLE') from exc
    need(type(scope) is dict and scope.keys() == SCOPE_KEYS and type(scope['firefoxPid']) is int
         and scope['firefoxPid'] > 0, 'SCOPE_UNAVAILABLE')
    for key in ('profileDir', 'xpiPath', 'xauthority', 'binaryPath'):
        value = scope[key]
        need(type(value) is str and Path(value).is_absolute() and os.path.realpath(value) == value,
             'SCOPE_UNAVAILABLE')
    need(re.fullmatch(r'/[A-Za-z0-9_./-]+\.xpi', scope['xpiPath']) is not None
         and '//' not in scope['xpiPath'] and '/./' not in scope['xpiPath']
         and '/../' not in scope['xpiPath'], 'SCOPE_UNAVAILABLE')
    bus = session_bus_path(os.getenv('DBUS_SESSION_BUS_ADDRESS'))
    need(type(scope['display']) is str and re.fullmatch(r':[0-9]{1,4}', scope['display'])
         and os.getenv('DISPLAY') == scope['display'] and os.getenv('XAUTHORITY') == scope['xauthority']
         and bus is not None and os.path.realpath(bus) == bus,
         'DISPLAY_SCOPE_UNAVAILABLE')
    try: bus_info = Path(bus).lstat()
    except OSError as exc: raise Stop('DISPLAY_SCOPE_UNAVAILABLE') from exc
    need(stat.S_ISSOCK(bus_info.st_mode) and bus_info.st_uid == os.geteuid(), 'DISPLAY_SCOPE_UNAVAILABLE')
    try: folder = Path(scope['profileDir']).lstat()
    except OSError as exc: raise Stop('SCOPE_UNAVAILABLE') from exc
    need(stat.S_ISDIR(folder.st_mode) and folder.st_uid == os.geteuid() and stat.S_IMODE(folder.st_mode) & 0o077 == 0, 'SCOPE_UNAVAILABLE')
    try: binary = Path(scope['binaryPath']).stat()
    except OSError as exc: raise Stop('FIREFOX_IDENTITY_UNAVAILABLE') from exc
    need(stat.S_ISREG(binary.st_mode), 'FIREFOX_IDENTITY_UNAVAILABLE')
    owned_file(scope['xauthority'], 4096, private=True)
    checked_xpi(scope['xpiPath'])
    return scope


def valid_argv(arguments, binary, profile):
    expected = [os.fsencode(binary), b'--new-instance', b'--profile', os.fsencode(profile), os.fsencode(LISTING)]
    return type(arguments) is list and arguments == expected


def process_start(pid, binary, profile):
    proc = Path('/proc') / str(pid)
    try:
        need(proc.stat().st_uid == os.geteuid() and os.path.realpath(os.readlink(proc / 'exe')) == binary,
             'FIREFOX_IDENTITY_UNAVAILABLE')
        executable, expected = (proc / 'exe').stat(), Path(binary).stat()
        need((executable.st_dev, executable.st_ino) == (expected.st_dev, expected.st_ino),
             'FIREFOX_IDENTITY_UNAVAILABLE')
        raw = (proc / 'cmdline').read_bytes()
        need(raw.endswith(b'\0') and valid_argv(raw[:-1].split(b'\0'), binary, profile), 'FIREFOX_IDENTITY_UNAVAILABLE')
        fields = (proc / 'stat').read_text(encoding='ascii').rsplit(')', 1)[1].split()
        need(len(fields) > 19 and fields[0] != 'Z', 'FIREFOX_IDENTITY_UNAVAILABLE')
        return fields[19]
    except (OSError, UnicodeError, IndexError) as exc:
        raise Stop('FIREFOX_IDENTITY_UNAVAILABLE') from exc


def native(arguments, seconds=2):
    try:
        child = subprocess.run([XDO, *arguments], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               check=False, timeout=seconds)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Stop('NATIVE_INPUT_UNAVAILABLE') from exc
    need(child.returncode == 0 and len(child.stdout) <= 1024, 'NATIVE_INPUT_UNAVAILABLE')
    return child.stdout.decode('utf-8', 'strict').strip()


def address_geometry(client, frame, target, toolbar, extents=None):
    """All rectangles are observed screen coordinates; extents are left/right/top/bottom."""
    def valid(r):
        return (type(r) is tuple and len(r) == 4 and all(type(v) is int for v in r)
                and r[2] > 0 and r[3] > 0 and all(abs(v) <= 32768 for v in r))
    if not all(valid(r) for r in (client, frame, target, toolbar)): return False
    x, y, w, h = client
    options = [client]
    if extents is not None:
        if (type(extents) is not tuple or len(extents) != 4 or
                any(type(v) is not int or v < 0 or v > 256 for v in extents)): return False
        left, right, top, bottom = extents
        options.append((x-left, y-top, w+left+right, h+top+bottom))
    if not any(all(abs(a-b) <= 2 for a,b in zip(frame, option)) for option in options): return False
    def inside(inner, outer):
        a,b,c,d=inner; e,f,g,h=outer
        return e <= a and f <= b and a+c <= e+g and b+d <= f+h
    return inside(target, toolbar) and inside(toolbar, client)


def address_client_geometry(window):
    """Parse bounded C-locale client geometry without retaining the window title."""
    need(type(window) is str and window.isascii() and window.isdecimal() and int(window) > 0,
         'ADDRESS_GEOMETRY_UNAVAILABLE')
    try:
        child = subprocess.run([XWININFO, '-id', window], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, check=False, timeout=2,
                               env={**os.environ, 'LC_ALL':'C'})
        need(child.returncode == 0 and len(child.stdout) <= 8192, 'ADDRESS_GEOMETRY_UNAVAILABLE')
        output = child.stdout.decode('utf-8', 'strict')
    except (OSError, UnicodeError, subprocess.TimeoutExpired) as exc:
        raise Stop('ADDRESS_GEOMETRY_UNAVAILABLE') from exc
    ids = re.findall(r'^xwininfo: Window id: (0x[0-9a-fA-F]{1,16})(?=\s|$)', output, re.MULTILINE)
    need(len(ids) == 1 and int(ids[0], 16) == int(window), 'ADDRESS_GEOMETRY_UNAVAILABLE')
    values = []
    for key in ('Absolute upper-left X', 'Absolute upper-left Y', 'Width', 'Height', 'Border width'):
        hits = re.findall(r'^\s*' + re.escape(key) + r':\s*(-?[0-9]{1,6})\s*$', output, re.MULTILINE)
        need(len(hits) == 1, 'ADDRESS_GEOMETRY_UNAVAILABLE')
        values.append(int(hits[0]))
    x, y, width, height, border = values
    visibility = re.findall(r'^\s*Map State:\s*(\S+)\s*$', output, re.MULTILINE)
    # xwininfo's absolute corner includes the client border; dimensions do not.
    need(len(visibility) == 1 and visibility[0] == 'IsViewable' and 0 <= border <= 256
         and 0 <= x + border <= 8192 and 0 <= y + border <= 8192
         and 0 < width <= 8192 and 0 < height <= 8192, 'ADDRESS_GEOMETRY_UNAVAILABLE')
    return (x + border, y + border, width, height)


def frame_extents(window):
    try:
        child = subprocess.run([XPROP, '-id', window, '_NET_FRAME_EXTENTS'], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, check=False, timeout=2)
        if child.returncode != 0 or len(child.stdout) > 1024: return None
        value = child.stdout.decode('ascii', 'strict').strip()
        match = re.fullmatch(r'_NET_FRAME_EXTENTS\(CARDINAL\) = ([0-9]+), ([0-9]+), ([0-9]+), ([0-9]+)', value)
        return tuple(int(v) for v in match.groups()) if match else None
    except (OSError, UnicodeError, ValueError, subprocess.TimeoutExpired):
        return None


def chooser_names(parent_title):
    need(type(parent_title) is str and 0 < len(parent_title) <= 256 and not any(ord(c) < 32 for c in parent_title),
         'NATIVE_CHOOSER_UNAVAILABLE')
    cue = 'Select manifest.json file or .xpi/.zip archive'
    return {cue, cue + ' - ' + parent_title}


def transient_for(window, parent):
    try:
        child = subprocess.run([XPROP, '-id', window, 'WM_TRANSIENT_FOR'], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, check=False, timeout=2)
        if child.returncode != 0 or len(child.stdout) > 1024: return False
        value = child.stdout.decode('ascii', 'strict').strip()
        match = re.fullmatch(r'WM_TRANSIENT_FOR\(WINDOW\): window id # (0x[0-9a-fA-F]+)', value)
        return bool(match and int(match.group(1), 16) == int(parent))
    except (OSError, UnicodeError, ValueError, subprocess.TimeoutExpired):
        return False


def chooser_atom_property(window, property_name):
    if property_name not in ('_NET_WM_WINDOW_TYPE', '_NET_WM_STATE'): return None
    try:
        child = subprocess.run([XPROP, '-id', window, property_name], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, check=False, timeout=2)
        if child.returncode != 0 or len(child.stdout) > 1024: return None
        value = child.stdout.decode('ascii', 'strict').strip()
        match = re.fullmatch(re.escape(property_name) + r'\(ATOM\) = (_[A-Z0-9_]+(?:, _[A-Z0-9_]+)*)', value)
        if not match: return None
        atoms = match[1].split(', ')
        return frozenset(atoms) if len(atoms) == len(set(atoms)) and len(atoms) <= 16 else None
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return None


def select_card(cards, expected_path):
    """Input is a bounded private list of same-card AX observations."""
    matches = []
    for card in cards:
        if not isinstance(card, dict) or set(card) != {'name', 'extensionId', 'location', 'uuid', 'manifestUrl', 'temporary'}:
            continue
        if card['temporary'] is True and identity.qualified_card(card['name'], card['extensionId'],
                card['location'], expected_path, card['uuid'], card['manifestUrl']):
            matches.append(card['uuid'])
    need(len(matches) == 1 and len(cards) == 1, 'TEMPORARY_CARD_UNAVAILABLE')
    return matches[0]


def primary_action(name):
    return name == identity.EXTENSION_NAME


def picker_location_owned(captured, selected, dialog, ancestors, window, foreground, transient):
    return (captured is not None and selected == captured and window == foreground
            and transient is True and any(parent is dialog or parent == dialog for parent in ancestors))


class Driver:
    def __init__(self, scope, ax):
        self.scope, self.ax, self.pid = scope, ax, scope['firefoxPid']
        self.start = process_start(self.pid, scope['binaryPath'], scope['profileDir'])
        self.xpi_signature = checked_xpi(scope['xpiPath'])
        self.expires = time.monotonic() + 100
        self.popup_uri = None

    def bound_window(self):
        need(time.monotonic() < self.expires, 'JOURNEY_DEADLINE')
        need(process_start(self.pid, self.scope['binaryPath'], self.scope['profileDir']) == self.start,
             'FIREFOX_IDENTITY_CHANGED')
        active = native(['getactivewindow'])
        focused = native(['getwindowfocus'])
        need(active.isascii() and active.isdecimal() and int(active) > 0 and active == focused
             and native(['getwindowpid', active]) == str(self.pid), 'FOREGROUND_FIREFOX_UNAVAILABLE')
        return active

    def key(self, key, window=None):
        current = self.bound_window()
        need(window is None or current == window, 'FOREGROUND_FIREFOX_CHANGED')
        native(['key', '--clearmodifiers', key])

    def type_text(self, value, window):
        need(self.bound_window() == window, 'FOREGROUND_FIREFOX_CHANGED')
        native(['type', '--clearmodifiers', '--', value], seconds=5)

    def shown(self, node):
        return node.get_state_set().contains(self.ax.StateType.SHOWING)

    def nodes(self, root):
        pending, total = [root], 0
        while pending:
            need(time.monotonic() < self.expires, 'JOURNEY_DEADLINE')
            node = pending.pop(); total += 1
            count = node.get_child_count()
            need(total <= MAX_NODES and 0 <= count <= 512, 'ACCESSIBILITY_TREE_UNAVAILABLE')
            yield node
            pending.extend(child for index in reversed(range(count))
                           if (child := node.get_child_at_index(index)) is not None)

    def roots(self):
        desktop = self.ax.get_desktop(0)
        need(desktop is not None and 0 <= desktop.get_child_count() <= 40, 'ACCESSIBILITY_BUS_UNAVAILABLE')
        owned = [app for i in range(desktop.get_child_count())
                 if (app := desktop.get_child_at_index(i)) is not None and app.get_process_id() == self.pid]
        need(len(owned) == 1, 'FIREFOX_ACCESSIBILITY_UNAVAILABLE')
        owned[0].clear_cache()
        return owned[0]

    def ancestors(self, node):
        for _ in range(24):
            if node is None:
                return
            yield node
            node = node.get_parent()

    def rect(self, node):
        component = node.get_component_iface()
        need(component is not None, 'ACCESSIBILITY_GEOMETRY_UNAVAILABLE')
        r = component.get_extents(self.ax.CoordType.SCREEN)
        need(0 <= r.x <= 8192 and 0 <= r.y <= 8192 and 0 < r.width <= 8192 and 0 < r.height <= 8192,
             'ACCESSIBILITY_GEOMETRY_UNAVAILABLE')
        return r

    def matches_window(self, node, window):
        for parent in self.ancestors(node):
            role = parent.get_role()
            if role not in {self.ax.Role.FRAME, self.ax.Role.WINDOW, self.ax.Role.DIALOG} or not self.shown(parent):
                continue
            if not parent.get_state_set().contains(self.ax.StateType.ACTIVE):
                continue
            try: r = self.rect(parent)
            except Stop: continue
            try: client = address_client_geometry(window)
            except Stop as exc: raise Stop('NATIVE_GEOMETRY_UNAVAILABLE') from exc
            frame = (r.x, r.y, r.width, r.height)
            if address_geometry(client, frame, client, client): return True
            if address_geometry(client, frame, client, client, frame_extents(window)): return True
        return False

    def matching(self, names, roles, root=None):
        return [node for node in self.nodes(self.roots() if root is None else root)
                if self.shown(node) and node.get_role() in roles and node.get_name() in names]

    def selected(self, names, roles):
        found = [n for n in self.matching(names, roles) if n.get_state_set().contains(self.ax.StateType.FOCUSED)]
        return found[0] if len(found) == 1 else None

    def await_value(self, fn, reason, seconds=5):
        end = time.monotonic() + seconds
        while True:
            value = fn()
            if value: return value
            need(time.monotonic() < end, reason)
            time.sleep(.15)

    def focus(self, names, roles, step='Tab', attempts=24, document=None, document_uri=None, debug_phase=None, required_window=None):
        for i in range(attempts + 1):
            window = self.bound_window()
            if required_window is not None:need(window==required_window,'FOREGROUND_FIREFOX_CHANGED')
            if document is not None and document_uri is None:
                need(self.popup()==(document,window),'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            if debug_phase is not None:
                observed = self.debugging_checked(debug_phase)
                need(observed == (document_uri, (document, window)), 'DEBUG_' + debug_phase + '_REPLACED')
            node = self.selected(names, roles)
            if (node is not None and self.matches_window(node, window) and self.bound_window() == window
                    and (document is None or self.document_ancestor(node) == document)):
                return node, window
            if i < attempts:
                if document is not None and document_uri is None:
                    need(self.popup()==(document,window),'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
                if debug_phase is not None:
                    need(self.debugging_checked(debug_phase) == (document_uri, (document, window)),
                         'DEBUG_' + debug_phase + '_REPLACED')
                self.key(step, window=window); time.sleep(.10)
        raise Stop('NAMED_KEY_FOCUS_UNAVAILABLE')

    def chrome_panel(self, node):
        panel_roles = {getattr(self.ax.Role, name) for name in ('PANEL', 'POPUP_MENU', 'MENU') if hasattr(self.ax.Role, name)}
        panels, frame = [], None
        for parent in self.ancestors(node):
            if parent.get_role() == self.ax.Role.FRAME: frame = parent; break
            if parent is not node and parent.get_role() in panel_roles and self.shown(parent): panels.append(parent)
        if frame is None: return False
        try:
            f, item = self.rect(frame), self.rect(node)
            return any((lambda p: p.width < f.width and p.height < f.height and
                        f.x <= p.x <= item.x and f.y <= p.y <= item.y and
                        item.x + item.width <= p.x + p.width <= f.x + f.width and
                        item.y + item.height <= p.y + p.height <= f.y + f.height)(self.rect(panel)) for panel in panels)
        except Stop: return False

    def activate(self, captured, names, roles, document=None, document_uri=None, chrome=False, panel=False, debug_phase=None, source_check=False):
        previous, window = captured
        need(self.bound_window() == window, 'FOREGROUND_FIREFOX_CHANGED')
        matches = self.matching(names, roles)
        current = self.selected(names, roles)
        need(len(matches) == 1 and current is not None and current == previous and current == matches[0] and self.matches_window(current, window),
             'NAMED_ACTION_BINDING_UNAVAILABLE')
        if chrome:
            need(self.document_ancestor(current) is None, 'TOOLBAR_BINDING_UNAVAILABLE')
        if panel:
            need(self.chrome_panel(current), 'TOOLBAR_BINDING_UNAVAILABLE')
        if source_check:self.chrome_source(current,panel)
        if document is not None:
            if document_uri in DEBUGGING_URLS:
                observation = self.debugging_checked(debug_phase)
                need(observation == (document_uri, (document, window)), 'DEBUG_' + debug_phase + '_REPLACED')
                binding = observation[1]
            else:
                binding = self.popup() if document_uri is None else self.document(document_uri)
            need(binding == (document, window) and self.document_ancestor(current) == document,
                 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        self.key('Return', window=window)

    def observe_chrome_focus(self, captured, names, roles, *, panel=False):
        previous,window=captured
        need(self.bound_window()==window, 'FOREGROUND_FIREFOX_CHANGED')
        matches=self.matching(names,roles);current=self.selected(names,roles)
        need(len(matches)==1 and current is not None and current==previous and current==matches[0]
             and self.matches_window(current,window), 'NAMED_ACTION_BINDING_UNAVAILABLE')
        need(self.document_ancestor(current) is None,'TOOLBAR_BINDING_UNAVAILABLE')
        if panel:need(self.chrome_panel(current),'TOOLBAR_BINDING_UNAVAILABLE')
        self.chrome_source(current,panel)
        need(self.bound_window()==window,'FOREGROUND_FIREFOX_CHANGED')

    def chrome_source(self, current, panel):
        try:
            a=current.get_attributes()
            need(type(a) is dict,'TOOLBAR_SOURCE_MARKER_UNAVAILABLE')
            if panel:
                classes=a.get('class') or ''
                need(a.get('id')=='listing-preview_kareero_org-BAP' and type(classes) is str
                     and {'unified-extensions-item-action-button','webextension-browser-action'}.issubset(set(classes.split()))
                     and 'unified-extensions-item-menu-button' not in classes.split(),'TOOLBAR_SOURCE_MARKER_UNAVAILABLE')
            else:
                need(a.get('id')=='unified-extensions-button','TOOLBAR_SOURCE_MARKER_UNAVAILABLE')
                toolbars=[]
                for ancestor in self.ancestors(current):
                    if hasattr(self.ax.Role,'TOOL_BAR') and ancestor.get_role()==self.ax.Role.TOOL_BAR and self.shown(ancestor):
                        attrs=ancestor.get_attributes()
                        if type(attrs) is dict and attrs.get('id')=='nav-bar':toolbars.append(ancestor)
                need(len(toolbars)==1,'TOOLBAR_SOURCE_MARKER_UNAVAILABLE')
        except Stop:raise
        except Exception:raise Stop('TOOLBAR_SOURCE_MARKER_UNAVAILABLE') from None

    def assert_popup_focus(self, bound):
        need(self.popup()==bound,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        document,window=bound
        focused=[n for n in self.nodes(document) if self.shown(n) and
                 n.get_state_set().contains(self.ax.StateType.FOCUSED)]
        need(len(focused)==1 and self.document_ancestor(focused[0])==document
             and self.matches_window(focused[0],window) and self.bound_window()==window
             and self.popup()==bound,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')

    def mark_popup_progress(self, value):
        callback=getattr(self,'popup_progress',None)
        if callback is not None:callback(value)

    def address_bar(self):
        window = self.bound_window()
        roles = {self.ax.Role.ENTRY, self.ax.Role.TEXT}
        if hasattr(self.ax.Role, 'COMBO_BOX'): roles.add(self.ax.Role.COMBO_BOX)
        focused = [n for n in self.nodes(self.roots()) if self.shown(n) and n.get_role() in roles
                   and n.get_state_set().contains(self.ax.StateType.FOCUSED)]
        need(len(focused) > 0, 'ADDRESS_FOCUS_MISSING')
        need(len(focused) == 1, 'ADDRESS_FOCUS_DUPLICATE')
        node = focused[0]
        def attributes(item):
            try: return item.get_attributes()
            except Exception: return None
        attrs = attributes(node)
        need(type(attrs) is dict and attrs.get('id') == 'urlbar-input', 'ADDRESS_TARGET_UNAVAILABLE')
        need(self.document_ancestor(node) is None, 'ADDRESS_TARGET_UNAVAILABLE')
        chain = list(self.ancestors(node))
        toolbar_roles = {getattr(self.ax.Role, name) for name in ('TOOL_BAR',) if hasattr(self.ax.Role, name)}
        toolbars = [n for n in chain if n.get_role() in toolbar_roles and self.shown(n)
                    and type(attributes(n)) is dict and attributes(n).get('id') == 'nav-bar']
        frames = [n for n in chain if n.get_role() == self.ax.Role.FRAME and self.shown(n)
                  and n.get_state_set().contains(self.ax.StateType.ACTIVE)]
        need(len(toolbars) == 1 and len(frames) == 1 and chain.index(toolbars[0]) < chain.index(frames[0]),
             'ADDRESS_FRAME_UNAVAILABLE')
        client = address_client_geometry(window)
        def box(n):
            r=self.rect(n)
            return (r.x,r.y,r.width,r.height)
        try: frame, target, toolbar = box(frames[0]), box(node), box(toolbars[0])
        except Stop as exc: raise Stop('ADDRESS_GEOMETRY_UNAVAILABLE') from exc
        exact = address_geometry(client, frame, target, toolbar)
        need(exact or address_geometry(client, frame, target, toolbar, frame_extents(window)),
             'ADDRESS_GEOMETRY_UNAVAILABLE')
        need(self.bound_window() == window, 'FOREGROUND_FIREFOX_CHANGED')
        return node, window

    def goto(self, url):
        self.key('ctrl+l')
        end = time.monotonic() + 5
        while True:
            try:
                captured = self.address_bar()
                break
            except Stop as exc:
                if str(exc) != 'ADDRESS_FOCUS_MISSING' or time.monotonic() >= end: raise
                time.sleep(.15)
        need(self.address_bar() == captured, 'ADDRESS_TARGET_UNAVAILABLE')
        self.type_text(url, captured[1])
        need(self.address_bar() == captured, 'ADDRESS_TARGET_UNAVAILABLE')
        self.key('Return', window=captured[1])

    def document_ancestor(self, node):
        return next((p for p in self.ancestors(node) if p.get_role() == self.ax.Role.DOCUMENT_WEB), None)

    def documents(self, uri):
        found = []
        for node in self.nodes(self.roots()):
            if node.get_role() == self.ax.Role.DOCUMENT_WEB and self.shown(node):
                document = node.get_document_iface()
                if document is not None and document.get_document_attribute_value('DocURL') == uri:
                    found.append(node)
        return found

    def document(self, uri):
        window = self.bound_window(); documents = self.documents(uri)
        if len(documents) != 1 or not self.matches_window(documents[0], window): return None
        return (documents[0], window) if self.bound_window() == window else None

    def support_inventory(self):
        """One owned Add-ons heading and complete native table; no raw output."""
        bound=self.document(SUPPORT_URL)
        if bound is None:return None
        doc,window=bound
        try:
            if not hasattr(self.ax,'Table') or not hasattr(self.ax.StateType,'DEFUNCT'):return None
            def valid(n):
                state=n.get_state_set()
                return state is not None and not state.contains(self.ax.StateType.DEFUNCT)
            if not valid(doc) or not self.shown(doc):return None
            def direct(parent,child):
                count=parent.get_child_count()
                return type(count) is int and 0<=count<=512 and child.get_parent()==parent and sum(1 for i in range(count) if parent.get_child_at_index(i)==child)==1
            def connected(node):
                for depth in range(24):
                    if node==doc:return True
                    parent=node.get_parent()
                    if parent is None or not valid(node) or not direct(parent,node):return False
                    node=parent
                return False
            def text_value(cell):
                value=cell.get_name()
                if value:return value
                count=cell.get_child_count()
                if count==0:return ''
                if count!=1:return None
                child=cell.get_child_at_index(0)
                if child is None or not valid(child) or not direct(cell,child) or child.get_child_count()!=0:return None
                return child.get_name()
            def visible_value(cell,index):
                if not self.shown(cell):return False
                if index==4:return True # location content is deliberately unread
                name=cell.get_name();count=cell.get_child_count()
                if count==0:return bool(name)
                if count!=1:return False
                child=cell.get_child_at_index(0)
                if child is None or not valid(child) or not direct(cell,child) or not self.shown(child) or child.get_child_count()!=0:return False
                value=child.get_name()
                return bool(value) and (not name or name==value)
            headings=[]
            for n in self.nodes(doc):
                a=n.get_attributes()
                if type(a) is not dict:return None
                if a.get('id')=='addons':headings.append(n)
            if len(headings)!=1:return None
            heading=headings[0];a=heading.get_attributes()
            if a.get('tag')!='h2' or heading.get_name()!='Add-ons' or not self.shown(heading) or not valid(heading) or not connected(heading):return None
            parent=heading.get_parent();count=parent.get_child_count()
            positions=[i for i in range(count) if parent.get_child_at_index(i)==heading]
            if len(positions)!=1 or positions[0]+1>=count:return None
            table=parent.get_child_at_index(positions[0]+1)
            if table is None or not direct(parent,table) or not valid(table) or not self.shown(table) or not connected(table):return None
            a=table.get_attributes()
            if type(a) is not dict or a.get('tag')!='table':return None
            interface=table.get_table_iface()
            if interface is None:return None
            row_count=self.ax.Table.get_n_rows(interface);cols=self.ax.Table.get_n_columns(interface)
            if type(row_count) is not int or not 2<=row_count<=129 or cols!=6:return None
            headers=[];header_row=None
            for j,expected in enumerate(('Name','Type','Version','Enabled','Location','ID')):
                cell=self.ax.Table.get_accessible_at(interface,0,j)
                if cell is None or not valid(cell) or text_value(cell)!=expected:return None
                attrs=cell.get_attributes()
                if type(attrs) is not dict or attrs.get('tag')!='th':return None
                if header_row is None:header_row=cell.get_parent()
                if header_row is None or cell.get_parent()!=header_row or not direct(header_row,cell) or header_row.get_child_at_index(j)!=cell:return None
                headers.append(cell)
            if not valid(header_row) or header_row.get_child_count()!=6:return None
            hp=header_row.get_parent();ha=header_row.get_attributes()
            if type(ha) is not dict or ha.get('tag')!='tr' or hp is None or not direct(hp,header_row):return None
            if hp != table:
                pa=hp.get_attributes()
                if type(pa) is not dict or pa.get('tag')!='thead' or not valid(hp) or not direct(table,hp):return None
            def row_parent_valid(row):
                p=row.get_parent()
                if p is None or not valid(row) or not direct(p,row):return False
                if p==table:return True
                attrs=p.get_attributes()
                return (type(attrs) is dict and attrs.get('tag')=='tbody' and attrs.get('id')=='addons-tbody'
                        and valid(p) and direct(table,p))
            rows=[];bindings=[];candidate_visible=[]
            for i in range(1,row_count):
                cells=[self.ax.Table.get_accessible_at(interface,i,j) for j in range(6)]
                if any(c is None or not valid(c) for c in cells):return None
                row=cells[0].get_parent()
                if row is None or not row_parent_valid(row) or any(row==old[0] for old in bindings) or row.get_child_count()!=6:return None
                a=row.get_attributes()
                if type(a) is not dict or a.get('tag')!='tr':return None
                values=[]
                for j,cell in enumerate(cells):
                    attrs=cell.get_attributes()
                    if type(attrs) is not dict or attrs.get('tag')!='td' or not direct(row,cell) or row.get_child_at_index(j)!=cell:return None
                    if j==4:values.append(None);continue
                    value=text_value(cell)
                    if type(value) is not str or len(value)>4096 or not value:return None
                    values.append(value)
                rows.append(values);bindings.append((row,*cells))
                candidate_visible.append(self.shown(row) and all(visible_value(c,j) for j,c in enumerate(cells)))
            candidates=[i for i,v in enumerate(rows) if v[0]==identity.EXTENSION_NAME or v[5]==identity.EXTENSION_ID]
            if not candidates:status='ABSENT'
            elif len(candidates)==1 and rows[candidates[0]][0]==identity.EXTENSION_NAME and rows[candidates[0]][1]=='extension' and rows[candidates[0]][2]=='0.1.0' and rows[candidates[0]][3]=='true' and rows[candidates[0]][5]==identity.EXTENSION_ID:
                if not candidate_visible[candidates[0]]:return None
                status='ACTIVE_MATCH'
            else:status='CONFLICT'
            # Rebind exact objects, values, complete table shape and document.
            if self.document(SUPPORT_URL)!=(doc,window) or not valid(doc) or not self.shown(doc) or not connected(heading) or not connected(table) or not direct(parent,heading) or heading.get_name()!='Add-ons' or parent.get_child_at_index(positions[0]+1)!=table:return None
            if not valid(header_row) or not direct(hp,header_row) or (hp!=table and (not valid(hp) or not direct(table,hp))):return None
            if table.get_table_iface()!=interface or self.ax.Table.get_n_rows(interface)!=row_count or self.ax.Table.get_n_columns(interface)!=6:return None
            for j,cell in enumerate(headers):
                ca=cell.get_attributes()
                if (type(ca) is not dict or ca.get('tag')!='th' or self.ax.Table.get_accessible_at(interface,0,j)!=cell or not valid(cell) or not direct(header_row,cell)
                        or header_row.get_child_at_index(j)!=cell or text_value(cell)!=('Name','Type','Version','Enabled','Location','ID')[j]):return None
            for i,(binding,values) in enumerate(zip(bindings,rows),1):
                row,*cells=binding
                if not row_parent_valid(row) or row.get_child_count()!=6:return None
                if status=='ACTIVE_MATCH' and i-1==candidates[0] and (not self.shown(row) or not all(visible_value(c,j) for j,c in enumerate(cells))):return None
                for j,(cell,value) in enumerate(zip(cells,values)):
                    ca=cell.get_attributes()
                    if type(ca) is not dict or ca.get('tag')!='td' or self.ax.Table.get_accessible_at(interface,i,j)!=cell or not valid(cell) or not direct(row,cell) or row.get_child_at_index(j)!=cell:return None
                    if j!=4 and text_value(cell)!=value:return None
            return status if self.document(SUPPORT_URL)==(doc,window) else None
        except Stop:raise
        except Exception:return None

    def bound_profile_uuid(self):
        window=self.bound_window();value=stable_profile_uuid(self.scope['profileDir'])
        need(self.bound_window()==window,'FOREGROUND_FIREFOX_CHANGED')
        return value

    def popup(self):
        if not self.popup_uri: return None
        bound = self.document(self.popup_uri)
        if bound is None: return None
        node, window = bound
        # A plain extension tab is not a toolbar panel. Require a showing
        # popup-like ancestor below the browser's active frame.
        listing = self.document(LISTING)
        if not listing or listing[1] != window or not self.matching({TITLE}, {self.ax.Role.HEADING}, root=listing[0]):
            return None
        panel_roles = {getattr(self.ax.Role, name) for name in ('PANEL', 'POPUP_MENU', 'MENU') if hasattr(self.ax.Role, name)}
        panels, frame = [], None
        for parent in self.ancestors(node):
            if parent.get_role() == self.ax.Role.FRAME: frame = parent; break
            if parent is not node and parent.get_role() in panel_roles and self.shown(parent): panels.append(parent)
        if frame is None: return None
        try:
            frame_rect, doc_rect = self.rect(frame), self.rect(node)
            for panel in panels:
                if any(parent == panel for parent in self.ancestors(listing[0])): continue
                p = self.rect(panel)
                if (p.width < frame_rect.width and p.height < frame_rect.height and
                    frame_rect.x <= p.x <= doc_rect.x and frame_rect.y <= p.y <= doc_rect.y and
                    doc_rect.x + doc_rect.width <= p.x + p.width <= frame_rect.x + frame_rect.width and
                    doc_rect.y + doc_rect.height <= p.y + p.height <= frame_rect.y + frame_rect.height):
                    return (node, window) if self.bound_window() == window else None
        except Stop: return None
        return None

    def text(self, root):
        values = []
        for node in self.nodes(root):
            if self.shown(node):
                name = node.get_name()
                if name:
                    need(len(name) <= 4096, 'ACCESSIBILITY_TREE_UNAVAILABLE')
                    values.append(name.strip())
        return values

    def card_candidates(self, document):
        heading_roles = {self.ax.Role.HEADING, self.ax.Role.LABEL, self.ax.Role.TEXT}
        if hasattr(self.ax.Role, 'STATIC'): heading_roles.add(self.ax.Role.STATIC)
        headings = self.matching({identity.EXTENSION_NAME}, heading_roles, root=document)
        need(len(headings) <= 1, 'TEMPORARY_CARD_UNAVAILABLE')
        cards = []
        for heading in headings:
            card = None
            for parent in self.ancestors(heading):
                if parent == document: break
                if parent.get_role() == self.ax.Role.LIST_ITEM: card = parent; break
            if card is None or len(self.matching({'Remove'}, {self.ax.Role.PUSH_BUTTON}, root=card)) != 1: continue
            # A common ancestor's text cannot establish which section owns the card.
            section_roles = {getattr(self.ax.Role, name) for name in ('SECTION', 'PANEL', 'GROUPING')
                             if hasattr(self.ax.Role, name)}
            header_roles = heading_roles | {getattr(self.ax.Role, name) for name in ('TOGGLE_BUTTON',)
                                            if hasattr(self.ax.Role, name)}
            list_role = getattr(self.ax.Role, 'LIST', None)
            owned_list, in_section = None, False
            for parent in self.ancestors(card.get_parent()):
                if parent == document: break
                role = parent.get_role()
                if role == list_role and list_role is not None:
                    if owned_list is not None: break
                    owned_list = parent
                if role not in section_roles: continue
                # The closest explicit section must itself expose the header and
                # a unique list. Collapsed or competing section boundaries fail closed.
                if owned_list is None: break
                count = parent.get_child_count()
                need(0 <= count <= 512, 'ACCESSIBILITY_TREE_UNAVAILABLE')
                children = [parent.get_child_at_index(i) for i in range(count)]
                headers = [n for n in children if n is not None and self.shown(n)
                           and n.get_role() in header_roles
                           and re.fullmatch(r'Temporary Extensions \([1-9][0-9]*\)', n.get_name() or '')]
                section_nodes = [n for n in self.nodes(parent) if self.shown(n)]
                lists = [n for n in section_nodes if n.get_role() == list_role]
                list_nodes = list(self.nodes(owned_list))
                outside = [n for n in section_nodes if n not in list_nodes and n not in headers and n != parent]
                competing = any(n.get_role() == self.ax.Role.HEADING or
                                re.fullmatch(r'.*Extensions \([0-9]+\)', n.get_name() or '')
                                for n in outside)
                in_section = len(headers) == 1 and len(lists) == 1 and lists[0] == owned_list and not competing
                break
            if not in_section: continue
            labels = ('Extension ID', 'Location', 'Internal UUID', 'Manifest URL')
            def field(label, predicate):
                label_nodes = [n for n in self.nodes(card) if self.shown(n) and n.get_name() == label]
                if len(label_nodes) != 1: return None
                for parent in self.ancestors(label_nodes[0].get_parent()):
                    if parent == card: break
                    values = self.text(parent)
                    if values.count(label) != 1 or any(other in values for other in labels if other != label): continue
                    matches = [v for v in values if predicate(v)]
                    if len(matches) == 1: return matches[0]
                return None
            ext = field('Extension ID', lambda v: v == identity.EXTENSION_ID)
            path = field('Location', lambda v: v == self.scope['xpiPath'])
            uuid = field('Internal UUID', lambda v: bool(re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', v)))
            manifest = field('Manifest URL', lambda v: v.startswith('moz-extension://') and v.endswith('/manifest.json'))
            if all((ext, path, uuid, manifest)):
                cards.append({'name':identity.EXTENSION_NAME, 'extensionId':ext, 'location':path,
                              'uuid':uuid, 'manifestUrl':manifest, 'temporary':True})
        return cards

    def source_anchored_card(self, document):
        """Strict alternate proof; returns private AX bindings or None."""
        self.source_card_step = None
        self.source_body_item = None
        self.source_body_condition = None
        step = 'ANCHOR_LOOKUP'
        allowed_wrapper_ids = []
        def proof(condition): need(condition, 'TEMPORARY_CARD_UNAVAILABLE')
        def attrs(node):
            value = node.get_attributes()
            proof(type(value) is dict)
            return value
        def tag(node, name, classes=()):
            a = attrs(node); tokens = a.get('class') or ''
            return a.get('tag') == name and type(tokens) is str and set(classes).issubset(set(tokens.split()))
        def children(node):
            count=node.get_child_count();proof(0 <= count <= 512)
            result=[node.get_child_at_index(i) for i in range(count)]
            proof(all(n is not None and n.get_parent() == node for n in result))
            return result
        def chain(node, ancestor):
            result=[]
            for entry in self.ancestors(node):
                proof(self.shown(entry))
                a=attrs(entry)
                if entry != ancestor:
                    node_id=a.get('id')
                    proof((not node_id or any(entry == node and node_id == expected for node,expected in allowed_wrapper_ids))
                          and entry.get_role() != self.ax.Role.DOCUMENT_WEB)
                result.append(entry)
                if entry == ancestor:return tuple(result)
                parent=entry.get_parent(); proof(parent is not None)
                count=parent.get_child_count(); proof(0 <= count <= 512)
                proof(sum(1 for i in range(count) if parent.get_child_at_index(i) == entry) == 1)
            proof(False)
        try:
            nodes=list(self.nodes(document))
            anchors=[n for n in nodes if attrs(n).get('id') == 'debug-target-pane-temporaryExtension']
            proof(len(anchors) == 1); anchor=anchors[0]
            step = 'ANCHOR_TARGET'
            proof(self.shown(document) and document.get_role() == self.ax.Role.DOCUMENT_WEB)
            proof(self.shown(anchor) and anchor != document and tag(anchor,'div',('debug-target-pane__collapsable','qa-debug-target-pane__collapsable')))
            step = 'ANCHOR_ANCESTRY'
            reached=False; seen_mount=False
            for entry in self.ancestors(anchor):
                if entry == document:
                    reached=True; break
                proof(self.shown(entry) and entry.get_role() != self.ax.Role.DOCUMENT_WEB)
                if entry != anchor:
                    a=attrs(entry); node_id=a.get('id')
                    if node_id == 'mount':
                        proof(not seen_mount and a.get('tag') == 'div'); seen_mount=True
                    else: proof(not node_id)
                parent=entry.get_parent(); proof(parent is not None and entry in children(parent))
            proof(reached)
            step = 'LIST_LOOKUP'
            # Search only for competing source markers. Do not treat generic
            # lists or incidental child-parent relationships as this proof.
            branch=list(self.nodes(anchor)); markers=[]
            for n in branch:
                a=attrs(n); node_id=a.get('id') or ''; classes=a.get('class') or ''
                proof(type(node_id) is str and type(classes) is str)
                if n != anchor: proof(not node_id.startswith('debug-target-pane-'))
                if 'qa-debug-target-list' in classes.split(): markers.append(n)
            proof(len(markers) == 1); listing=markers[0]
            step = 'LIST_TARGET'
            proof(self.shown(listing) and tag(listing,'ul',('debug-target-list','qa-debug-target-list'))
                  and listing.get_role() == self.ax.Role.LIST)
            step = 'LIST_ANCESTRY'
            count=anchor.get_child_count();proof(0 <= count <= 512)
            proof(listing.get_parent() == anchor and
                  sum(1 for i in range(count) if anchor.get_child_at_index(i) == listing) == 1)
            chain(listing,anchor)
            step = 'ITEM'
            items=children(listing)
            proof(len(items) == 1 and self.shown(items[0]) and items[0].get_role() == self.ax.Role.LIST_ITEM
                  and tag(items[0],'li',('debug-target-item__list-item',)))
            item=items[0]; chain(item,anchor)
            step = 'BODY'
            self.source_body_item = item
            body_condition = 'CHILD_SCAN'
            # Gecko may flatten any of the default moz-card shadow wrappers.
            # Admit only an ordered, unique subsequence of source structures.
            wrapper_specs=(('moz-card',None,None), ('article',None,'moz-card'),
                           ('div','moz-card-details',None), ('div','content',None),
                           ('slot',None,None))
            cursor=item; wrappers=[]; last_rank=-1; item_equivalent=False
            while True:
                body_condition = 'CHILD_SCAN'
                count=cursor.get_child_count();proof(0 <= count <= 512)
                candidates=[]
                for i in range(count):
                    node=cursor.get_child_at_index(i);proof(node is not None)
                    a=attrs(node); name=a.get('tag'); node_id=a.get('id') or ''; classes=a.get('class') or ''
                    proof(type(node_id) is str and type(classes) is str)
                    tokens=set(classes.split())
                    if tokens.intersection({'debug-target-item','qa-debug-target-item'}):
                        candidates.append((node,5))
                    elif name == 'moz-card': candidates.append((node,0))
                    elif name == 'article' or 'moz-card' in tokens: candidates.append((node,1))
                    elif node_id == 'moz-card-details': candidates.append((node,2))
                    elif node_id == 'content': candidates.append((node,3))
                    elif name == 'slot': candidates.append((node,4))
                body_condition = 'CANDIDATE_COUNT'
                if not candidates:
                    # No source body may exist anywhere in the owned item.
                    # The cursor is the item itself or an already-proved
                    # vendor wrapper; all source witnesses below remain direct.
                    for entry in self.nodes(item):
                        a=attrs(entry); node_id=a.get('id') or ''; classes=a.get('class') or ''
                        proof(type(node_id) is str and type(classes) is str)
                        proof(not set(classes.split()).intersection({'debug-target-item','qa-debug-target-item'}))
                        if entry != item:
                            proof(not node_id.startswith('debug-target-pane-')
                                  and 'qa-debug-target-list' not in classes.split()
                                  and a.get('tag') not in ('ul','li')
                                  and entry.get_role() not in (self.ax.Role.DOCUMENT_WEB,self.ax.Role.LIST,self.ax.Role.LIST_ITEM))
                    body=cursor;item_equivalent=True;break
                proof(len(candidates) == 1); node,rank=candidates[0]
                body_condition = 'CANDIDATE_VISIBILITY'
                proof(self.shown(node))
                body_condition = 'CANDIDATE_PARENT'
                proof(node.get_parent() == cursor)
                body_condition = 'CANDIDATE_ORDER'
                proof(rank > last_rank)
                if rank == 5:
                    body_condition = 'BODY_ATTRIBUTES'
                    proof(tag(node,'div',('debug-target-item','qa-debug-target-item')) and not attrs(node).get('id'))
                    body=node; break
                expected_tag,expected_id,expected_class=wrapper_specs[rank]; a=attrs(node)
                body_condition = 'WRAPPER_ATTRIBUTES'
                proof(a.get('tag') == expected_tag and (a.get('id') or None) == expected_id
                      and (not expected_class or expected_class in (a.get('class') or '').split()))
                body_condition = 'WRAPPER_NAMED'
                proof(not node.get_name())
                if rank == 0:
                    body_condition = 'HOST_TYPE'; proof(a.get('type') in (None,'','default'))
                if rank == 4:
                    body_condition = 'SLOT_NAME'; proof(not a.get('name'))
                if expected_id: allowed_wrapper_ids.append((node,expected_id))
                wrappers.append(node); last_rank=rank; cursor=node
            body_condition = 'BODY_CHAIN'
            chain(body,anchor)
            step = 'NAME'
            body_nodes=[n for n in self.nodes(body) if self.shown(n)]
            title_marks=[n for n in body_nodes if tag(n,'span',('debug-target-item__name',))]
            proof(len(title_marks) == 1 and title_marks[0].get_parent() == body)
            title=title_marks[0]; chain(title,anchor)
            title_children=[n for n in children(title) if self.shown(n) and n.get_name() == identity.EXTENSION_NAME]
            named=[n for n in body_nodes if n.get_name() == identity.EXTENSION_NAME]
            proof((title.get_name() == identity.EXTENSION_NAME or len(title_children) == 1) and
                  len(title_children) <= 1 and all(n == title or n in title_children for n in named))
            if title_children:
                static_roles={getattr(self.ax.Role, name) for name in ('STATIC','TEXT') if hasattr(self.ax.Role,name)}
                proof(title_children[0].get_role() in static_roles)
                chain(title_children[0],anchor)
            step = 'REMOVE'
            removes=[n for n in body_nodes if n.get_role() == self.ax.Role.PUSH_BUTTON and n.get_name() == 'Remove']
            remove_marks=[n for n in body_nodes if tag(n,'button',('qa-temporary-extension-remove-button',))]
            proof(len(removes) == 1 and remove_marks == removes)
            remove=removes[0]; chain(remove,anchor)
            action_sections=[n for n in self.ancestors(remove) if n != remove and n != body and
                             tag(n,'section',('debug-target-item__additional_actions',))]
            proof(len(action_sections) == 1 and action_sections[0].get_parent() == body)
            step = 'DETAIL'
            detail=[n for n in children(body) if self.shown(n) and tag(n,'section',('debug-target-item__detail',))]
            proof(len(detail) == 1); detail=detail[0]; chain(detail,anchor)
            dls=[n for n in children(detail) if self.shown(n) and tag(n,'dl')]
            proof(len(dls) == 1); dl=dls[0]; chain(dl,anchor)
            labels={'extensionId':'Extension ID','location':'Location','uuid':'Internal UUID','manifestUrl':'Manifest URL'}
            values={}; bindings=[]; expected_terms={}
            for key, label in labels.items():
                step = {'extensionId':'FIELD_ID','location':'FIELD_LOCATION','uuid':'FIELD_UUID','manifestUrl':'FIELD_MANIFEST'}[key]
                terms=[n for n in body_nodes if n.get_name() == label]
                proof(len(terms) == 1); term=terms[0]; expected_terms[key]=term
                proof(tag(term,'dt',('fieldpair__title',)))
                pair=term.get_parent(); proof(pair is not None and pair.get_parent() == dl and tag(pair,'div',('fieldpair',)))
                direct_pair=children(pair)
                descriptions=[n for n in direct_pair if self.shown(n) and tag(n,'dd',('fieldpair__description',))]
                proof(len(direct_pair) == 2 and term in direct_pair and len(descriptions) == 1)
                desc=descriptions[0]
                leaves=[n for n in self.nodes(desc) if self.shown(n) and n.get_child_count() == 0 and n.get_name()]
                proof(len(leaves) == 1 and len(leaves[0].get_name()) <= 4096)
                leaf=leaves[0]; chain(term,anchor); chain(leaf,anchor)
                values[key]=leaf.get_name(); bindings.extend((pair,term,desc,leaf))
            if item_equivalent:
                # No generic/unmarked wrapper may supply a witness. Source
                # relationships above are direct; inspect every owned witness
                # chain for editable or foreign interactive ancestors.
                step = 'IDENTITY'
                all_item_nodes=[n for n in self.nodes(item) if self.shown(n)]
                proof([n for n in all_item_nodes if tag(n,'span',('debug-target-item__name',))] == [title])
                proof(all(n == title or n in title_children for n in all_item_nodes if n.get_name() == identity.EXTENSION_NAME))
                proof([n for n in all_item_nodes if tag(n,'button',('qa-temporary-extension-remove-button',))] == [remove])
                proof([n for n in all_item_nodes if n.get_role() == self.ax.Role.PUSH_BUTTON and n.get_name() == 'Remove'] == [remove])
                for key,label in labels.items():proof([n for n in all_item_nodes if n.get_name() == label] == [expected_terms[key]])
                proof(hasattr(self.ax,'StateType') and hasattr(self.ax.StateType,'EDITABLE'))
                blocked_roles={getattr(self.ax.Role,k) for k in ('ENTRY','PASSWORD_TEXT','COMBO_BOX',
                    'PUSH_BUTTON','PUSH_BUTTON_MENU','TOGGLE_BUTTON','CHECK_BOX','RADIO_BUTTON','MENU_ITEM')
                    if hasattr(self.ax.Role,k)}
                endpoints=[title,*title_children,remove,detail,dl,*bindings]
                for endpoint in endpoints:
                    reached=False
                    for node in self.ancestors(endpoint):
                        state=node.get_state_set();proof(state is not None and not state.contains(self.ax.StateType.EDITABLE))
                        if node != remove:proof(node.get_role() not in blocked_roles)
                        if node == item:reached=True;break
                    proof(reached)
            candidate={'name':identity.EXTENSION_NAME,'extensionId':values['extensionId'],
                       'location':values['location'],'uuid':values['uuid'],'manifestUrl':values['manifestUrl'],
                       'temporary':True}
            step = 'IDENTITY'
            select_card([candidate],self.scope['xpiPath'])
            return candidate,(anchor,listing,item,*wrappers,body,title,*title_children,remove,action_sections[0],detail,dl,*bindings)
        except Stop as exc:
            if str(exc) != 'TEMPORARY_CARD_UNAVAILABLE': raise
            self.source_card_step = step
            if step == 'BODY': self.source_body_condition = body_condition
            return None
        except Exception:
            self.source_card_step = step
            if step == 'BODY': self.source_body_condition = body_condition
            return None

    def source_body_diagnostic(self, item, condition):
        """Fixed, bounded topology only; never returns AX names or attributes."""
        result={'condition':condition, 'bodyMarker':'UNAVAILABLE', 'pathStatus':'UNAVAILABLE', 'path':[]}
        allowed_conditions={'CHILD_SCAN','CANDIDATE_COUNT','CANDIDATE_VISIBILITY','CANDIDATE_PARENT',
                            'CANDIDATE_ORDER','BODY_ATTRIBUTES','WRAPPER_ATTRIBUTES','WRAPPER_NAMED',
                            'HOST_TYPE','SLOT_NAME','BODY_CHAIN'}
        if condition not in allowed_conditions or item is None:return None
        try:
            pending=[(item,None)]; observed=[]; markers=[]
            while pending:
                need(time.monotonic() < self.expires, 'JOURNEY_DEADLINE')
                node,parent_index=pending.pop()
                if len(observed) >= 128 or any(node == old[0] for old in observed):return result
                a=node.get_attributes()
                if type(a) is not dict or type(a.get('class') or '') is not str:return result
                idx=len(observed);observed.append((node,parent_index,a))
                tokens=set((a.get('class') or '').split())
                if a.get('tag') == 'div' and {'debug-target-item','qa-debug-target-item'}.issubset(tokens):markers.append(idx)
                count=node.get_child_count()
                if type(count) is not int or not 0 <= count <= 128:return result
                children=[node.get_child_at_index(i) for i in range(count)]
                if any(child is None for child in children):return result
                pending.extend((child,idx) for child in reversed(children))
            result['bodyMarker']='NONE' if not markers else 'UNIQUE' if len(markers)==1 else 'MULTIPLE'
            if len(markers)!=1:return result
            path=[];idx=markers[0]
            while idx is not None:
                path.append(idx);idx=observed[idx][1]
                if len(path)>8:result['pathStatus']='TOO_DEEP';return result
            path.reverse()
            if not path or observed[path[0]][0] != item:return result
            path_info=[]
            for position,idx in enumerate(path):
                node,parent_index,a=observed[idx]
                if not self.shown(node):result['pathStatus']='HIDDEN';return result
                if position:
                    parent=observed[path[position-1]][0]
                    count=parent.get_child_count()
                    if node.get_parent() != parent or sum(1 for i in range(count) if parent.get_child_at_index(i)==node)!=1:
                        result['pathStatus']='ANCESTRY_MISMATCH';return result
                name=node.get_name();node_id=a.get('id') or '';tag_value=a.get('tag') or '';classes=a.get('class') or ''
                if name is not None and type(name) is not str:return result
                if any(type(x) is not str for x in (node_id,tag_value,classes)):return result
                tokens=set(classes.split());tag=tag_value.upper().replace('-','_')
                if tag not in {'LI','DIV','ARTICLE','MOZ_CARD','SLOT'}:tag='OTHER'
                role_value=node.get_role();role='OTHER'
                for r in ('LIST_ITEM','PANEL','SECTION','FILLER','ARTICLE','GROUPING','STATIC','TEXT'):
                    if hasattr(self.ax.Role,r) and role_value == getattr(self.ax.Role,r):role=r;break
                if tag_value=='moz-card':kind='MOZ_CARD'
                elif tag_value=='article' and 'moz-card' in tokens:kind='ARTICLE'
                elif tag_value=='div' and node_id=='moz-card-details':kind='DETAILS'
                elif tag_value=='div' and node_id=='content':kind='CONTENT'
                elif tag_value=='slot':kind='SLOT'
                elif idx==markers[0]:kind='SOURCE_BODY'
                elif position==0:kind='ITEM'
                else:kind='OTHER'
                path_id_known=(kind=='DETAILS' and node_id=='moz-card-details') or (kind=='CONTENT' and node_id=='content')
                path_info.append({'tag':tag,'role':role,'marker':kind,'named':bool(name),'idOther':bool(node_id and not path_id_known)})
            result['path']=path_info;result['pathStatus']='COMPLETE';return result
        except Stop as exc:
            if str(exc)=='JOURNEY_DEADLINE':raise
            return result
        except Exception:return result

    def recheck_source_anchored_card(self):
        expected = getattr(self, 'source_anchored_binding', None)
        if expected is None: return
        parent, chooser, uri, document, original, value = expected
        try:
            self.original_debug_observation(parent,chooser,uri,document)
            observed=self.source_anchored_card(document)
            need(observed is not None and observed[1] == original and
                 select_card([observed[0]], self.scope['xpiPath']) == value, 'TEMPORARY_CARD_RECHECK_UNAVAILABLE')
            self.original_debug_observation(parent,chooser,uri,document)
            need(checked_xpi(self.scope['xpiPath']) == self.xpi_signature, 'XPI_UNAVAILABLE')
        except Stop as exc:
            if str(exc) in ('XPI_UNAVAILABLE','FIREFOX_IDENTITY_CHANGED','JOURNEY_DEADLINE'): raise
            raise Stop('TEMPORARY_CARD_RECHECK_UNAVAILABLE') from exc

    def temporary_card_diagnostic(self, document):
        # All values are fixed enums; raw labels, paths, IDs and error details
        # are used only for local comparisons and are never returned.
        result = {'anchor':'UNOBSERVED', 'anchorAttributes':'UNOBSERVED', 'anchorTag':'UNOBSERVED', 'anchorClass':'UNOBSERVED',
                  'anchorBranch':'UNOBSERVED', 'wrapper':'UNOBSERVED', 'listTopology':'UNOBSERVED', 'listPath':'UNOBSERVED',
                  'listMarkerRole':'UNOBSERVED', 'emptyTopology':'UNOBSERVED', 'emptyPath':'UNOBSERVED', 'emptyMarkerRole':'UNOBSERVED',
                  'cardPath':'UNOBSERVED',
                  'emptyCue':'UNOBSERVED', 'heading':'UNOBSERVED', 'pane':'UNOBSERVED', 'list':'UNOBSERVED', 'card':'UNOBSERVED',
                  'extensionId':'UNOBSERVED', 'location':'UNOBSERVED', 'uuid':'UNOBSERVED',
                  'manifest':'UNOBSERVED', 'installError':'UNOBSERVED'}
        role = self.ax.Role
        section_roles = {getattr(role, name) for name in ('SECTION','PANEL','GROUPING') if hasattr(role,name)}
        header_roles = {getattr(role, name) for name in ('HEADING','LABEL','TEXT','STATIC','TOGGLE_BUTTON') if hasattr(role,name)}
        list_role = getattr(role, 'LIST', None)
        def attrs(node):
            try:
                value=node.get_attributes()
                return value if type(value) is dict else {}
            except Exception: return {}
        def closed_descendants(root):
            for entry in self.nodes(root):
                try: a = entry.get_attributes()
                except Exception: a = None
                if type(a) is not dict: return 'ATTRIBUTES_UNAVAILABLE'
                if a.get('id'): return 'FOREIGN_ID'
                count = entry.get_child_count()
                need(0 <= count <= 512, 'ACCESSIBILITY_TREE_UNAVAILABLE')
                for i in range(count):
                    child = entry.get_child_at_index(i)
                    if child is None or child.get_parent() != entry: return 'ANCESTRY_MISMATCH'
            return 'CLEAN'
        def summary_role(node):
            return (node.get_role() in {getattr(role, name) for name in ('HEADING','TOGGLE_BUTTON') if hasattr(role,name)}
                    or (node.get_role() in header_roles and attrs(node).get('tag') == 'summary'))
        def error_observation(container):
            errors=[]
            for n in self.nodes(container):
                if not self.shown(n): continue
                a=attrs(n)
                if a.get('tag') != 'aside' or 'qa-tmp-extension-install-error' not in (a.get('class') or '').split(): continue
                fixed='There was an error during the temporary add-on installation.'
                summaries=[]
                static_roles={getattr(role, name) for name in ('TEXT','STATIC') if hasattr(role,name)}
                for p in self.nodes(n):
                    if not self.shown(p) or attrs(p).get('tag') != 'p': continue
                    if 'technical-text' in (attrs(p).get('class') or '').split(): continue
                    direct_name = p.get_name() == fixed
                    child_name = any(child != p and self.shown(child) and child.get_role() in static_roles
                                     and child.get_name() == fixed for child in self.nodes(p))
                    if direct_name or child_name: summaries.append(p)
                if len(summaries) != 1: continue
                for parent in self.ancestors(n.get_parent()):
                    if parent == container or parent == document: break
                    if parent.get_role() not in section_roles: continue
                    if len(self.matching({'Load Temporary Add-on…'}, {role.PUSH_BUTTON}, root=parent)) == 1:
                        errors.append(n)
                    break
            return 'VISIBLE' if len(errors) == 1 else 'AMBIGUOUS' if len(errors) > 1 else 'UNOBSERVED'
        nodes = [n for n in self.nodes(document) if self.shown(n)]
        anchors = [n for n in nodes if attrs(n).get('id') == 'debug-target-pane-temporaryExtension']
        anchor = None
        if len(anchors) == 1: result['anchor'] = 'UNIQUE'
        elif len(anchors) > 1: result['anchor'] = 'AMBIGUOUS'
        headers = [n for n in nodes if summary_role(n) and
                   re.fullmatch(r'Temporary Extensions \([0-9]+\)', n.get_name() or '')]
        if len(headers) == 1: result['heading'] = 'UNIQUE'
        elif len(headers) > 1: result['heading'] = 'AMBIGUOUS'

        # Observe the legacy summary topology independently of the source ID.
        pane = headers[0].get_parent() if len(headers) == 1 else None
        legacy_lists = []
        if pane is not None and pane != document and pane.get_role() in section_roles:
            pane_nodes = [n for n in self.nodes(pane) if self.shown(n)]
            all_lists = [n for n in pane_nodes if list_role is not None and n.get_role() == list_role]
            list_members = [child for listing in all_lists for child in self.nodes(listing)]
            outside = [n for n in pane_nodes if n != headers[0] and n != pane and n not in list_members]
            if any(summary_role(n) and re.fullmatch(r'.*Extensions \([0-9]+\)', n.get_name() or '') for n in outside):
                result['pane'] = 'AMBIGUOUS'
            else:
                result['pane'] = 'QUALIFIED'
                def nearest_section(node):
                    for parent in self.ancestors(node.get_parent()):
                        if parent == document: break
                        if parent.get_role() in section_roles: return parent
                    return None
                legacy_lists = [n for n in pane_nodes if list_role is not None and n.get_role() == list_role and nearest_section(n) == pane]

        target_list = None
        if len(anchors) == 1:
            candidate = anchors[0]
            # Keep the whole-branch observation distinct from path-scoped proof:
            # a sibling's ID is not a property of a direct source-marked child.
            try: anchor_attrs = candidate.get_attributes()
            except Exception: anchor_attrs = None
            result['anchorAttributes'] = 'AVAILABLE' if type(anchor_attrs) is dict else 'UNAVAILABLE'
            if type(anchor_attrs) is dict:
                tag = anchor_attrs.get('tag')
                result['anchorTag'] = 'UNAVAILABLE' if not isinstance(tag, str) or not tag else 'DIV' if tag == 'div' else 'OTHER'
                classes = anchor_attrs.get('class')
                required = {'debug-target-pane__collapsable','qa-debug-target-pane__collapsable'}
                result['anchorClass'] = ('UNAVAILABLE' if not isinstance(classes,str) or not classes else
                                         'SOURCE_CLASSES' if required.issubset(set(classes.split())) else 'OTHER')
            if (candidate != document and result['anchorTag'] == 'DIV'
                    and result['anchorClass'] == 'SOURCE_CLASSES'):
                branch = list(self.nodes(candidate))
                result['anchorBranch'] = 'CLOSED'
                for node in branch:
                    try: a = node.get_attributes()
                    except Exception: a = None
                    if type(a) is not dict:
                        result['anchorBranch'] = 'ATTRIBUTES_UNAVAILABLE'; break
                    if node != candidate and a.get('id'):
                        # This historical label means only a nonempty descendant ID.
                        result['anchorBranch'] = 'FOREIGN_ID'; break
                anchor = candidate
                if result['anchorBranch'] == 'CLOSED': result['installError'] = error_observation(anchor)
                count = anchor.get_child_count()
                need(0 <= count <= 512, 'ACCESSIBILITY_TREE_UNAVAILABLE')
                direct = [n for i in range(count) if (n := anchor.get_child_at_index(i)) is not None]
                wrapper_classes = {'debug-target-pane__collapsable','qa-debug-target-pane__collapsable'}
                wrappers = [n for n in direct if attrs(n).get('tag') == 'div'
                            and isinstance(attrs(n).get('class'),str)
                            and set(attrs(n)['class'].split()) == wrapper_classes]
                if len(wrappers) > 1: result['wrapper'] = 'AMBIGUOUS'
                elif len(wrappers) == 1:
                    result['wrapper'] = 'SHOWING' if self.shown(wrappers[0]) else 'NOT_SHOWING'
                def children(node):
                    amount = node.get_child_count()
                    need(0 <= amount <= 512, 'ACCESSIBILITY_TREE_UNAVAILABLE')
                    return [n for i in range(amount) if (n := node.get_child_at_index(i)) is not None]
                positions = [(n,'DIRECT',anchor) for n in direct]
                if len(wrappers) == 1:
                    positions.extend((n,'WRAPPED',wrappers[0]) for n in children(wrappers[0]))
                def marker(node, tag_name, required):
                    a = attrs(node); classes = a.get('class')
                    return a.get('tag') == tag_name and isinstance(classes,str) and required.issubset(set(classes.split()))
                list_markers = [(n,where,parent) for n,where,parent in positions
                                if marker(n,'ul',{'debug-target-list','qa-debug-target-list'})]
                empty_markers = [(n,where,parent) for n,where,parent in positions
                                 if marker(n,'p',{'debug-target-list__empty-notice','qa-debug-target-list-empty'})]
                def clean_path(node, parent, include_subtree=False):
                    if parent != anchor and parent.get_parent() != anchor: return 'ANCESTRY_MISMATCH'
                    if node.get_parent() != parent: return 'ANCESTRY_MISMATCH'
                    check = [parent, node] if parent != anchor else [node]
                    for entry in check:
                        try: a = entry.get_attributes()
                        except Exception: a = None
                        if type(a) is not dict: return 'ATTRIBUTES_UNAVAILABLE'
                        if a.get('id'): return 'FOREIGN_ID'
                    return closed_descendants(node) if include_subtree else 'CLEAN'
                def topology(markers, key, path_key, role_key, known_roles, include_subtree=False):
                    if len(markers) > 1:
                        result[key] = 'AMBIGUOUS'; result[path_key] = 'AMBIGUOUS'; return None
                    if not markers: return None
                    node, where, parent = markers[0]
                    path = clean_path(node,parent,include_subtree)
                    result[path_key] = path
                    if path != 'CLEAN': return None
                    visible = self.shown(node) and (where == 'DIRECT' or self.shown(parent))
                    result[key] = where + ('_SHOWING' if visible else '_NOT_SHOWING')
                    available = [name for name in known_roles if hasattr(role,name)]
                    names = [name for name in available if node.get_role() == getattr(role,name)]
                    result[role_key] = 'UNAVAILABLE' if not available else names[0] if len(names) == 1 else 'OTHER'
                    return node
                list_node = topology(list_markers, 'listTopology', 'listPath', 'listMarkerRole', ('LIST',))
                empty_node = topology(empty_markers, 'emptyTopology', 'emptyPath', 'emptyMarkerRole',
                                      ('PARAGRAPH','TEXT','STATIC'), include_subtree=True)
                if list_markers and empty_markers:
                    result['listPath'] = 'AMBIGUOUS'; result['emptyPath'] = 'AMBIGUOUS'
                    if empty_node is not None and result['emptyTopology'] in ('DIRECT_SHOWING', 'WRAPPED_SHOWING'):
                        result['emptyCue'] = 'AMBIGUOUS'
                elif empty_node is not None and result['emptyTopology'] in ('DIRECT_SHOWING', 'WRAPPED_SHOWING'):
                    static_roles = {getattr(role,name) for name in ('TEXT','STATIC') if hasattr(role,name)}
                    direct_cue = empty_node.get_name() == 'Nothing yet.'
                    child_cue = any(n != empty_node and self.shown(n) and n.get_role() in static_roles
                                    and n.get_name() == 'Nothing yet.' for n in self.nodes(empty_node))
                    if direct_cue or child_cue: result['emptyCue'] = 'VISIBLE_FIXED'
                # Diagnostic card evidence requires the single exact source
                # marker directly under this anchor; acceptance is untouched.
                if (list_node is not None and not empty_markers and result['listPath'] == 'CLEAN'
                        and result['listTopology'] == 'DIRECT_SHOWING' and list_role is not None
                        and list_node.get_role() == list_role):
                    target_list = list_node
        elif not anchors and result['pane'] == 'QUALIFIED':
            result['installError'] = error_observation(pane)
            if len(legacy_lists) > 1: result['list'] = 'AMBIGUOUS'
            elif len(legacy_lists) == 1: target_list = legacy_lists[0]
        if target_list is None: return result
        result['list'] = 'UNIQUE'
        count=target_list.get_child_count()
        need(0 <= count <= 512, 'ACCESSIBILITY_TREE_UNAVAILABLE')
        items=[target_list.get_child_at_index(i) for i in range(count)]
        items=[n for n in items if n is not None and self.shown(n) and n.get_role() == role.LIST_ITEM]
        targets=[]
        for item in items:
            # A card's own full branch must be closed; unrelated anchor siblings
            # cannot supply names or fields and do not invalidate this path.
            if item.get_parent() != target_list:
                result['cardPath']='ANCESTRY_MISMATCH'; return result
            path = closed_descendants(item)
            if path != 'CLEAN':
                result['cardPath']=path; return result
            names=[n for n in self.nodes(item) if self.shown(n) and
                   'debug-target-item__name' in (attrs(n).get('class') or '').split() and
                   n.get_name() == identity.EXTENSION_NAME]
            if len(names) == 1: targets.append(item)
            elif len(names) > 1:
                result['card']='AMBIGUOUS'; return result
        if not targets: return result
        if len(targets) != 1:
            result['card']='AMBIGUOUS'; return result
        result['card']='UNIQUE'; result['cardPath']='CLEAN'; item=targets[0]
        labels={'extensionId':'Extension ID','location':'Location','uuid':'Internal UUID','manifest':'Manifest URL'}
        item_nodes=[n for n in self.nodes(item) if self.shown(n)]
        private_values={}
        for key,label in labels.items():
            found=[n for n in item_nodes if n.get_name() == label]
            if len(found)>1: result[key]='AMBIGUOUS'; continue
            if not found: continue
            result[key]='LABEL_ONLY'; term=found[0]; pair=term.get_parent()
            if pair is None or attrs(term).get('tag') != 'dt': continue
            count=pair.get_child_count()
            need(0 <= count <= 512, 'ACCESSIBILITY_TREE_UNAVAILABLE')
            direct=[n for i in range(count) if (n := pair.get_child_at_index(i)) is not None and self.shown(n)]
            terms=[n for n in direct if attrs(n).get('tag') == 'dt']
            values=[n for n in direct if attrs(n).get('tag') == 'dd']
            if len(direct) != 2 or len(terms) != 1 or terms[0] != term or len(values) != 1: continue
            leaves=[n.get_name() for n in self.nodes(values[0]) if self.shown(n) and n.get_child_count()==0 and n.get_name()]
            if len(leaves) != 1: continue
            value=leaves[0]
            if len(value)>4096: continue
            private_values[key]=value
            result[key]='VALUE_ASSOCIATED'
        if 'extensionId' in private_values:
            result['extensionId']='MATCH' if private_values['extensionId'] == identity.EXTENSION_ID else 'MISMATCH'
        if 'location' in private_values:
            result['location']='MATCH' if private_values['location'] == self.scope['xpiPath'] else 'MISMATCH'
        uuid=private_values.get('uuid')
        valid_uuid=bool(uuid and re.fullmatch(r'[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}', uuid))
        if uuid is not None: result['uuid']='VALID' if valid_uuid else 'MISMATCH'
        if 'manifest' in private_values and valid_uuid:
            result['manifest']='MATCH' if private_values['manifest'] == 'moz-extension://' + uuid + '/manifest.json' else 'MISMATCH'
        return result

    def debugging(self):
        window = self.bound_window()
        candidates = []
        try:
            for node in self.nodes(self.roots()):
                if node.get_role() != self.ax.Role.DOCUMENT_WEB or not self.shown(node): continue
                interface = node.get_document_iface()
                if interface is None: raise Stop('DEBUG_DOCUMENT_AX_UNAVAILABLE')
                uri = interface.get_document_attribute_value('DocURL')
                if type(uri) is not str or not uri: raise Stop('DEBUG_DOCUMENT_AX_UNAVAILABLE')
                if uri in DEBUGGING_URLS: candidates.append((uri, node))
        except Stop: raise
        except Exception as exc: raise Stop('DEBUG_DOCUMENT_AX_UNAVAILABLE') from exc
        need(len(candidates) <= 1, 'DEBUG_DOCUMENT_DUPLICATE')
        if not candidates:
            need(self.bound_window() == window, 'FOREGROUND_FIREFOX_CHANGED')
            return None
        uri, node = candidates[0]
        try: matched = self.matches_window(node, window)
        except Stop as exc:
            if str(exc) != 'NATIVE_GEOMETRY_UNAVAILABLE': raise
            raise Stop('DEBUG_DOCUMENT_FRAME_MISMATCH') from exc
        need(matched, 'DEBUG_DOCUMENT_FRAME_MISMATCH')
        need(self.bound_window() == window, 'FOREGROUND_FIREFOX_CHANGED')
        return uri, (node, window)

    def debugging_checked(self, phase):
        need(phase in ('INITIAL', 'SELECTED'), 'DEBUG_DOCUMENT_AX_UNAVAILABLE')
        try:
            observation = self.debugging()
            # After selection the prior setup route is not proof of readiness.
            if phase == 'SELECTED' and observation is not None and observation[0] != DEBUGGING_URLS[2]:
                return None
            return observation
        except Stop as exc:
            names = {'DEBUG_DOCUMENT_DUPLICATE':'DUPLICATE', 'DEBUG_DOCUMENT_AX_UNAVAILABLE':'AX_UNAVAILABLE',
                     'DEBUG_DOCUMENT_FRAME_MISMATCH':'FRAME_MISMATCH'}
            if str(exc) not in names: raise
            raise Stop('DEBUG_' + phase + '_' + names[str(exc)]) from exc

    def chooser_foreground(self, parent_window):
        need(time.monotonic() < self.expires, 'JOURNEY_DEADLINE')
        need(process_start(self.pid, self.scope['binaryPath'], self.scope['profileDir']) == self.start,
             'FIREFOX_IDENTITY_CHANGED')
        try:
            active = native(['getactivewindow'])
            focused = native(['getwindowfocus'])
        except Stop as exc: raise Stop('CHOOSER_FOREGROUND_UNAVAILABLE') from exc
        need(active.isascii() and active.isdecimal() and int(active) > 0 and active == focused
             and active != parent_window, 'CHOOSER_FOREGROUND_UNAVAILABLE')
        try: pid = native(['getwindowpid', active])
        except Stop as exc: raise Stop('CHOOSER_PID_UNAVAILABLE') from exc
        need(pid == str(self.pid), 'CHOOSER_PID_UNAVAILABLE')
        return active

    def owned_chooser(self, parent_window, parent_title):
        roles = {self.ax.Role.DIALOG, self.ax.Role.FILE_CHOOSER}
        window = self.chooser_foreground(parent_window)
        try: title = native(['getwindowname', window])
        except Stop as exc: raise Stop('CHOOSER_NATIVE_TITLE_UNAVAILABLE') from exc
        need(title in chooser_names(parent_title), 'CHOOSER_NATIVE_TITLE_UNAVAILABLE')
        types = chooser_atom_property(window, '_NET_WM_WINDOW_TYPE')
        need(types == frozenset({'_NET_WM_WINDOW_TYPE_DIALOG'}), 'CHOOSER_NATIVE_TYPE_UNAVAILABLE')
        states = chooser_atom_property(window, '_NET_WM_STATE')
        need(states is not None and '_NET_WM_STATE_MODAL' in states, 'CHOOSER_NATIVE_MODAL_UNAVAILABLE')
        need(transient_for(window, parent_window), 'CHOOSER_TRANSIENT_UNAVAILABLE')
        found = self.matching(chooser_names(parent_title), roles)
        need(len(found) == 1 and found[0].get_name() == title, 'CHOOSER_AX_DIALOG_UNAVAILABLE')
        dialog = found[0]
        need(dialog.get_process_id() == self.pid, 'CHOOSER_PID_UNAVAILABLE')
        need(dialog.get_state_set().contains(self.ax.StateType.MODAL), 'CHOOSER_AX_MODAL_UNAVAILABLE')
        # This is the unique, exact owned AX modal itself, not a frame ancestor.
        try: client = address_client_geometry(window)
        except Stop as exc: raise Stop('CHOOSER_X_GEOMETRY_UNAVAILABLE') from exc
        try:
            r = self.rect(dialog)
            own_rect = (r.x, r.y, r.width, r.height)
        except Exception as exc: raise Stop('CHOOSER_AX_RECT_UNAVAILABLE') from exc
        matches = address_geometry(client, own_rect, client, client)
        if not matches:
            matches = address_geometry(client, own_rect, client, client, frame_extents(window))
        need(matches, 'CHOOSER_RECT_MISMATCH')
        need(self.chooser_foreground(parent_window) == window, 'CHOOSER_FOREGROUND_UNAVAILABLE')
        need(transient_for(window, parent_window), 'CHOOSER_TRANSIENT_UNAVAILABLE')
        again = self.matching(chooser_names(parent_title), roles)
        need(len(again) == 1 and again[0] == dialog and again[0].get_name() == title,
             'CHOOSER_AX_DIALOG_UNAVAILABLE')
        need(dialog.get_process_id() == self.pid, 'CHOOSER_PID_UNAVAILABLE')
        need(dialog.get_state_set().contains(self.ax.StateType.MODAL), 'CHOOSER_AX_MODAL_UNAVAILABLE')
        need(self.chooser_foreground(parent_window) == window, 'CHOOSER_FOREGROUND_UNAVAILABLE')
        return dialog, window

    def wait_owned_chooser(self, parent_window, parent_title, seconds=5):
        retryable = {'CHOOSER_FOREGROUND_UNAVAILABLE', 'CHOOSER_PID_UNAVAILABLE',
                     'CHOOSER_NATIVE_TITLE_UNAVAILABLE', 'CHOOSER_NATIVE_TYPE_UNAVAILABLE',
                     'CHOOSER_NATIVE_MODAL_UNAVAILABLE', 'CHOOSER_TRANSIENT_UNAVAILABLE',
                     'CHOOSER_AX_DIALOG_UNAVAILABLE', 'CHOOSER_AX_MODAL_UNAVAILABLE',
                     'CHOOSER_X_GEOMETRY_UNAVAILABLE', 'CHOOSER_AX_RECT_UNAVAILABLE', 'CHOOSER_RECT_MISMATCH'}
        end = time.monotonic() + seconds
        while True:
            try: return self.owned_chooser(parent_window, parent_title)
            except Stop as exc:
                if str(exc) not in retryable or time.monotonic() >= end: raise
                time.sleep(.15)

    def chooser_location(self, dialog, window, parent_window, parent_title, phase, expected=None,
                         allow_prefill=False, require_selection=False, structural_only=False):
        need(phase in ('BEFORE', 'AFTER'), 'CHOOSER_LOCATION_BEFORE_UNAVAILABLE')
        need(not structural_only or phase=='AFTER', 'CHOOSER_LOCATION_BEFORE_UNAVAILABLE')
        def fail(suffix): raise Stop('CHOOSER_LOC_' + phase + '_' + suffix)
        def owned():
            try:
                if self.owned_chooser(parent_window, parent_title) != (dialog, window): fail('OWNER')
            except Stop as exc:
                if str(exc).startswith('CHOOSER_') and str(exc) != 'CHOOSER_LOC_' + phase + '_OWNER': fail('OWNER')
                raise
        def focused():
            try:
                return [n for n in self.nodes(self.roots()) if self.shown(n)
                        and n.get_state_set().contains(self.ax.StateType.FOCUSED)]
            except Stop: raise
            except Exception as exc: raise Stop('CHOOSER_LOC_' + phase + '_AX') from exc
        def value(node):
            try: text = node.get_text_iface()
            except Exception as exc: raise Stop('CHOOSER_LOC_' + phase + '_TEXT') from exc
            if text is None: fail('TEXT')
            try: count = text.get_character_count()
            except Exception as exc: raise Stop('CHOOSER_LOC_' + phase + '_COUNT') from exc
            if type(count) is not int or count < 0 or count > 4096: fail('COUNT')
            if phase == 'BEFORE':
                if count > 0 and not allow_prefill: fail('NONEMPTY')
                if expected is not None and count != expected[4]: fail('CHANGED')
                if require_selection:
                    if count == 0: fail('SELECTION')
                    try:
                        selections = text.get_n_selections()
                        if type(selections) is not int or selections != 1: fail('SELECTION')
                        selection = self.ax.Text.get_selection(text, 0)
                        if (selection is None or type(selection.start_offset) is not int or
                                type(selection.end_offset) is not int or
                                selection.start_offset != 0 or selection.end_offset != count): fail('SELECTION')
                    except Stop: raise
                    except Exception as exc: raise Stop('CHOOSER_LOC_' + phase + '_SELECTION') from exc
            else:
                wanted = self.scope['xpiPath']
                if count != len(wanted): fail('VALUE')
                try: readback = self.ax.Text.get_text(text, 0, count)
                except Exception as exc: raise Stop('CHOOSER_LOC_' + phase + '_READ') from exc
                if type(readback) is not str: fail('READ')
                if readback != wanted: fail('VALUE')
            return count
        def inspect(node):
            try:
                if node.get_role() != self.ax.Role.TEXT: fail('ROLE')
                states = node.get_state_set()
                if not all(states.contains(getattr(self.ax.StateType, flag)) for flag in ('FOCUSED', 'EDITABLE', 'SENSITIVE')): fail('STATE')
                attrs = node.get_attributes()
                if type(attrs) is not dict or attrs.get('placeholder-text') != 'Location': fail('WITNESS')
                if node.get_process_id() != self.pid or not any(a == dialog for a in self.ancestors(node)): fail('OWNER')
            except Stop: raise
            except Exception as exc: raise Stop('CHOOSER_LOC_' + phase + '_AX') from exc
        owned()
        found = focused()
        if not found: fail('NO_FOCUS')
        if len(found) != 1: fail('AMBIGUOUS')
        node = found[0]
        if expected is not None and node != expected[0]: fail('CHANGED')
        inspect(node)
        try:
            item, body = self.rect(node), self.rect(dialog)
            client = address_client_geometry(window)
            item_box=(item.x,item.y,item.width,item.height); body_box=(body.x,body.y,body.width,body.height)
        except Exception as exc: raise Stop('CHOOSER_LOC_' + phase + '_GEOMETRY') from exc
        def contains(outer, inner):
            x,y,w,h=outer; a,b,c,d=inner
            return x <= a and y <= b and a+c <= x+w and b+d <= y+h
        if not contains(body_box, item_box) or not contains(client, item_box): fail('GEOMETRY')
        snapshot=(node,item_box,body_box,client)
        if expected is not None and snapshot != expected[:4]: fail('CHANGED')
        count = None if structural_only else value(node)
        owned()
        found = focused()
        if len(found) != 1 or found[0] != node: fail('CHANGED')
        inspect(node)
        if not structural_only and value(node) != count: fail('CHANGED')
        try:
            item2, body2 = self.rect(node), self.rect(dialog)
            final_geometry = ((item2.x,item2.y,item2.width,item2.height),
                              (body2.x,body2.y,body2.width,body2.height), address_client_geometry(window))
        except Exception as exc: raise Stop('CHOOSER_LOC_' + phase + '_GEOMETRY') from exc
        if final_geometry != (item_box,body_box,client): fail('CHANGED')
        owned()
        found = focused()
        if len(found) != 1 or found[0] != node: fail('CHANGED')
        inspect(node)
        if not structural_only and value(node) != count: fail('CHANGED')
        try: current_window = self.readback_foreground(window) if phase=='AFTER' else self.bound_window()
        except Stop as exc:
            if str(exc) in ('FOREGROUND_FIREFOX_UNAVAILABLE', 'FOREGROUND_FIREFOX_CHANGED'): fail('OWNER')
            raise
        if current_window != window: fail('OWNER')
        return snapshot + (count,)

    def readback_foreground(self, window):
        # Compare each returned value before the next read, so a known foreign
        # foreground cannot be hidden by a subsequent unavailable PID query.
        need(time.monotonic()<self.expires,'JOURNEY_DEADLINE')
        need(process_start(self.pid,self.scope['binaryPath'],self.scope['profileDir'])==self.start,'FIREFOX_IDENTITY_CHANGED')
        for command,expected in (('getactivewindow',window),('getwindowfocus',window),('getwindowpid',str(self.pid))):
            args=[command] if command!='getwindowpid' else [command,window]
            try:value=native(args)
            except Stop as exc:
                if str(exc)=='NATIVE_INPUT_UNAVAILABLE':raise Stop('CHOOSER_LOC_AFTER_NATIVE_READ_UNAVAILABLE') from None
                raise
            need(value==expected,'CHOOSER_LOC_AFTER_OWNER')
        return window

    def readback_scope(self,dialog,window,parent_window,parent_title,location):
        need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')
        self.chooser_location(dialog,window,parent_window,parent_title,'AFTER',location,structural_only=True)
        need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')

    def readback_finalize(self,window):
        # Do not revisit the chooser after the final exact text observation.
        need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')
        need(self.readback_foreground(window)==window,'CHOOSER_LOC_AFTER_OWNER')

    def readback_after(self,dialog,window,parent_window,parent_title,location):
        # Only a precise failed native read is retryable; all contradictions,
        # AX errors, value mismatches, and failed scope guards remain terminal.
        deadline=min(time.monotonic()+5.0,self.expires)
        for attempt in range(2):
            need(time.monotonic()<deadline,'CHOOSER_LOC_AFTER_RECHECK_TIMEOUT')
            self.readback_scope(dialog,window,parent_window,parent_title,location)
            need(time.monotonic()<deadline,'CHOOSER_LOC_AFTER_RECHECK_TIMEOUT')
            try:
                result=self.chooser_location(dialog,window,parent_window,parent_title,'AFTER',location)
            except Stop as exc:
                if str(exc)!='CHOOSER_LOC_AFTER_NATIVE_READ_UNAVAILABLE':raise
                need(time.monotonic()<deadline,'CHOOSER_LOC_AFTER_RECHECK_TIMEOUT')
                self.readback_scope(dialog,window,parent_window,parent_title,location)
                need(time.monotonic()<deadline,'CHOOSER_LOC_AFTER_RECHECK_TIMEOUT')
                if attempt:raise
                time.sleep(min(.10,max(0,deadline-time.monotonic())))
                continue
            need(time.monotonic()<deadline,'CHOOSER_LOC_AFTER_RECHECK_TIMEOUT')
            self.readback_finalize(window)
            need(time.monotonic()<deadline,'CHOOSER_LOC_AFTER_RECHECK_TIMEOUT')
            return result
        raise Stop('CHOOSER_LOC_AFTER_NATIVE_READ_UNAVAILABLE')

    def wait_chooser_location(self, dialog, window, parent_window, parent_title, seconds=5):
        retryable = {'CHOOSER_LOC_BEFORE_NO_FOCUS', 'CHOOSER_LOC_BEFORE_ROLE',
                     'CHOOSER_LOC_BEFORE_STATE', 'CHOOSER_LOC_BEFORE_WITNESS'}
        end = time.monotonic() + seconds
        while True:
            try: return self.chooser_location(dialog, window, parent_window, parent_title, 'BEFORE', allow_prefill=True)
            except Stop as exc:
                if str(exc) not in retryable or time.monotonic() >= end: raise
                time.sleep(.15)

    def mark_install_progress(self, value):
        callback = getattr(self, 'install_progress', None)
        if callback is not None: callback(value)

    def mark_chooser_progress(self, value):
        callback = getattr(self, 'chooser_progress', None)
        if callback is not None: callback(value)

    def chooser_step(self, reason, operation):
        # A fixed call-level classification does not claim which internal
        # native or accessibility operation failed, and never retries it.
        try: return operation()
        except Stop as exc:
            if str(exc) != 'NATIVE_INPUT_UNAVAILABLE': raise
            raise Stop(reason) from None
        except Exception:
            raise Stop(reason) from None

    def original_parent_ready(self, parent_window, chooser_window):
        need(time.monotonic() < self.expires, 'JOURNEY_DEADLINE')
        need(process_start(self.pid, self.scope['binaryPath'], self.scope['profileDir']) == self.start,
             'FIREFOX_IDENTITY_CHANGED')
        handles = []
        unavailable = False
        for command in ('getactivewindow', 'getwindowfocus'):
            try: handle = native([command])
            except Stop as exc:
                if str(exc) != 'NATIVE_INPUT_UNAVAILABLE': raise
                unavailable = True
                handles.append(None)
                continue
            if not (handle.isascii() and handle.isdecimal() and int(handle) > 0):
                unavailable = True
                handles.append(None)
                continue
            need(handle in (parent_window, chooser_window), 'POST_CHOOSER_FOREIGN_WINDOW')
            handles.append(handle)
        for handle in set(h for h in handles if h is not None):
            try: observed_pid = native(['getwindowpid', handle])
            except Stop as exc:
                if str(exc) != 'NATIVE_INPUT_UNAVAILABLE': raise
                unavailable = True
                continue
            if not (observed_pid.isascii() and observed_pid.isdecimal() and int(observed_pid) > 0):
                unavailable = True
            else:
                need(observed_pid == str(self.pid), 'POST_CHOOSER_FOREIGN_WINDOW')
        need(not unavailable, 'POST_CHOOSER_FOREGROUND_UNAVAILABLE')
        active, focused = handles
        return active == parent_window and focused == parent_window

    def original_debug_observation(self, parent_window, chooser_window, uri, document):
        need(self.original_parent_ready(parent_window, chooser_window), 'POST_CHOOSER_PARENT_UNAVAILABLE')
        def exact_documents():
            try: return self.documents(uri)
            except Stop: raise
            except Exception as exc: raise Stop('POST_CHOOSER_AX_UNAVAILABLE') from exc
        documents = exact_documents()
        need(len(documents) <= 1, 'POST_CHOOSER_DOCUMENT_DUPLICATE')
        need(bool(documents), 'POST_CHOOSER_DOCUMENT_UNAVAILABLE')
        need(documents[0] == document, 'POST_CHOOSER_DOCUMENT_REPLACED')
        try: observation = self.debugging_checked('SELECTED')
        except Stop as exc:
            mapping = {'DEBUG_SELECTED_DUPLICATE':'POST_CHOOSER_DOCUMENT_DUPLICATE',
                       'DEBUG_SELECTED_AX_UNAVAILABLE':'POST_CHOOSER_AX_UNAVAILABLE'}
            if str(exc) in mapping: raise Stop(mapping[str(exc)]) from exc
            if str(exc) == 'DEBUG_SELECTED_FRAME_MISMATCH':
                # Retry only after independently retaining the same selected
                # document and positively owned original parent.
                need(self.original_parent_ready(parent_window, chooser_window), 'POST_CHOOSER_PARENT_UNAVAILABLE')
                current = exact_documents()
                need(len(current) <= 1, 'POST_CHOOSER_DOCUMENT_DUPLICATE')
                need(bool(current), 'POST_CHOOSER_DOCUMENT_UNAVAILABLE')
                need(current[0] == document, 'POST_CHOOSER_DOCUMENT_REPLACED')
                raise Stop('POST_CHOOSER_FRAME_UNAVAILABLE') from exc
            raise
        need(observation is not None, 'POST_CHOOSER_DOCUMENT_UNAVAILABLE')
        need(observation == (uri, (document, parent_window)), 'POST_CHOOSER_DOCUMENT_REPLACED')
        need(self.original_parent_ready(parent_window, chooser_window), 'POST_CHOOSER_PARENT_UNAVAILABLE')
        need(self.bound_window() == parent_window, 'POST_CHOOSER_FOREGROUND_UNAVAILABLE')
        return document

    def wait_original_debug(self, parent_window, chooser_window, uri, document, seconds=8):
        retryable = {'POST_CHOOSER_FOREGROUND_UNAVAILABLE', 'POST_CHOOSER_PARENT_UNAVAILABLE',
                     'POST_CHOOSER_DOCUMENT_UNAVAILABLE', 'POST_CHOOSER_FRAME_UNAVAILABLE'}
        end = time.monotonic() + seconds
        while True:
            try: return self.original_debug_observation(parent_window, chooser_window, uri, document)
            except Stop as exc:
                if str(exc) not in retryable or time.monotonic() >= end: raise
                time.sleep(.15)

    def wait_original_card(self, parent_window, chooser_window, uri, document, seconds=8):
        pending = {'POST_CHOOSER_FOREGROUND_UNAVAILABLE', 'POST_CHOOSER_PARENT_UNAVAILABLE',
                   'POST_CHOOSER_DOCUMENT_UNAVAILABLE', 'POST_CHOOSER_FRAME_UNAVAILABLE'}
        last_issue = 'TEMPORARY_CARD_UNAVAILABLE'
        def card():
            nonlocal last_issue
            try: observed = self.original_debug_observation(parent_window, chooser_window, uri, document)
            except Stop as exc:
                if str(exc) not in pending: raise
                last_issue = str(exc)
                return None
            last_issue = 'TEMPORARY_CARD_UNAVAILABLE'
            candidates = self.card_candidates(observed)
            if candidates:
                value = select_card(candidates, self.scope['xpiPath'])
                try: self.original_debug_observation(parent_window, chooser_window, uri, document)
                except Stop as exc:
                    if str(exc) not in pending: raise
                    last_issue = str(exc)
                    return None
                return value
            self.source_card_step = None
            equivalent = self.source_anchored_card(observed)
            failed_step = self.source_card_step
            failed_item = getattr(self,'source_body_item',None)
            failed_condition = getattr(self,'source_body_condition',None)
            if equivalent is not None:
                value = select_card([equivalent[0]], self.scope['xpiPath'])
                try: self.original_debug_observation(parent_window, chooser_window, uri, document)
                except Stop as exc:
                    if str(exc) not in pending: raise
                    last_issue = str(exc)
                    return None
                again = self.source_anchored_card(observed)
                if again is None or again != equivalent: return None
                try: self.original_debug_observation(parent_window, chooser_window, uri, document)
                except Stop as exc:
                    if str(exc) not in pending: raise
                    last_issue = str(exc)
                    return None
                self.source_anchored_binding = (parent_window, chooser_window, uri, document, equivalent[1], value)
                return value
            diagnostic = None
            try: diagnostic = self.temporary_card_diagnostic(observed)
            except Stop as exc:
                if str(exc) == 'JOURNEY_DEADLINE': raise
            except Exception: pass
            if diagnostic is not None:
                if failed_step == 'BODY':
                    try:
                        shape=self.source_body_diagnostic(failed_item,failed_condition)
                        verified=self.source_anchored_card(observed)
                        if (shape is not None and verified is None and self.source_card_step == 'BODY'
                                and self.source_body_item == failed_item and self.source_body_condition == failed_condition):
                            diagnostic['sourceBody']=shape
                    except Stop as exc:
                        if str(exc)=='JOURNEY_DEADLINE':raise
                try: self.original_debug_observation(parent_window, chooser_window, uri, document)
                except Stop as exc:
                    if str(exc) not in pending: raise
                    last_issue = str(exc)
                    return None
                if failed_step is not None: diagnostic['sourceCardStep'] = failed_step
                callback = getattr(self, 'card_diagnostic', None)
                if callback is not None: callback(diagnostic)
            return None
        try: return self.await_value(card, 'TEMPORARY_CARD_UNAVAILABLE', seconds=seconds)
        except Stop as exc:
            if str(exc) == 'TEMPORARY_CARD_UNAVAILABLE' and last_issue != str(exc):
                raise Stop(last_issue) from exc
            raise

    def install(self):
        original_window=self.bound_window()
        self.goto(SUPPORT_URL)
        initial=self.await_value(self.support_inventory,'SUPPORT_INITIAL_UNAVAILABLE')
        need(self.bound_window()==original_window,'FOREGROUND_FIREFOX_CHANGED')
        callback=getattr(self,'inventory_evidence',None)
        if callback is not None:callback({'view':'ABOUT_SUPPORT','before':'ABSENT' if initial=='ABSENT' else 'CONFLICT','after':'NOT_OBSERVED','popupOrigin':'UNAVAILABLE'})
        need(initial=='ABSENT','SUPPORT_INITIAL_CONFLICT')
        def prior_mapping():
            try:return (True,self.bound_profile_uuid())
            except Stop as exc:
                if str(exc)=='PROFILE_UUID_UNAVAILABLE':return None
                raise
        prior=prior_mapping()
        prior_known=prior is not None
        prior_uuid=prior[1] if prior_known else None
        self.goto('about:debugging')
        debug_uri, debug = self.await_value(lambda: self.debugging_checked('INITIAL'), 'DEBUG_INITIAL_MISSING')
        roles = {self.ax.Role.LINK, self.ax.Role.PUSH_BUTTON}
        this_firefox = self.focus({'This Firefox'}, roles, document=debug[0], document_uri=debug_uri, debug_phase='INITIAL')
        self.activate(this_firefox, {'This Firefox'}, roles, document=debug[0], document_uri=debug_uri, debug_phase='INITIAL')
        debug_uri, debug = self.await_value(lambda: self.debugging_checked('SELECTED'), 'DEBUG_SELECTED_MISSING')
        self.mark_install_progress('SELECTED_DEBUG_BOUND')
        install_roles = {self.ax.Role.PUSH_BUTTON}
        button = self.focus({'Load Temporary Add-on…'}, install_roles, document=debug[0], document_uri=debug_uri, debug_phase='SELECTED')
        parent_window = button[1]
        need(parent_window == original_window,'FOREGROUND_FIREFOX_CHANGED')
        need(self.bound_window() == parent_window, 'FOREGROUND_FIREFOX_CHANGED')
        try: parent_title = native(['getwindowname', parent_window])
        except Stop as exc: raise Stop('CHOOSER_PARENT_TITLE_UNAVAILABLE') from exc
        need(bool(parent_title) and len(parent_title) <= 256 and not any(ord(c) < 32 for c in parent_title)
             and self.bound_window() == parent_window, 'CHOOSER_PARENT_TITLE_UNAVAILABLE')
        self.activate(button, {'Load Temporary Add-on…'}, install_roles, document=debug[0], document_uri=debug_uri, debug_phase='SELECTED')
        dialog, window = self.wait_owned_chooser(parent_window, parent_title)
        need(self.owned_chooser(parent_window, parent_title) == (dialog, window), 'CHOOSER_FOREGROUND_UNAVAILABLE')
        self.mark_install_progress('CHOOSER_BOUND')
        self.mark_chooser_progress('CTRL_L_ENTERED')
        self.chooser_step('CHOOSER_CTRL_L_CALL_UNAVAILABLE', lambda: self.key('ctrl+l', window=window))
        self.mark_chooser_progress('CTRL_L_DISPATCHED')
        self.mark_chooser_progress('LOCATION_WAIT_ENTERED')
        location = self.chooser_step('CHOOSER_LOCATION_WAIT_CALL_UNAVAILABLE',
                                     lambda: self.wait_chooser_location(dialog, window, parent_window, parent_title))
        self.mark_chooser_progress('LOCATION_BOUND')
        self.mark_chooser_progress('LOCATION_RECHECK_ENTERED')
        self.chooser_step('CHOOSER_LOCATION_RECHECK_CALL_UNAVAILABLE',
                          lambda: self.chooser_location(dialog, window, parent_window, parent_title, 'BEFORE', location, allow_prefill=True))
        self.mark_chooser_progress('LOCATION_RECHECK_BOUND')
        if location[4] > 0:
            self.mark_chooser_progress('SELECT_ALL_ENTERED')
            self.chooser_step('CHOOSER_SELECT_ALL_CALL_UNAVAILABLE', lambda: self.key('ctrl+a', window=window))
            self.mark_chooser_progress('SELECT_ALL_DISPATCHED')
            self.mark_chooser_progress('SELECTION_CHECK_1_ENTERED')
            self.chooser_step('CHOOSER_SELECTION_CHECK_CALL_UNAVAILABLE',
                              lambda: self.chooser_location(dialog, window, parent_window, parent_title, 'BEFORE', location,
                                                            allow_prefill=True, require_selection=True))
            self.mark_chooser_progress('SELECTION_CHECK_1_BOUND')
            self.mark_chooser_progress('SELECTION_CHECK_2_ENTERED')
            self.chooser_step('CHOOSER_SELECTION_CHECK_CALL_UNAVAILABLE',
                              lambda: self.chooser_location(dialog, window, parent_window, parent_title, 'BEFORE', location,
                                                            allow_prefill=True, require_selection=True))
            self.mark_chooser_progress('SELECTION_CHECK_2_BOUND')
        self.mark_chooser_progress('TYPE_ENTERED')
        self.chooser_step('CHOOSER_TYPE_CALL_UNAVAILABLE', lambda: self.type_text(self.scope['xpiPath'], window))
        self.mark_chooser_progress('TYPE_DISPATCHED')
        self.mark_chooser_progress('READBACK_ENTERED')
        self.chooser_step('CHOOSER_READBACK_CALL_UNAVAILABLE',
                          lambda: self.readback_after(dialog, window, parent_window, parent_title, location))
        self.mark_chooser_progress('READBACK_BOUND')
        self.mark_install_progress('XPI_TEXT_EXACT')
        self.key('Return', window=window)
        self.mark_install_progress('CHOOSER_RETURN_DISPATCHED')
        self.wait_original_debug(parent_window, window, debug_uri, debug[0])
        self.mark_install_progress('ORIGINAL_PARENT_FOREGROUND_BOUND')
        # One passive read of the already rebound temporary view; no input or
        # retry. The native document is rebound again before any projection.
        observed=self.original_debug_observation(parent_window,window,debug_uri,debug[0])
        item_diagnostic=None
        try:item_diagnostic=self.temporary_card_diagnostic(observed)
        except Stop as exc:
            if str(exc)=='JOURNEY_DEADLINE':raise
        except Exception:pass
        self.original_debug_observation(parent_window,window,debug_uri,debug[0])
        item_callback=getattr(self,'item_evidence',None)
        if item_callback is not None:item_callback('DIAGNOSTIC_REBOUND' if item_diagnostic is not None else 'UNAVAILABLE')
        diagnostic_callback=getattr(self,'card_diagnostic',None)
        if item_diagnostic is not None and diagnostic_callback is not None:diagnostic_callback(item_diagnostic)
        self.goto(SUPPORT_URL)
        final=self.await_value(self.support_inventory,'SUPPORT_FINAL_UNAVAILABLE')
        need(self.bound_window()==original_window,'FOREGROUND_FIREFOX_CHANGED')
        if final != 'ACTIVE_MATCH':
            if callback is not None:callback({'view':'ABOUT_SUPPORT','before':'ABSENT','after':'NO_MATCH' if final=='ABSENT' else 'CONFLICT','popupOrigin':'UNAVAILABLE'})
            raise Stop('SUPPORT_FINAL_NO_MATCH' if final=='ABSENT' else 'SUPPORT_FINAL_CONFLICT')
        need(checked_xpi(self.scope['xpiPath']) == self.xpi_signature, 'XPI_UNAVAILABLE')
        if callback is not None:callback({'view':'ABOUT_SUPPORT','before':'ABSENT','after':'ACTIVE_MATCH','popupOrigin':'UNAVAILABLE'})
        need(prior_known,'PROFILE_UUID_UNAVAILABLE')
        need(prior_uuid is None,'PROFILE_UUID_NOT_NEW')
        def current_mapping():
            try:return self.bound_profile_uuid()
            except Stop as exc:
                if str(exc)=='PROFILE_UUID_UNAVAILABLE':return None
                raise
        value=self.await_value(current_mapping,'PROFILE_UUID_UNAVAILABLE')
        need(value != prior_uuid,'PROFILE_UUID_UNAVAILABLE')
        if callback is not None:callback({'view':'ABOUT_SUPPORT','before':'ABSENT','after':'ACTIVE_MATCH','popupOrigin':'PROFILE_MAPPING_ONLY'})
        self.expected_uuid=value;self.expected_window=original_window
        return value

    def bind_pointer_listing(self):
        listing=self.document(LISTING)
        need(listing is not None and listing[1]==self.expected_window and
             self.bound_window()==self.expected_window and
             len(self.matching({TITLE},{self.ax.Role.HEADING},root=listing[0]))==1,
             'OWNED_LISTING_UNAVAILABLE')
        self.pointer_listing=listing
        self.assert_pointer_listing()

    def assert_pointer_listing(self):
        listing=getattr(self,'pointer_listing',None)
        need(listing is not None and listing[1]==self.expected_window and
             self.bound_window()==self.expected_window and self.document(LISTING)==listing and
             len(self.matching({TITLE},{self.ax.Role.HEADING},root=listing[0]))==1 and
             self.document(LISTING)==listing and self.bound_window()==self.expected_window, 'OWNED_LISTING_UNAVAILABLE')

    def publish_pointer_gate(self, diagnostic, reason):
        """Project only a same-target, same-listing, fixed-class observation."""
        target=getattr(self,'_pointer_gate_target',None)
        callback=getattr(self,'pointer_gate_evidence',None)
        if diagnostic is None or target is None or callback is None:return
        try:
            node,window=target;self.assert_pointer_listing()
            roles={self.ax.Role.PUSH_BUTTON,self.ax.Role.PUSH_BUTTON_MENU,self.ax.Role.MENU_ITEM,self.ax.Role.TOGGLE_BUTTON}
            found=self.matching({'Extensions'},roles)
            need(window==self.expected_window and self.bound_window()==window and len(found)==1 and found[0]==node
                 and self.document_ancestor(node) is None and self.matches_window(node,window),'POINTER_TARGET_UNAVAILABLE')
            self.chrome_source(node,False)
            state=node.get_state_set()
            need(state is not None and state.contains(self.ax.StateType.SENSITIVE) and state.contains(self.ax.StateType.ENABLED),'POINTER_TARGET_UNAVAILABLE')
            geometry=getattr(self,'_pointer_gate_geometry',None)
            if geometry is not None:
                r=self.rect(node);need(((r.x,r.y,r.width,r.height),address_client_geometry(window))==geometry,'POINTER_TARGET_UNAVAILABLE')
            self.assert_pointer_listing();need(self.bound_window()==window,'FOREGROUND_FIREFOX_CHANGED')
            allowed={'POINTER_HIT_UNAVAILABLE','POINTER_NATIVE_UNAVAILABLE','POINTER_XRES_UNAVAILABLE','POINTER_XRES_NAMESPACE_UNAVAILABLE','POINTER_XRES_AMBIGUOUS','POINTER_XRES_FOREIGN','POINTER_XRES_PATH_CHANGED','POINTER_AX_UNAVAILABLE',
                     'POINTER_TARGET_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE','NATIVE_GEOMETRY_UNAVAILABLE',
                     'FOREGROUND_FIREFOX_CHANGED','OWNED_LISTING_UNAVAILABLE'}
            snapshot=dict(diagnostic);snapshot['reason']=reason if reason in allowed or reason=='PREMOVE_PASSED' else 'UNAVAILABLE'
            callback(snapshot)
        except Exception:
            # Diagnostic retention never overrides the original action result.
            return

    def panel_walk(self, root):
        """Complete bounded AX traversal, with every advertised edge joined."""
        pending,seen=[root],set()
        while pending:
            need(time.monotonic()<self.expires,'JOURNEY_DEADLINE')
            node=pending.pop()
            try:
                need(node is not None and node not in seen,'POINTER_PANEL_TREE_UNAVAILABLE')
                seen.add(node);need(len(seen)<=MAX_NODES,'POINTER_PANEL_TREE_UNAVAILABLE')
                count=node.get_child_count()
                need(type(count) is int and 0<=count<=512,'POINTER_PANEL_TREE_UNAVAILABLE')
                children=[]
                for index in range(count):
                    child=node.get_child_at_index(index)
                    need(child is not None and child.get_parent()==node,'POINTER_PANEL_TREE_UNAVAILABLE')
                    children.append(child)
                yield node
                pending.extend(reversed(children))
            except Stop:raise
            except Exception:raise Stop('POINTER_PANEL_TREE_UNAVAILABLE') from None

    def owned_panel_root(self):
        """Unlike ordinary traversal, no missing desktop child is skipped."""
        try:
            desktop=self.ax.get_desktop(0)
            need(desktop is not None,'POINTER_PANEL_TREE_UNAVAILABLE')
            count=desktop.get_child_count()
            need(type(count) is int and 0<=count<=40,'POINTER_PANEL_TREE_UNAVAILABLE')
            owned=[]
            for i in range(count):
                child=desktop.get_child_at_index(i)
                need(child is not None,'POINTER_PANEL_TREE_UNAVAILABLE')
                pid=child.get_process_id()
                need(type(pid) is int and pid>0,'POINTER_PANEL_TREE_UNAVAILABLE')
                if pid==self.pid:owned.append(child)
            need(len(owned)==1,'POINTER_PANEL_SCOPE_UNAVAILABLE')
            owned[0].clear_cache()
            return owned[0]
        except Stop:raise
        except Exception:raise Stop('POINTER_PANEL_TREE_UNAVAILABLE') from None

    def find_primary_panel(self, window):
        self._primary_stage='PANEL_UNREADABLE';self.mark_settlement_step('PANEL_LOOKUP')
        panels=[]
        try:
            for node in self.panel_walk(self.owned_panel_root()):
                attrs=node.get_attributes()
                need(type(attrs) is dict,'POINTER_PANEL_TREE_UNAVAILABLE')
                if attrs.get('id')=='unified-extensions-panel' and self.shown(node):panels.append(node)
        except Stop:raise
        except Exception:raise Stop('POINTER_PANEL_TREE_UNAVAILABLE') from None
        self.mark_settlement_step('PANEL_SCAN_RETURNED')
        self._primary_stage='PANEL_MISSING'
        need(len(panels)>0,'POINTER_PANEL_NOT_FOUND')
        self._primary_stage='PANEL_MULTIPLE'
        need(len(panels)==1,'POINTER_PANEL_AMBIGUOUS')
        panel=panels[0];self._primary_stage='PANEL_SCOPE_MISMATCH';self.mark_settlement_step('PANEL_VALIDATE')
        roles={getattr(self.ax.Role,name) for name in ('PANEL','POPUP_MENU','MENU') if hasattr(self.ax.Role,name)}
        need(panel.get_role() in roles and self.document_ancestor(panel) is None and self.matches_window(panel,window)
             and self.bound_window()==window,'POINTER_PANEL_SCOPE_UNAVAILABLE')
        return panel

    def find_primary_in_panel(self, panel):
        self._primary_stage='ACTION_UNREADABLE';self.mark_settlement_step('ACTION_LOOKUP')
        roles={self.ax.Role.PUSH_BUTTON,self.ax.Role.PUSH_BUTTON_MENU,self.ax.Role.MENU_ITEM,self.ax.Role.TOGGLE_BUTTON}
        try:
            found=[node for node in self.panel_walk(panel) if node!=panel and self.shown(node)
                   and node.get_role() in roles and node.get_name()==identity.EXTENSION_NAME]
        except Stop:raise
        except Exception:raise Stop('POINTER_PANEL_TREE_UNAVAILABLE') from None
        self.mark_settlement_step('ACTION_SCAN_RETURNED')
        self._primary_stage='ACTION_MISSING';need(len(found)>0,'POINTER_PRIMARY_NOT_FOUND')
        self._primary_stage='ACTION_MULTIPLE';need(len(found)==1,'POINTER_PRIMARY_AMBIGUOUS')
        return found[0]

    def pointer_target(self, kind, bound=None):
        try:
            self.assert_pointer_listing()
            result=self._pointer_target(kind,bound)
            self.assert_pointer_listing()
            return result
        except Stop:raise
        except Exception:raise Stop('POINTER_AX_UNAVAILABLE') from None

    def _pointer_target(self, kind, bound=None):
        """Find one visible owned target and its native-accessible hit."""
        window=self.bound_window();need(window==self.expected_window,'FOREGROUND_FIREFOX_CHANGED')
        if kind in ('EXTENSIONS','PRIMARY'):
            roles={self.ax.Role.PUSH_BUTTON,self.ax.Role.PUSH_BUTTON_MENU,self.ax.Role.MENU_ITEM,self.ax.Role.TOGGLE_BUTTON}
            if kind=='EXTENSIONS':
                found=self.matching({'Extensions'},roles)
                need(len(found)==1,'POINTER_TARGET_UNAVAILABLE');node=found[0];panel=None
            else:
                panel=self.find_primary_panel(window)
                node=self.find_primary_in_panel(panel)
            if kind=='PRIMARY':self._primary_stage='SCOPE_MISMATCH';self.mark_settlement_step('ANCESTRY')
            need(self.document_ancestor(node) is None and self.matches_window(node,window),'POINTER_TARGET_UNAVAILABLE')
            if kind=='PRIMARY':need(primary_action(node.get_name()) and self.chrome_panel(node),'POINTER_TARGET_UNAVAILABLE')
            if kind=='PRIMARY':self._primary_stage='SOURCE_UNAVAILABLE';self.mark_settlement_step('SOURCE')
            self.chrome_source(node,kind=='PRIMARY')
        elif kind=='READ':
            need(bound is not None and bound[1]==window and self.popup()==bound,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
            found=self.matching({'Read this listing'},{self.ax.Role.PUSH_BUTTON},root=bound[0])
            need(len(found)==1,'POINTER_TARGET_UNAVAILABLE');node=found[0]
            need(self.document_ancestor(node)==bound[0] and self.matches_window(node,window),'POINTER_TARGET_UNAVAILABLE')
        else:raise Stop('POINTER_TARGET_UNAVAILABLE')
        if kind=='PRIMARY':self._primary_stage='STATE_UNAVAILABLE';self.mark_settlement_step('STATE')
        need(hasattr(self.ax,'StateType') and hasattr(self.ax.StateType,'SENSITIVE') and hasattr(self.ax.StateType,'ENABLED'),'POINTER_AX_UNAVAILABLE')
        state=node.get_state_set()
        need(state is not None and state.contains(self.ax.StateType.SENSITIVE) and state.contains(self.ax.StateType.ENABLED),'POINTER_TARGET_UNAVAILABLE')
        diag=getattr(self,'_pointer_gate_diagnostic',None) if kind=='EXTENSIONS' else None
        if diag is not None:self._pointer_gate_target=(node,window);diag['phase']='TARGET_BOX'
        if kind=='PRIMARY':self._primary_stage='GEOMETRY_UNAVAILABLE';self.mark_settlement_step('GEOMETRY')
        r=self.rect(node);box=(r.x,r.y,r.width,r.height);client=address_client_geometry(window)
        if diag is not None:
            self._pointer_gate_geometry=(box,client)
            if (type(client) is not tuple or len(client)!=4 or any(type(v) is not int for v in (*box,*client))
                    or client[2]<=0 or client[3]<=0 or box[2]<=0 or box[3]<=0):diag['box']='INVALID'
            elif box[2]<4 or box[3]<4:diag['box']='UNDERSIZE'
            elif client[0]<=box[0] and client[1]<=box[1] and box[0]+box[2]<=client[0]+client[2] and box[1]+box[3]<=client[1]+client[3]:diag['box']='CONTAINED'
            else:diag['box']='OUTSIDE'
        x,y,w,h=box;cx,cy,cw,ch=client
        need(w>=4 and h>=4 and cx<=x and cy<=y and x+w<=cx+cw and y+h<=cy+ch,'POINTER_HIT_UNAVAILABLE')
        if diag is not None:diag['phase']='AX_HIT'
        point=(x+w//2,y+h//2)
        if kind=='PRIMARY':self._primary_stage='AX_NATIVE_UNAVAILABLE';self.mark_settlement_step('AX_NATIVE')
        path=[];frame=None
        for entry in self.ancestors(node):
            need(self.shown(entry),'POINTER_AX_UNAVAILABLE');path.append(entry)
            if entry.get_role()==self.ax.Role.FRAME:
                frame=entry;break
            parent=entry.get_parent();need(parent is not None,'POINTER_AX_UNAVAILABLE')
            count=parent.get_child_count();need(type(count) is int and 0<=count<=512 and sum(1 for i in range(count) if parent.get_child_at_index(i)==entry)==1,'POINTER_AX_UNAVAILABLE')
        need(frame is not None and self.matches_window(frame,window) and hasattr(self.ax,'Component'),'POINTER_AX_UNAVAILABLE')
        if kind=='PRIMARY':need(panel in path and path.count(panel)==1,'POINTER_PANEL_SCOPE_UNAVAILABLE')
        current=frame;current_index=len(path)-1
        while current != node:
            interface=current.get_component_iface();need(interface is not None,'POINTER_AX_UNAVAILABLE')
            try:hit=self.ax.Component.get_accessible_at_point(interface,point[0],point[1],self.ax.CoordType.SCREEN)
            except Exception:raise Stop('POINTER_AX_UNAVAILABLE') from None
            need(hit is not None and hit in path,'POINTER_AX_UNAVAILABLE')
            index=path.index(hit);need(index<current_index,'POINTER_AX_UNAVAILABLE')
            current=hit;current_index=index
        need(self.bound_window()==window,'FOREGROUND_FIREFOX_CHANGED')
        if kind=='PRIMARY':
            self._primary_stage='READY';self.mark_settlement_step('COMPLETE');self._last_primary_panel=panel
        return (node,window,box,client,tuple(path),point)

    def rebind_pointer_snapshot(self, kind, bound, snapshot, expected_panel):
        current=self.pointer_target(kind,bound)
        if kind=='PRIMARY' and expected_panel is not None:
            need(getattr(self,'_last_primary_panel',None)==expected_panel,'POINTER_PANEL_CHANGED')
        need(current==snapshot,'POINTER_TARGET_UNAVAILABLE')

    def pointer_click(self, kind, bound=None, expected_snapshot=None):
        diagnostic={'phase':'TARGET_BOX','box':'UNAVAILABLE','point':'UNAVAILABLE','mask':'UNAVAILABLE','topology':'UNAVAILABLE','xres':'UNAVAILABLE'} if kind=='EXTENSIONS' else None
        self._pointer_gate_diagnostic=diagnostic;self._pointer_gate_target=None;self._pointer_gate_geometry=None;published=False
        try:
            expected_panel=getattr(self,'_settled_primary_panel',None) if expected_snapshot is not None else None
            if kind=='PRIMARY':
                need(expected_snapshot is not None and expected_panel is not None,'POINTER_PANEL_SCOPE_UNAVAILABLE')
            snapshot=self.pointer_target(kind,bound)
            if expected_snapshot is not None:
                need(getattr(self,'_last_primary_panel',None)==expected_panel,'POINTER_PANEL_CHANGED')
                need(snapshot==expected_snapshot,'POINTER_TARGET_UNAVAILABLE')
            node,window,box,client,ancestors,(x,y)=snapshot
            need(self.bound_profile_uuid()==self.expected_uuid,'PROFILE_UUID_UNAVAILABLE')
            need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')
            if diagnostic is not None:diagnostic['phase']='NATIVE_OPEN'
            with NativePointer(self.scope['display'],window,self.pid,self.scope['binaryPath'],self.scope['profileDir'],self.start) as native_pointer:
                native_pointer.diagnostic=diagnostic
                path,position=native_pointer.before_move(x,y)
                self.rebind_pointer_snapshot(kind,bound,snapshot,expected_panel)
                if diagnostic is not None:
                    diagnostic['phase']='READY';self.publish_pointer_gate(diagnostic,'PREMOVE_PASSED');published=True
                    native_pointer.diagnostic=None;self._pointer_gate_diagnostic=None
                    # The diagnostic rebind can take time; re-establish the
                    # original gates before allowing any pointer movement.
                    self.rebind_pointer_snapshot(kind,bound,snapshot,expected_panel)
                    need(self.bound_profile_uuid()==self.expected_uuid,'PROFILE_UUID_UNAVAILABLE')
                    need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')
                    path,position=native_pointer.before_move(x,y,path)
                    self.rebind_pointer_snapshot(kind,bound,snapshot,expected_panel)
                self.mark_pointer_progress(kind+'_BOUND')
                if position != (x,y):native(['mousemove','--sync',str(x),str(y)])
                native_pointer.after_move(x,y,path)
                self.rebind_pointer_snapshot(kind,bound,snapshot,expected_panel)
                need(self.bound_profile_uuid()==self.expected_uuid,'PROFILE_UUID_UNAVAILABLE')
                need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')
                need(self.bound_window()==window,'FOREGROUND_FIREFOX_CHANGED')
                self.assert_pointer_listing()
                native_pointer.after_move(x,y,path)
                if kind=='PRIMARY':
                    self.rebind_pointer_snapshot(kind,bound,snapshot,expected_panel)
                need(self.bound_window()==window,'FOREGROUND_FIREFOX_CHANGED')
                native(['click','1'])
            self.mark_pointer_progress(kind+'_CLICK_RETURNED')
        except Stop as exc:
            if diagnostic is not None and not published:self.publish_pointer_gate(diagnostic,str(exc))
            raise
        except Exception:
            if diagnostic is not None and not published:self.publish_pointer_gate(diagnostic,'UNAVAILABLE')
            raise
        finally:
            self._pointer_gate_diagnostic=None;self._pointer_gate_target=None;self._pointer_gate_geometry=None

    def mark_pointer_progress(self, value):
        callback=getattr(self,'pointer_progress',None)
        if callback is not None:callback(value)

    def pointer_menu_scope(self):
        self.assert_pointer_listing()
        need(self.bound_window()==self.expected_window,'FOREGROUND_FIREFOX_CHANGED')
        need(self.bound_profile_uuid()==self.expected_uuid,'PROFILE_UUID_UNAVAILABLE')
        need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')
        self.assert_pointer_listing()
        need(self.bound_window()==self.expected_window,'FOREGROUND_FIREFOX_CHANGED')

    def observed_extensions_panel(self,deadline=None):
        # Absence from the AX tree is not evidence that the panel is closed.
        try:
            candidates=[];pending=[self.roots()];total=0
            while pending:
                need(time.monotonic()<self.expires and (deadline is None or time.monotonic()<deadline),'JOURNEY_DEADLINE')
                node=pending.pop();total+=1;count=node.get_child_count()
                need(total<=MAX_NODES and type(count) is int and 0<=count<=512,'ACCESSIBILITY_TREE_UNAVAILABLE')
                attrs=node.get_attributes()
                need(type(attrs) is dict,'ACCESSIBILITY_TREE_UNAVAILABLE')
                if attrs.get('id')=='unified-extensions-panel' and self.shown(node):candidates.append(node)
                for index in range(count):
                    child=node.get_child_at_index(index)
                    need(child is not None,'ACCESSIBILITY_TREE_UNAVAILABLE')
                    pending.append(child)
            if (len(candidates)==1 and self.document_ancestor(candidates[0]) is None and
                self.matches_window(candidates[0],self.expected_window)):
                return 'SHOWN'
        except Exception:pass
        return 'UNCONFIRMED'

    def publish_pointer_menu(self,stage,*,required_scope=False,deadline=None):
        callback=getattr(self,'pointer_menu_evidence',None)
        if callback is None and not required_scope:return
        allowed={'ACTION_UNAVAILABLE','SCOPE_MISMATCH','SOURCE_UNAVAILABLE','STATE_UNAVAILABLE',
                 'GEOMETRY_UNAVAILABLE','AX_NATIVE_UNAVAILABLE','TARGET_REBIND_UNAVAILABLE','READY',
                 'PANEL_UNREADABLE','PANEL_MISSING','PANEL_MULTIPLE','PANEL_SCOPE_MISMATCH',
                 'ACTION_UNREADABLE','ACTION_MISSING','ACTION_MULTIPLE'}
        def timely():
            if deadline is not None:need(time.monotonic()<deadline,'POINTER_SETTLEMENT_TIMEOUT')
        try:
            timely();self.pointer_menu_scope();timely()
            # A ready action is independently bound; avoid a whole-tree scan on
            # the success path. Unconfirmed does not mean the panel is closed.
            panel='UNCONFIRMED' if required_scope else self.observed_extensions_panel(deadline)
            timely();self.pointer_menu_scope();timely()
        except Exception:
            if required_scope:raise
            return
        if callback is not None:
            try:callback({'panel':panel,'stage':stage if stage in allowed else 'AX_NATIVE_UNAVAILABLE'})
            except Exception:pass
        if required_scope:timely()

    def mark_settlement_step(self,step):
        callback=getattr(self,'_settlement_step',None)
        if callback is not None:callback(step)

    def settle_pointer_primary(self,deadline=None,started=None):
        # One trigger already returned; observe only and never retry input.
        if started is None:started=time.monotonic()
        if deadline is None:deadline=min(started+3.0,self.expires)
        callback=getattr(self,'settlement_trace',None)
        if callback is not None:
            try:callback({'phase':'CALL_ENTERED'})
            except Exception:pass
        trace={'phase':'CALL_ENTERED','started':started,'step':None,'step_at':None,'phase_at':started,'at':started,'pre_bound':False}
        def phase(name):
            now=time.monotonic();trace.update(phase=name,phase_at=now,at=now)
        # FINISHED means the lookup/check exited, including by raising.
        def completed(name):
            now=time.monotonic();trace.update(phase=name,at=now)
        def primary_step(name):
            trace.update(step=name,step_at=time.monotonic())
        def category(value):
            return 'UNDER_ONE_SECOND' if value<1 else 'ONE_TO_UNDER_THREE_SECONDS' if value<3 else 'THREE_SECONDS_OR_MORE'
        def publish_trace():
            if callback is None or not trace['pre_bound']:return
            try:
                end=min(time.monotonic()+1.0,self.expires)
                need(time.monotonic()<end,'JOURNEY_DEADLINE');self.pointer_menu_scope()
                need(time.monotonic()<end,'JOURNEY_DEADLINE');self.pointer_menu_scope()
                need(time.monotonic()<end,'JOURNEY_DEADLINE')
                elapsed=max(0,trace['at']-trace['started'])
                phase_time=trace['step_at'] if trace['phase']=='PRIMARY_FINISHED' and trace['step_at'] is not None else trace['phase_at']
                span=max(0,trace['at']-phase_time)
                result={'phase':trace['phase'],'elapsed':category(elapsed),'span':category(span)}
                if trace['step'] is not None:result['primaryStep']=trace['step']
                callback(result)
            except Exception:pass
        retry={'POINTER_TARGET_UNAVAILABLE','POINTER_PANEL_NOT_FOUND','POINTER_PRIMARY_NOT_FOUND','TOOLBAR_SOURCE_MARKER_UNAVAILABLE',
               'POINTER_AX_UNAVAILABLE','POINTER_HIT_UNAVAILABLE',
               'ACCESSIBILITY_GEOMETRY_UNAVAILABLE','NATIVE_GEOMETRY_UNAVAILABLE'}
        last='POINTER_TARGET_UNAVAILABLE';last_stage=None
        def timely():
            if time.monotonic()<deadline:return
            # Extra observation is diagnostic only and needs a fresh same-scope
            # bracket. It never allows an action after the settlement deadline.
            publish_trace()
            if last_stage is not None:
                try:self.publish_pointer_menu(last_stage,deadline=min(time.monotonic()+1.0,self.expires))
                except Exception:pass
            raise Stop('POINTER_SETTLEMENT_TIMEOUT')
        for attempt in range(16):
            timely()
            trace.update(step=None,step_at=None)
            phase('PRE_SCOPE_ENTERED');self.pointer_menu_scope();completed('PRE_SCOPE_RETURNED');trace['pre_bound']=True
            timely()
            self._primary_stage='ACTION_UNAVAILABLE';trace.update(step=None,step_at=None)
            phase('PRIMARY_ENTERED');self._settlement_step=primary_step
            try:
                try:
                    snapshot=self.pointer_target('PRIMARY')
                finally:
                    self._settlement_step=None;completed('PRIMARY_FINISHED')
            except Stop as exc:
                last=str(exc)
                if last not in retry:
                    if last in {'POINTER_PANEL_TREE_UNAVAILABLE','POINTER_PANEL_AMBIGUOUS','POINTER_PANEL_SCOPE_UNAVAILABLE','POINTER_PRIMARY_AMBIGUOUS'}:
                        try:self.publish_pointer_menu(self._primary_stage,deadline=deadline)
                        except Exception:pass
                    raise
                timely()
                phase('POST_SCOPE_ENTERED');self.pointer_menu_scope();completed('POST_SCOPE_RETURNED')
                timely()
                last_stage=self._primary_stage
                if attempt==15:
                    self.publish_pointer_menu(last_stage,deadline=deadline)
                    raise
                time.sleep(min(.15,max(0,deadline-time.monotonic())))
                continue
            # A later positive supersedes an earlier negative observation.
            last_stage=None
            timely()
            phase('POST_SCOPE_ENTERED');self.pointer_menu_scope();completed('POST_SCOPE_RETURNED')
            timely()
            # A failed required rebind is terminal, even if diagnostics are optional.
            phase('READY_CHECK_ENTERED')
            try:
                try:self.publish_pointer_menu('READY',required_scope=True,deadline=deadline)
                finally:completed('READY_CHECK_FINISHED')
            except Stop as exc:
                if str(exc)=='POINTER_SETTLEMENT_TIMEOUT':timely()
                raise
            timely()
            return snapshot
        raise Stop(last)

    def pointer_open_popup(self):
        need(self.bound_window()==self.expected_window,'FOREGROUND_FIREFOX_CHANGED')
        need(self.bound_profile_uuid()==self.expected_uuid,'PROFILE_UUID_UNAVAILABLE')
        need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')
        need(not self.documents(self.popup_uri),'POPUP_PREEXISTING_UNAVAILABLE')
        self.pointer_click('EXTENSIONS')
        started=time.monotonic();deadline=min(started+3.0,self.expires)
        candidate=self.settle_pointer_primary(deadline,started)
        self._settled_primary_panel=getattr(self,'_last_primary_panel',None)
        need(self._settled_primary_panel is not None,'POINTER_PANEL_SCOPE_UNAVAILABLE')
        need(time.monotonic()<deadline,'POINTER_SETTLEMENT_TIMEOUT')
        try:
            self.pointer_click('PRIMARY',expected_snapshot=candidate)
        except Stop as exc:
            reason=str(exc)
            if reason in {'POINTER_TARGET_UNAVAILABLE','TOOLBAR_SOURCE_MARKER_UNAVAILABLE','POINTER_PANEL_CHANGED'}:
                self.publish_pointer_menu('TARGET_REBIND_UNAVAILABLE')
            elif reason in {'POINTER_HIT_UNAVAILABLE','ACCESSIBILITY_GEOMETRY_UNAVAILABLE','NATIVE_GEOMETRY_UNAVAILABLE'}:
                self.publish_pointer_menu('GEOMETRY_UNAVAILABLE' if self._primary_stage=='GEOMETRY_UNAVAILABLE' else 'AX_NATIVE_UNAVAILABLE')
            elif reason in {'POINTER_AX_UNAVAILABLE','POINTER_NATIVE_UNAVAILABLE','POINTER_XRES_UNAVAILABLE',
                            'POINTER_XRES_NAMESPACE_UNAVAILABLE','POINTER_XRES_AMBIGUOUS','POINTER_XRES_FOREIGN','POINTER_XRES_PATH_CHANGED'}:
                self.publish_pointer_menu('AX_NATIVE_UNAVAILABLE')
            raise
        observed=self.await_value(self.popup,'TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE')
        need(self.bound_window()==self.expected_window,'FOREGROUND_FIREFOX_CHANGED')
        need(self.bound_profile_uuid()==self.expected_uuid and self.popup()==observed,'PROFILE_UUID_UNAVAILABLE')
        need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')
        self.mark_pointer_progress('POPUP_ORIGIN_BOUND')
        return observed

    def open_popup(self):
        need(self.bound_window()==self.expected_window,'FOREGROUND_FIREFOX_CHANGED')
        need(self.bound_profile_uuid()==self.expected_uuid, 'PROFILE_UUID_UNAVAILABLE')
        need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')
        need(not self.documents(self.popup_uri), 'POPUP_PREEXISTING_UNAVAILABLE')
        self.key('ctrl+l')
        roles = {self.ax.Role.PUSH_BUTTON, self.ax.Role.PUSH_BUTTON_MENU, self.ax.Role.MENU_ITEM, self.ax.Role.TOGGLE_BUTTON}
        extensions = self.focus({'Extensions'}, roles, required_window=self.expected_window)
        self.observe_chrome_focus(extensions, {'Extensions'}, roles)
        self.mark_popup_progress('EXTENSIONS_FOCUSED')
        self.activate(extensions, {'Extensions'}, roles, chrome=True, source_check=True)
        self.mark_popup_progress('EXTENSIONS_ACTIVATION_RETURNED')
        action = None
        for step in ('Tab', 'Down', 'Up'):
            try: action = self.focus({identity.EXTENSION_NAME}, roles, step=step, attempts=8, required_window=self.expected_window); break
            except Stop as exc:
                if str(exc) != 'NAMED_KEY_FOCUS_UNAVAILABLE': raise
        need(action is not None and primary_action(action[0].get_name()), 'PRIMARY_ACTION_UNAVAILABLE')
        self.observe_chrome_focus(action, {identity.EXTENSION_NAME}, roles, panel=True)
        self.mark_popup_progress('PRIMARY_FOCUSED')
        self.activate(action, {identity.EXTENSION_NAME}, roles, chrome=True, panel=True, source_check=True)
        self.mark_popup_progress('PRIMARY_ACTIVATION_RETURNED')
        observed=self.await_value(self.popup, 'TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE')
        need(self.bound_window()==self.expected_window,'FOREGROUND_FIREFOX_CHANGED')
        need(self.bound_profile_uuid()==self.expected_uuid and self.popup()==observed, 'PROFILE_UUID_UNAVAILABLE')
        need(checked_xpi(self.scope['xpiPath'])==self.xpi_signature,'XPI_UNAVAILABLE')
        self.mark_popup_progress('POPUP_ORIGIN_BOUND')
        return observed

    def listing_returned(self):
        listing = self.document(LISTING)
        return not self.documents(self.popup_uri) and listing is not None and bool(
            self.matching({TITLE}, {self.ax.Role.HEADING}, root=listing[0]))

    def read_focus(self, bound):
        node, window = self.focus({'Read this listing'}, {self.ax.Role.PUSH_BUTTON}, document=bound[0])
        need(window == bound[1] and self.popup() == bound and self.document_ancestor(node) == bound[0],
             'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        return node, window


def run(scope, ax, facts, driver_type=Driver, variant='keyboard'):
    need(variant in ('keyboard','pointer'),'EXPLICIT_LINUX_SCOPE_REQUIRED')
    facts['inputVariant']=variant.upper()
    driver = driver_type(scope, ax)
    driver.pointer_progress=lambda value: facts.__setitem__('pointerProgress',value)
    driver.pointer_gate_evidence=lambda value: facts.__setitem__('pointerGateDiagnostic',value)
    driver.pointer_menu_evidence=lambda value: facts.__setitem__('pointerMenuDiagnostic',value)
    driver.settlement_trace=lambda value: facts.__setitem__('pointerSettlementTrace',value)
    driver.popup_phase='FIRST'
    driver.popup_progress=lambda value: facts.__setitem__('firstPopupProgress' if driver.popup_phase=='FIRST' else 'reopenPopupProgress',value)
    driver.install_progress = lambda value: facts.__setitem__('installProgress', value)
    driver.chooser_progress = lambda value: facts.__setitem__('chooserProgress', value)
    driver.card_diagnostic = lambda value: facts.__setitem__('cardDiagnostic', value)
    driver.item_evidence = lambda value: facts.__setitem__('temporaryItem', value)
    def inventory_evidence(value):
        facts['installEvidence']=value
        if value['after']=='ACTIVE_MATCH':facts['packageChannel']='ABOUT_DEBUGGING_TEMPORARY_XPI'
    driver.inventory_evidence = inventory_evidence
    facts['stage'] = 'TEMPORARY_INSTALL'
    uuid = driver.install()
    if 'cardDiagnostic' in facts:
        facts['cardDiagnostic'].pop('sourceCardStep', None)
        facts['cardDiagnostic'].pop('sourceBody', None)
    recheck = getattr(driver, 'recheck_source_anchored_card', None)
    if recheck is not None: recheck()
    driver.popup_uri = 'moz-extension://' + uuid + '/popup.html'
    facts['packageChannel'] = 'ABOUT_DEBUGGING_TEMPORARY_XPI'
    facts['stage'] = 'OWNED_LISTING'
    driver.goto(LISTING)
    driver.await_value(lambda: driver.listing_returned(), 'OWNED_LISTING_UNAVAILABLE')
    facts['stage'] = 'FIRST_TOOLBAR_OPEN'
    if variant=='pointer':
        driver.bind_pointer_listing()
        active=driver.pointer_open_popup()
        if 'installEvidence' in facts:facts['installEvidence']['popupOrigin']='NAMED_POPUP_MATCH'
        names=driver.text(active[0])
        need('Listing preview' in names and TITLE not in names and EXCERPT not in names,'INITIAL_POPUP_UNAVAILABLE')
        need(driver.popup()==active,'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
        facts['pointerInitialPreview']='EMPTY_OBSERVED';driver.pointer_progress('INITIAL_EMPTY_OBSERVED')
        facts['stage']='POINTER_READ'
        driver.pointer_click('READ',active)
        required={TITLE,EXCERPT,LISTING,'Odoo Recruitment · Job 1','Employer not identified on this listing.','Read at'}
        def pointer_preview():
            if driver.popup()!=active:return None
            values=driver.text(active[0])
            return required.issubset(values) and any(UTC_READ.fullmatch(item) for item in values) and driver.popup()==active
        driver.await_value(pointer_preview,'PREVIEW_FIELDS_UNAVAILABLE',seconds=8)
        facts['pointerPreview']='SYNTHETIC_PROVENANCE_FIELDS_OBSERVED';driver.pointer_progress('PREVIEW_OBSERVED')
        # The pointer journey does not establish the separate keyboard journey.
        raise Stop('POINTER_PREVIEW_ONLY')
    first = driver.open_popup()
    if 'installEvidence' in facts: facts['installEvidence']['popupOrigin']='NAMED_POPUP_MATCH'
    driver.read_focus(first); driver.popup_progress('READ_FOCUSED')
    names = driver.text(first[0])
    need('Listing preview' in names and TITLE not in names and EXCERPT not in names, 'INITIAL_POPUP_UNAVAILABLE')
    facts['initialPreview'] = 'EMPTY_OBSERVED'
    need(driver.popup() == first, 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
    driver.assert_popup_focus(first)
    driver.key('Escape', window=first[1]);driver.popup_progress('ESCAPE_DISPATCHED')
    driver.await_value(driver.listing_returned, 'BROWSER_RETURN_UNAVAILABLE')
    facts['firstEscape'] = 'LISTING_CONTEXT_OBSERVED'
    facts['stage'] = 'KEYBOARD_REOPEN_AND_READ'
    driver.popup_phase='REOPEN'
    active = driver.open_popup(); facts['keyboardOpen'] = 'NAMED_ACTION_AND_POPUP_OBSERVED'
    control = driver.read_focus(active); driver.popup_progress('READ_FOCUSED'); facts['readFocus'] = 'NAMED_FOCUS_OBSERVED'
    driver.activate(control, {'Read this listing'}, {ax.Role.PUSH_BUTTON}, document=active[0])
    driver.popup_progress('READ_ACTIVATION_RETURNED'); facts['readEnter'] = 'NATIVE_DISPATCH_RETURNED'
    required = {TITLE, EXCERPT, LISTING, 'Odoo Recruitment · Job 1', 'Employer not identified on this listing.', 'Read at'}
    def preview():
        if driver.popup() != active: return None
        names = driver.text(active[0])
        return required.issubset(names) and any(UTC_READ.fullmatch(item) for item in names) and driver.popup() == active
    driver.await_value(preview, 'PREVIEW_FIELDS_UNAVAILABLE', seconds=8)
    facts['preview'] = 'SYNTHETIC_PROVENANCE_FIELDS_OBSERVED'
    try:
        rect = driver.rect(active[0]); facts['popupNativeWidth'], facts['popupNativeHeight'] = rect.width, rect.height
    except Exception: pass
    need(driver.popup() == active, 'POPUP_DOCUMENT_FOCUS_UNAVAILABLE')
    driver.assert_popup_focus(active)
    driver.key('Escape', window=active[1]);driver.popup_progress('ESCAPE_DISPATCHED')
    driver.await_value(driver.listing_returned, 'BROWSER_RETURN_UNAVAILABLE')
    facts['secondEscape'] = 'LISTING_CONTEXT_OBSERVED'
    facts['stage'], facts['outcome'] = 'COMPLETE', 'READ_PREVIEW_OBSERVED'


REASONS = frozenset({'NONROOT_SCOPE_UNAVAILABLE','SCOPED_FILE_UNAVAILABLE','SCOPE_UNAVAILABLE','DISPLAY_SCOPE_UNAVAILABLE',
    'XPI_UNAVAILABLE','FIREFOX_IDENTITY_UNAVAILABLE','FIREFOX_IDENTITY_CHANGED',
    'NATIVE_INPUT_UNAVAILABLE','FOREGROUND_FIREFOX_UNAVAILABLE','FOREGROUND_FIREFOX_CHANGED','JOURNEY_DEADLINE',
    'ACCESSIBILITY_TREE_UNAVAILABLE','ACCESSIBILITY_BUS_UNAVAILABLE','FIREFOX_ACCESSIBILITY_UNAVAILABLE',
    'ACCESSIBILITY_GEOMETRY_UNAVAILABLE','NATIVE_GEOMETRY_UNAVAILABLE','NAMED_KEY_FOCUS_UNAVAILABLE',
    'NAMED_ACTION_BINDING_UNAVAILABLE','POPUP_DOCUMENT_FOCUS_UNAVAILABLE','ADDRESS_BAR_FOCUS_UNAVAILABLE',
    'ADDRESS_FOCUS_MISSING','ADDRESS_FOCUS_DUPLICATE','ADDRESS_TARGET_UNAVAILABLE',
    'ADDRESS_FRAME_UNAVAILABLE','ADDRESS_GEOMETRY_UNAVAILABLE',
    'DEBUGGING_DOCUMENT_UNAVAILABLE',
    'DEBUG_INITIAL_MISSING','DEBUG_INITIAL_DUPLICATE','DEBUG_INITIAL_AX_UNAVAILABLE','DEBUG_INITIAL_FRAME_MISMATCH','DEBUG_INITIAL_REPLACED',
    'DEBUG_SELECTED_MISSING','DEBUG_SELECTED_DUPLICATE','DEBUG_SELECTED_AX_UNAVAILABLE','DEBUG_SELECTED_FRAME_MISMATCH','DEBUG_SELECTED_REPLACED',
    'TOOLBAR_BINDING_UNAVAILABLE','TOOLBAR_SOURCE_MARKER_UNAVAILABLE',
    'NATIVE_CHOOSER_UNAVAILABLE','CHOOSER_PARENT_TITLE_UNAVAILABLE','CHOOSER_NOT_OBSERVED',
    'CHOOSER_OWNERSHIP_UNAVAILABLE','CHOOSER_LOCATION_BEFORE_UNAVAILABLE','CHOOSER_LOCATION_AFTER_UNAVAILABLE',
    'CHOOSER_FOREGROUND_UNAVAILABLE','CHOOSER_PID_UNAVAILABLE','CHOOSER_NATIVE_TITLE_UNAVAILABLE',
    'CHOOSER_NATIVE_TYPE_UNAVAILABLE','CHOOSER_NATIVE_MODAL_UNAVAILABLE','CHOOSER_TRANSIENT_UNAVAILABLE',
    'CHOOSER_AX_DIALOG_UNAVAILABLE','CHOOSER_AX_MODAL_UNAVAILABLE','CHOOSER_GEOMETRY_UNAVAILABLE',
    'POST_CHOOSER_FOREGROUND_UNAVAILABLE','POST_CHOOSER_FOREIGN_WINDOW','POST_CHOOSER_AX_UNAVAILABLE',
    'POST_CHOOSER_DOCUMENT_DUPLICATE','POST_CHOOSER_DOCUMENT_REPLACED',
    'POST_CHOOSER_PARENT_UNAVAILABLE','POST_CHOOSER_DOCUMENT_UNAVAILABLE','POST_CHOOSER_FRAME_UNAVAILABLE',
    'CHOOSER_X_GEOMETRY_UNAVAILABLE','CHOOSER_AX_RECT_UNAVAILABLE','CHOOSER_RECT_MISMATCH',
    'CHOOSER_CTRL_L_CALL_UNAVAILABLE','CHOOSER_LOCATION_WAIT_CALL_UNAVAILABLE',
    'CHOOSER_LOCATION_RECHECK_CALL_UNAVAILABLE','CHOOSER_SELECT_ALL_CALL_UNAVAILABLE',
    'CHOOSER_SELECTION_CHECK_CALL_UNAVAILABLE','CHOOSER_TYPE_CALL_UNAVAILABLE','CHOOSER_READBACK_CALL_UNAVAILABLE',
    'CHOOSER_LOC_BEFORE_NO_FOCUS','CHOOSER_LOC_BEFORE_AMBIGUOUS','CHOOSER_LOC_BEFORE_ROLE','CHOOSER_LOC_BEFORE_STATE','CHOOSER_LOC_BEFORE_WITNESS','CHOOSER_LOC_BEFORE_OWNER','CHOOSER_LOC_BEFORE_GEOMETRY','CHOOSER_LOC_BEFORE_VALUE','CHOOSER_LOC_BEFORE_CHANGED','CHOOSER_LOC_BEFORE_AX',
    'CHOOSER_LOC_AFTER_NO_FOCUS','CHOOSER_LOC_AFTER_AMBIGUOUS','CHOOSER_LOC_AFTER_ROLE','CHOOSER_LOC_AFTER_STATE','CHOOSER_LOC_AFTER_WITNESS','CHOOSER_LOC_AFTER_OWNER','CHOOSER_LOC_AFTER_GEOMETRY','CHOOSER_LOC_AFTER_VALUE','CHOOSER_LOC_AFTER_CHANGED','CHOOSER_LOC_AFTER_AX',
    'CHOOSER_LOC_BEFORE_TEXT','CHOOSER_LOC_BEFORE_COUNT','CHOOSER_LOC_BEFORE_NONEMPTY','CHOOSER_LOC_BEFORE_SELECTION',
    'CHOOSER_LOC_AFTER_TEXT','CHOOSER_LOC_AFTER_COUNT','CHOOSER_LOC_AFTER_READ',
    'CHOOSER_LOC_AFTER_NATIVE_READ_UNAVAILABLE','CHOOSER_LOC_AFTER_RECHECK_TIMEOUT',
    'TEMPORARY_CARD_UNAVAILABLE','TEMPORARY_CARD_RECHECK_UNAVAILABLE','POPUP_PREEXISTING_UNAVAILABLE',
    'SUPPORT_INITIAL_UNAVAILABLE','SUPPORT_INITIAL_CONFLICT','SUPPORT_FINAL_UNAVAILABLE','SUPPORT_FINAL_CONFLICT','SUPPORT_FINAL_NO_MATCH',
    'PROFILE_UUID_UNAVAILABLE','PROFILE_UUID_NOT_NEW',
    'POINTER_PANEL_TREE_UNAVAILABLE','POINTER_PANEL_NOT_FOUND','POINTER_PANEL_AMBIGUOUS','POINTER_PANEL_SCOPE_UNAVAILABLE','POINTER_PANEL_CHANGED','POINTER_PRIMARY_NOT_FOUND','POINTER_PRIMARY_AMBIGUOUS',
    'POINTER_HIT_UNAVAILABLE','POINTER_NATIVE_UNAVAILABLE','POINTER_XRES_UNAVAILABLE','POINTER_XRES_NAMESPACE_UNAVAILABLE','POINTER_XRES_AMBIGUOUS','POINTER_XRES_FOREIGN','POINTER_XRES_PATH_CHANGED','POINTER_AX_UNAVAILABLE','POINTER_SETTLEMENT_TIMEOUT','POINTER_TARGET_UNAVAILABLE','POINTER_PREVIEW_ONLY','PRIMARY_ACTION_UNAVAILABLE','TOOLBAR_POPUP_DOCUMENT_UNAVAILABLE','OWNED_LISTING_UNAVAILABLE',
    'INITIAL_POPUP_UNAVAILABLE','BROWSER_RETURN_UNAVAILABLE','PREVIEW_FIELDS_UNAVAILABLE','EXPLICIT_LINUX_SCOPE_REQUIRED',
    'DEPENDENCY_UNAVAILABLE'})


def main(argv):
    facts = {'schema':'firefox-popup-journey-v1','outcome':'INCOMPLETE','stage':'PREFLIGHT',
             'compact':'NOT_MEASURED','cssViewport':'NOT_MEASURED','paintedFocus':'NOT_MEASURED',
             'unsupported':'NOT_RUN','denial':'NOT_RUN'}
    try:
        need(sys.platform == 'linux' and (len(argv)==1 or
             (len(argv)==3 and argv[1]=='--variant' and argv[2] in ('keyboard','pointer'))),
             'EXPLICIT_LINUX_SCOPE_REQUIRED')
        variant='keyboard' if len(argv)==1 else argv[2]
        need(identity is not None, 'DEPENDENCY_UNAVAILABLE')
        scope = checked_scope(argv[0])
        import gi
        gi.require_version('Atspi', '2.0')
        from gi.repository import Atspi
        need(Atspi.init() in (0, 1), 'ACCESSIBILITY_BUS_UNAVAILABLE')
        Atspi.set_timeout(700, 1200)
        run(scope, Atspi, facts, variant=variant)
    except Stop as exc:
        facts['reason'] = str(exc) if str(exc) in REASONS else 'HOSTED_INTERACTION_UNAVAILABLE'
    except (Exception, KeyboardInterrupt):
        facts['reason'] = 'HOSTED_INTERACTION_UNAVAILABLE'
    print(json.dumps(facts, sort_keys=True, separators=(',', ':')))
    return 0 if facts['outcome'] == 'READ_PREVIEW_OBSERVED' else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
