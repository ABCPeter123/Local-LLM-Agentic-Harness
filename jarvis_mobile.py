"""Opt-in, one-use pairing for the JARVIS interface on a trusted LAN."""
from http.cookies import CookieError, SimpleCookie
import hmac
import ipaddress
import secrets
import shutil
import socket
import subprocess
import threading

PRIVATE = tuple(ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
TAILSCALE_RANGE = ipaddress.ip_network('100.64.0.0/10')


def tailscale_address():
    """Return this PC's active Tailscale IPv4 address, if the local client reports one."""
    exe = shutil.which('tailscale.exe') or shutil.which('tailscale')
    if not exe:
        return None
    try:
        result = subprocess.run([exe, 'ip', '-4'], capture_output=True, text=True, timeout=3,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=True)
        value = (result.stdout or '').strip()
        address = ipaddress.IPv4Address(value)
        return str(address) if address in TAILSCALE_RANGE else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def private_address(value):
    try:
        address = ipaddress.IPv4Address(value)
        if any(address in network for network in PRIVATE):return str(address)
        if address in TAILSCALE_RANGE and str(address) == tailscale_address():return str(address)
        return None
    except ipaddress.AddressValueError:
        return None


def mobile_address(override=None):
    if override:
        address = private_address(override)
        if not address:raise ValueError('Mobile address must be a private IPv4 address or this PC’s active Tailscale address')
        return address
    candidates = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(('192.0.2.1', 9))
            candidates.append(sock.getsockname()[0])
    except OSError:pass
    try:candidates.extend(row[4][0] for row in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET))
    except OSError:pass
    for candidate in candidates:
        address = private_address(candidate)
        if address:return address
    raise ValueError('No private IPv4 address found. Set --mobile-address to the PC LAN address.')


class MobileAccess:
    def __init__(self,secure=False):
        self.pairing = secrets.token_urlsafe(32)
        self.sessions = set()
        self.lock = threading.Lock()
        self.secure = secure

    def renew(self):
        with self.lock:
            self.pairing = secrets.token_urlsafe(32)
            return self.pairing

    def pending(self):
        with self.lock:return self.pairing

    def revoke(self):
        with self.lock:
            self.pairing=None;self.sessions.clear()

    def pair(self, token):
        with self.lock:
            if (not self.pairing or not isinstance(token, str) or not token.isascii() or
                    not hmac.compare_digest(token, self.pairing)):return None
            self.pairing = None
            session = secrets.token_urlsafe(32)
            self.sessions.add(session)
            return 'jarvis_mobile='+session+'; HttpOnly; SameSite=Strict; Path=/'+('; Secure' if self.secure else '')

    def authenticated(self, header):
        try:
            cookie = SimpleCookie();cookie.load(header or '')
            value = cookie.get('jarvis_mobile')
            with self.lock:return bool(value and value.value in self.sessions)
        except (CookieError, TypeError, ValueError):return False
