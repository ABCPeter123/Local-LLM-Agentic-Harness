"""Tests for opt-in mobile pairing and HTTP access."""
import http.client
import json
import threading
import unittest

from jarvis_mobile import MobileAccess, mobile_address, private_address
from jarvis_ui import Hub, LocalServer, MobileService, handler_for
from unittest.mock import patch
from types import SimpleNamespace


class MobileTests(unittest.TestCase):
    def test_private_addresses(self):
        self.assertEqual(mobile_address('192.168.1.20'), '192.168.1.20')
        for address in ('127.0.0.1', '0.0.0.0', '8.8.8.8', 'example.com'):
            self.assertIsNone(private_address(address))
        with self.assertRaises(ValueError):mobile_address('8.8.8.8')

    def test_tailscale_address_must_match_the_local_client(self):
        with patch('jarvis_mobile.tailscale_address', return_value='100.80.1.5'):
            self.assertEqual(mobile_address('100.80.1.5'),'100.80.1.5')
            self.assertIsNone(private_address('100.80.1.6'))
        with patch('jarvis_mobile.tailscale_address', return_value=None):
            self.assertIsNone(private_address('100.80.1.5'))

    def test_tailscale_address_uses_only_local_client_ip(self):
        from jarvis_mobile import tailscale_address
        with patch('jarvis_mobile.shutil.which',return_value='tailscale'), \
             patch('jarvis_mobile.subprocess.run',return_value=SimpleNamespace(stdout='100.80.1.5\n')) as run:
            self.assertEqual(tailscale_address(),'100.80.1.5')
            self.assertEqual(run.call_args.args[0],['tailscale','ip','-4'])
        with patch('jarvis_mobile.shutil.which',return_value='tailscale'), \
             patch('jarvis_mobile.subprocess.run',return_value=SimpleNamespace(stdout='8.8.8.8\n')):
            self.assertIsNone(tailscale_address())

    def test_pairing_and_api_require_session_and_token(self):
        hub = Hub(); mobile = MobileAccess()
        server = LocalServer(('127.0.0.1', 0), handler_for(hub, None, mobile=mobile))
        thread = threading.Thread(target=server.serve_forever, daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        def request(method, path, headers=None, body=None):
            conn = http.client.HTTPConnection('127.0.0.1', server.server_address[1], timeout=3)
            try:
                conn.request(method, path, body=body, headers=headers or {})
                response=conn.getresponse();return response.status,dict(response.getheaders()),response.read()
            finally:conn.close()
        self.assertEqual(request('GET','/')[0],403)
        self.assertEqual(request('GET','/app.js')[0],403)
        self.assertEqual(request('GET','/?pair=wrong')[0],403)
        pairing=mobile.pending()
        status,headers,_=request('GET','/?pair='+pairing)
        self.assertEqual(status,303)
        cookie=headers['Set-Cookie'].split(';',1)[0]
        self.assertIn('HttpOnly',headers['Set-Cookie']);self.assertIn('SameSite=Strict',headers['Set-Cookie'])
        self.assertEqual(request('GET','/?pair='+pairing)[0],403)
        self.assertEqual(request('GET','/',{'Cookie':cookie})[0],200)
        status,_,worklet=request('GET','/phone-audio-worklet.js',{'Cookie':cookie})
        self.assertEqual(status,200)
        self.assertIn(b'jarvis-phone-capture',worklet)
        self.assertEqual(request('GET','/api/events',{'Cookie':cookie})[0],403)
        auth={'Cookie':cookie,'X-Jarvis-Token':hub.token}
        self.assertEqual(request('GET','/api/events',auth)[0],200)
        hub.mobile_transcriber=SimpleNamespace(available=True,transcribe=lambda audio:'Phone message')
        status,_,body=request('GET','/api/events',auth)
        self.assertTrue(json.loads(body)['mobile_mic_available'])
        status,_,body=request('POST','/api/phone/transcribe',auth,json.dumps({'audio':'YQ=='}))
        self.assertEqual(status,200)
        self.assertEqual(json.loads(body)['text'],'Phone message')
        self.assertEqual(request('POST','/api/task',auth,json.dumps(
            {'text':'Hello','source':'phone','request_id':'bad'}))[0],400)
        ident='a'*32
        self.assertEqual(request('POST','/api/task',auth,json.dumps(
            {'text':'Hello','source':'phone','request_id':ident}))[0],202)
        job=hub.jobs.get_nowait()
        self.assertEqual((job.source,job.request_id),('phone',ident))
        hub.finish(job,{'answer':'Hello back','status':'completed'})
        self.assertTrue(any(e['kind']=='answer' and e['data'].get('request_id')==ident for e in hub.events))
        for path in ('/api/voice','/api/talk','/api/record','/api/finish-listening','/api/speech'):
            self.assertEqual(request('POST',path,auth,json.dumps({'enabled':True}))[0],403)
        self.assertEqual(request('POST','/api/speech',{**auth,'Origin':'http://evil.example'},json.dumps({'enabled':False}))[0],403)
        self.assertEqual(request('GET','/',{**auth,'Host':'evil.example'})[0],403)
        self.assertEqual(request('GET','/api/mobile/pairing',auth)[0],403)
        self.assertEqual(request('POST','/api/mobile/new-code',auth,'{}')[0],403)
        modes=[]
        hub.set_freefall_autonomous=lambda enabled:modes.append(enabled)
        self.assertEqual(request('POST','/api/freefall/control-mode',auth,json.dumps({'mode':'autonomous'}))[0],200)
        self.assertEqual(modes,[True])

    def test_new_code_preserves_existing_sessions_and_stop_revokes_access(self):
        hub=Hub();service=MobileService(hub,None,None,0);self.addCleanup(service.stop)
        with patch('jarvis_mobile.mobile_address',return_value='127.0.0.1'), \
             patch('jarvis_mobile_tls.certificate_info',return_value=None):
            first=service.start();token=first['url'].split('pair=')[1]
            cookie=service.access.pair(token)
            self.assertTrue(service.access.authenticated(cookie.split(';',1)[0]))
            second=service.start(new_code=True)
            self.assertNotEqual(first['url'],second['url'])
            self.assertTrue(service.access.authenticated(cookie.split(';',1)[0]))
            self.assertFalse(service.access.pair(token))
            self.assertTrue(service.access.pair(second['url'].split('pair=')[1]))
            access=service.access
            self.assertFalse(service.stop()['enabled'])
            self.assertFalse(access.authenticated(cookie.split(';',1)[0]))

    def test_pairing_rejects_non_ascii(self):
        self.assertFalse(MobileAccess().pair('错误'))


if __name__ == '__main__':unittest.main()
