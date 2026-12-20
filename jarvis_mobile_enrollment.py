"""Temporary, download-only LAN service for phone certificate enrollment."""
import hashlib
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import plistlib
import secrets
import socket
import threading
import time
import uuid


def apple_profile(certificate):
    fingerprint=hashlib.sha256(certificate).hexdigest().upper()
    namespace=uuid.UUID('9dc16dc5-7806-41b5-a764-2f31286d7be5')
    def ident(kind):return str(uuid.uuid5(namespace,fingerprint+kind)).upper()
    payload={'PayloadType':'com.apple.security.root','PayloadVersion':1,
             'PayloadIdentifier':'local.jarvis.mobile.ca.'+fingerprint.lower(),
             'PayloadUUID':ident('certificate'),'PayloadDisplayName':'JARVIS Mobile CA',
             'PayloadDescription':'Certificate SHA-256: '+fingerprint,
             'PayloadCertificateFileName':'JARVIS-Mobile-CA.cer','PayloadContent':certificate}
    profile={'PayloadType':'Configuration','PayloadVersion':1,
             'PayloadIdentifier':'local.jarvis.mobile.profile.'+fingerprint.lower(),
             'PayloadUUID':ident('profile'),'PayloadDisplayName':'JARVIS Mobile Certificate',
             'PayloadDescription':'Local JARVIS HTTPS certificate. Verify its fingerprint on the PC.',
             'PayloadContent':[payload]}
    return plistlib.dumps(profile,fmt=plistlib.FMT_XML)


class EnrollmentService:
    """Only serves a public certificate, for a short time after an explicit action."""
    def __init__(self):
        self.lock=threading.RLock();self.server=None;self.thread=None;self.timer=None
        self.url=None;self.deadline=0;self.token=None

    def info(self):
        with self.lock:return self.url if time.monotonic()<self.deadline else None

    def start(self,host,preferred_port,certificate):
        with self.lock:
            self.stop()
            token=secrets.token_urlsafe(32);deadline=time.monotonic()+600
            profile=apple_profile(certificate)
            class Handler(BaseHTTPRequestHandler):
                def setup(self):
                    self.request.settimeout(10);super().setup()
                def log_message(self,*args):pass
                def do_GET(self):
                    address,port=self.server.server_address[:2]
                    if (self.headers.get('Host')!=f'{address}:{port}' or
                            time.monotonic()>=deadline or
                            self.path not in ('/enroll/'+token,'/enroll/'+token+'/apple','/enroll/'+token+'/android')):
                        self.send_error(404);return
                    agent=self.headers.get('User-Agent','')
                    if self.path.endswith('/apple') or (self.path=='/enroll/'+token and
                            any(x in agent for x in ('iPhone','iPad','iPod','Macintosh'))):
                        body=profile;ctype='application/x-apple-aspen-config';name='JARVIS-Mobile.mobileconfig'
                    elif self.path.endswith('/android') or (self.path=='/enroll/'+token and 'Android' in agent):
                        body=certificate;ctype='application/x-x509-ca-cert';name='JARVIS-Mobile-CA.cer'
                    else:
                        body=('<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">'
                              '<title>JARVIS certificate</title><h1>JARVIS certificate</h1>'
                              '<p>Verify the certificate fingerprint against JARVIS before trusting it.</p>'
                              f'<p><a href="/enroll/{token}/apple">iPhone or iPad profile</a></p>'
                              f'<p><a href="/enroll/{token}/android">Android certificate</a></p>').encode()
                        ctype='text/html; charset=utf-8';name=None
                    self.send_response(200);self.send_header('Content-Type',ctype)
                    if name:self.send_header('Content-Disposition',f'attachment; filename="{name}"')
                    self.send_header('Content-Length',str(len(body)))
                    self.send_header('Cache-Control','no-store');self.send_header('Referrer-Policy','no-referrer')
                    self.send_header('X-Content-Type-Options','nosniff')
                    self.send_header('Content-Security-Policy',"default-src 'none'; frame-ancestors 'none'")
                    self.end_headers()
                    try:self.wfile.write(body)
                    except (BrokenPipeError,ConnectionResetError):pass
            class Server(ThreadingHTTPServer):
                daemon_threads=True
                allow_reuse_address=False
                def server_bind(self):
                    if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):
                        self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
                    super().server_bind()
            try:server=Server((host,preferred_port),Handler)
            except OSError:server=Server((host,0),Handler)
            port=server.server_address[1]
            self.server=server;self.token=token;self.deadline=deadline
            self.url=f'http://{host}:{port}/enroll/{token}'
            self.thread=threading.Thread(target=server.serve_forever,name='jarvis-enrollment',daemon=True)
            self.thread.start()
            self.timer=threading.Timer(600,self.stop,args=(token,));self.timer.daemon=True;self.timer.start()
            return self.url

    def stop(self,token=None):
        with self.lock:
            if token and token!=self.token:return
            if self.timer:self.timer.cancel();self.timer=None
            if self.server:
                self.server.shutdown();self.server.server_close();self.thread.join(timeout=2)
            self.server=None;self.thread=None;self.url=None;self.token=None;self.deadline=0
