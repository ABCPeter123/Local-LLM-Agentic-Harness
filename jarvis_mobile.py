"""Opt-in, one-use pairing for the JARVIS interface on a trusted LAN."""
from http.cookies import CookieError, SimpleCookie
import hmac
import ipaddress
import secrets
import socket
import threading

PRIVATE = tuple(ipaddress.ip_network(x) for x in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))


def private_address(value):
    try:
        address = ipaddress.IPv4Address(value)
        return str(address) if any(address in network for network in PRIVATE) else None
    except ipaddress.AddressValueError:
        return None


def mobile_address(override=None):
    if override:
        address = private_address(override)
        if not address:raise ValueError('Mobile address must be a private IPv4 address')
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
