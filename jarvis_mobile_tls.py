"""Create a local, user-installed CA and an IP certificate for phone HTTPS."""
import hashlib
import os
from pathlib import Path
import secrets
import shutil
import ssl
import subprocess
import tempfile

from jarvis_mobile import private_address


def openssl_path():
    found=shutil.which('openssl')
    if found:return found
    for candidate in (Path(r'C:\Program Files\Git\usr\bin\openssl.exe'),
                      Path(r'C:\Program Files\Git\mingw64\bin\openssl.exe')):
        if candidate.is_file():return str(candidate)
    raise ValueError('OpenSSL is required for phone HTTPS. Install OpenSSL or Git for Windows.')


def tls_directory(host):
    if not private_address(host):raise ValueError('A private IPv4 address is required')
    return Path.home()/'.jarvis-local'/'mobile-tls'/host


def certificate_info(host):
    folder=tls_directory(host)
    if not all((folder/name).is_file() for name in ('server.pem','server.key','ca.cer')):return None
    return {'folder':folder,'host':host,'fingerprint':hashlib.sha256((folder/'ca.cer').read_bytes()).hexdigest().upper()}


def prepare_tls(host):
    folder=tls_directory(host)
    existing=certificate_info(host)
    exe=openssl_path()
    if existing:
        check=subprocess.run([exe,'x509','-checkend','86400','-noout','-in',str(folder/'server.pem')],
                             capture_output=True,timeout=15)
        if check.returncode==0:
            tls_context(existing);return existing
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    with tempfile.TemporaryDirectory(prefix='setup-',dir=folder) as tmp:
        tmp=Path(tmp)
        name='JARVIS Mobile CA '+secrets.token_hex(4)
        (tmp/'ca.cnf').write_text('[req]\nprompt=no\ndistinguished_name=dn\n[dn]\nCN='+name+
            '\n[ca_ext]\nbasicConstraints=critical,CA:TRUE,pathlen:0\n'
            'keyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n',encoding='ascii')
        (tmp/'server.cnf').write_text('[req]\nprompt=no\ndistinguished_name=dn\n[dn]\nCN=JARVIS Mobile\n'
            '[server_ext]\nbasicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n'
            'extendedKeyUsage=serverAuth\nsubjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n'
            'subjectAltName=IP:'+host+'\n',encoding='ascii')
        def run(*args):
            try:r=subprocess.run([exe,*args],cwd=tmp,capture_output=True,timeout=60)
            except subprocess.TimeoutExpired as exc:raise ValueError('OpenSSL timed out') from exc
            if r.returncode:raise ValueError('OpenSSL could not create the phone certificate: '+r.stderr.decode(errors='replace')[-400:])
        run('req','-x509','-newkey','rsa:3072','-nodes','-keyout','ca.key','-out','ca.pem',
            '-days','3650','-sha256','-config','ca.cnf','-extensions','ca_ext')
        run('req','-new','-newkey','rsa:2048','-nodes','-keyout','server.key','-out','server.csr',
            '-config','server.cnf')
        run('x509','-req','-in','server.csr','-CA','ca.pem','-CAkey','ca.key','-set_serial',
            '0x'+secrets.token_hex(16),'-out','server.pem','-days','365','-sha256',
            '-extfile','server.cnf','-extensions','server_ext')
        run('x509','-in','ca.pem','-outform','DER','-out','ca.cer')
        for name in ('server.pem','server.key','ca.cer'):
            dest=folder/name
            shutil.copyfile(tmp/name,dest)
            if os.name!='nt':dest.chmod(0o600)
    return certificate_info(host)


def tls_context(info):
    context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version=ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(str(info['folder']/'server.pem'),str(info['folder']/'server.key'))
    return context
