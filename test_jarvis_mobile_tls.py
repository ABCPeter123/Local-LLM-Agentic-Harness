"""Verify the local phone certificate against its CA and IP address."""
import socket
import ssl
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from jarvis_mobile_tls import openssl_path,prepare_tls,tls_context


class MobileTlsTests(unittest.TestCase):
    def test_certificate_validates_for_private_ip(self):
        try:openssl_path()
        except ValueError:self.skipTest('OpenSSL is unavailable')
        with tempfile.TemporaryDirectory() as tmp, patch('jarvis_mobile_tls.tls_directory',return_value=Path(tmp)/'tls'):
            info=prepare_tls('192.168.1.20')
            self.assertEqual(info['fingerprint'],prepare_tls('192.168.1.20')['fingerprint'])
            server_context=tls_context(info)
            ca=ssl.DER_cert_to_PEM_cert((info['folder']/'ca.cer').read_bytes())
            client_context=ssl.create_default_context(cadata=ca)
            with socket.socket() as listener:
                listener.bind(('127.0.0.1',0));listener.listen(1);listener.settimeout(5)
                errors=[]
                def serve():
                    try:
                        sock,_=listener.accept()
                        with server_context.wrap_socket(sock,server_side=True) as connection:
                            connection.sendall(b'ok')
                    except Exception as exc:errors.append(exc)
                thread=threading.Thread(target=serve,daemon=True);thread.start()
                with socket.create_connection(listener.getsockname(),timeout=5) as sock:
                    with client_context.wrap_socket(sock,server_hostname='192.168.1.20') as connection:
                        self.assertEqual(connection.recv(2),b'ok')
                thread.join(timeout=5);self.assertFalse(errors)


if __name__=='__main__':unittest.main()
