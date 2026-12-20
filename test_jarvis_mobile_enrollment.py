"""Check the temporary certificate download service."""
import http.client
import plistlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from jarvis_mobile_enrollment import EnrollmentService,apple_profile
from jarvis_ui import Hub,MobileService


class EnrollmentTests(unittest.TestCase):
    def test_profile_contains_only_the_public_certificate(self):
        cert=b'example public certificate'
        profile=plistlib.loads(apple_profile(cert))
        self.assertEqual(profile['PayloadType'],'Configuration')
        self.assertEqual(len(profile['PayloadContent']),1)
        payload=profile['PayloadContent'][0]
        self.assertEqual(payload['PayloadType'],'com.apple.security.root')
        self.assertEqual(payload['PayloadContent'],cert)

    def test_downloads_are_limited_to_the_enrollment_url(self):
        service=EnrollmentService();self.addCleanup(service.stop)
        url=urlsplit(service.start('127.0.0.1',0,b'public certificate'))
        def request(path,headers=None):
            conn=http.client.HTTPConnection(url.hostname,url.port,timeout=3)
            try:
                conn.request('GET',path,headers=headers or {})
                res=conn.getresponse();return res.status,res.getheader('Content-Type'),res.read()
            finally:conn.close()
        status,ctype,body=request(url.path,{'User-Agent':'iPhone Safari'})
        self.assertEqual(status,200);self.assertEqual(ctype,'application/x-apple-aspen-config')
        self.assertEqual(plistlib.loads(body)['PayloadContent'][0]['PayloadContent'],b'public certificate')
        status,ctype,body=request(url.path,{'User-Agent':'Android Chrome'})
        self.assertEqual((status,ctype,body),(200,'application/x-x509-ca-cert',b'public certificate'))
        self.assertEqual(request(url.path,{'Host':'evil.example'})[0],404)
        self.assertEqual(request('/api/events')[0],404)
        self.assertEqual(request(url.path)[1],'text/html; charset=utf-8')
        service.stop();self.assertIsNone(service.info())

    def test_desktop_service_controls_enrollment(self):
        with tempfile.TemporaryDirectory() as tmp, patch('jarvis_mobile.mobile_address',return_value='127.0.0.1'):
            folder=Path(tmp);(folder/'ca.cer').write_bytes(b'public certificate')
            service=MobileService(Hub(),None,None,0)
            service.tls={'host':'127.0.0.1','folder':folder,'fingerprint':'example'}
            try:
                self.assertTrue(service.start_enrollment()['enrollment_url'])
                self.assertIsNone(service.stop_enrollment()['enrollment_url'])
            finally:service.stop()


if __name__=='__main__':unittest.main()
