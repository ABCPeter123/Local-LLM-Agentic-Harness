"""Unit tests for outbound phone calling, allowlist, audio conversion, and turn loop."""
import json
import os
import threading
import time
import unittest
from unittest.mock import patch

import jarvis_phone


class MockBackend(jarvis_phone.PhoneBackend):
    def __init__(self, fail_start=False, fail_hangup=False):
        self.fail_start = fail_start
        self.fail_hangup = fail_hangup
        self.started = []
        self.hung_up = []

    def start_call(self, to_number, from_number=None, media_url=None):
        if self.fail_start:
            raise jarvis_phone.PhoneBackendError('Provider unavailable')
        self.started.append((to_number, from_number))
        return 'CA_MOCK_12345'

    def hangup(self, provider_call_id):
        if self.fail_hangup:
            raise jarvis_phone.PhoneBackendError('Hangup failed')
        self.hung_up.append(provider_call_id)

    def get_call_status(self, provider_call_id):
        return 'in-progress'


class PhoneTests(unittest.TestCase):
    def test_status_requires_public_https_endpoint_without_making_a_call(self):
        env = {'JARVIS_TWILIO_ACCOUNT_SID':'AC_TEST', 'JARVIS_TWILIO_AUTH_TOKEN':'test-token',
               'JARVIS_TWILIO_FROM_NUMBER':'+15550001111', 'JARVIS_PHONE_MY_NUMBER':'+15551234567',
               'JARVIS_TWILIO_TWIML_URL':'http://127.0.0.1:8765/twiml'}
        with patch.dict(os.environ, env, clear=False):
            self.assertFalse(jarvis_phone.get_phone_status_info()['configured'])
            answer=jarvis_phone.phone_capability_answer()
            self.assertEqual(answer['status'],'incomplete')
            self.assertIn('publicly reachable',answer['answer'])
            os.environ['JARVIS_TWILIO_TWIML_URL']='https://phone.example.com/twiml'
            self.assertTrue(jarvis_phone.get_phone_status_info()['configured'])
            self.assertEqual(jarvis_phone.phone_capability_answer()['status'],'completed_unverified')
        self.assertFalse(jarvis_phone.is_public_https_url('https://192.168.1.1/twiml'))
    def test_allowlist_and_rejected_recipient(self):
        settings = {'my_number': '+15551234567', 'allowed_numbers': ['5559876543']}
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop('JARVIS_PHONE_MY_NUMBER', None)
            os.environ.pop('JARVIS_PHONE_ALLOWLIST', None)
            self.assertEqual(jarvis_phone.validate_recipient('(555) 123-4567', settings=settings), '+15551234567')
            self.assertEqual(jarvis_phone.validate_recipient('+15559876543', settings=settings), '+15559876543')
            with self.assertRaises(PermissionError):
                jarvis_phone.validate_recipient('+15550000000', settings=settings)
            with self.assertRaises(ValueError):
                jarvis_phone.validate_recipient('not-a-number', settings=settings)

    def test_confirmation_required_then_start_and_hangup(self):
        backend = MockBackend()
        mgr = jarvis_phone.CallManager(backend_factory=lambda: backend)
        settings = {'my_number': '+15551234567', 'from_number': '+15550001111', 'require_confirmation': True}

        res_unconfirmed = mgr.start_call('+15551234567', confirmed=False, settings=settings)
        self.assertEqual(res_unconfirmed['status'], 'confirmation_required')
        self.assertEqual(backend.started, [])

        res_started = mgr.start_call('+15551234567', confirmed=True, settings=settings)
        self.assertEqual(res_started['status'], 'dialing')
        self.assertEqual(res_started['provider_call_id'], 'CA_MOCK_12345')
        self.assertEqual(backend.started, [('+15551234567', '+15550001111')])

        status = mgr.get_status()
        self.assertEqual(status['status'], 'dialing')
        self.assertEqual(status['active_call']['call_id'], res_started['call_id'])

        hung = mgr.hangup()
        self.assertEqual(hung['status'], 'ended')
        self.assertEqual(backend.hung_up, ['CA_MOCK_12345'])

    def test_provider_error_marks_failed(self):
        backend = MockBackend(fail_start=True)
        mgr = jarvis_phone.CallManager(backend_factory=lambda: backend)
        settings = {'my_number': '+15551234567', 'from_number': '+15550001111', 'require_confirmation': False}
        with self.assertRaises(jarvis_phone.PhoneBackendError):
            mgr.start_call('+15551234567', confirmed=True, settings=settings)
        status = mgr.get_status()
        self.assertEqual(status['status'], 'idle')

    def test_audio_conversion_roundtrip(self):
        # 16 kHz float32 -> 8 kHz mu-law -> 16 kHz float32
        samples = [0.0, 0.25, 0.5, 0.25, 0.0, -0.25, -0.5, -0.25] * 10
        mulaw = jarvis_phone.float32_16k_to_mulaw_8k(samples)
        self.assertEqual(len(mulaw), len(samples) // 2)
        restored = jarvis_phone.mulaw_8k_to_float32_16k(mulaw)
        self.assertEqual(len(restored), len(samples))
        self.assertTrue(all(-1.0 <= x <= 1.0 for x in restored))

    def test_turn_loop_echo_gate_and_cancellation(self):
        backend = MockBackend()
        session = jarvis_phone.CallSession(call_id='call-test', to_number='+15551234567', backend=backend)

        # Echo gate blocks while speaking and during cooldown
        session.mark_speaking(True)
        self.assertTrue(session.should_ignore_inbound_audio())
        session.mark_speaking(False)
        self.assertTrue(session.should_ignore_inbound_audio())
        time.sleep(0.4)
        self.assertFalse(session.should_ignore_inbound_audio())

        frames = [[0.1, 0.2], None]
        sent = []

        def recv_fn(timeout=0.1):
            if frames:
                return frames.pop(0)
            session.hangup()
            return None

        session.run_turn_loop(
            recv_audio_fn=recv_fn,
            transcribe_fn=lambda f: 'hello jarvis',
            reply_fn=lambda t: 'hi there',
            send_audio_fn=lambda a: sent.append(a),
            tts_fn=lambda r: b'tts-bytes',
        )
        self.assertEqual(sent, [b'tts-bytes'])
        self.assertEqual(session.status, 'ended')

    def test_status_never_exposes_secrets(self):
        with patch.dict(os.environ, {
            'JARVIS_TWILIO_ACCOUNT_SID': 'AC_SECRET_SID',
            'JARVIS_TWILIO_AUTH_TOKEN': 'SECRET_TOKEN_XYZ',
            'JARVIS_TWILIO_FROM_NUMBER': '+15550001111',
            'JARVIS_PHONE_MY_NUMBER': '+15551234567',
        }, clear=False):
            info = json.dumps(jarvis_phone.get_phone_status_info())
            self.assertNotIn('AC_SECRET_SID', info)
            self.assertNotIn('SECRET_TOKEN_XYZ', info)


    def test_media_stream_bridge_roundtrip_and_stop(self):
        import base64
        import json
        import time
        mgr = jarvis_phone.CallManager(backend_factory=MockBackend)
        settings = {'my_number': '+15551234567', 'require_confirmation': True, 'from_number': '+15550001111'}
        started = mgr.start_call('555-123-4567', confirmed=True, settings=settings)
        call_id = started['call_id']

        sent_events = []
        transcribed = []
        mgr.attach_media_stream(
            call_id,
            send_event_fn=sent_events.append,
            transcribe_fn=lambda samples: transcribed.append(len(samples)) or 'hello jarvis',
            reply_fn=lambda text: f'reply to: {text}',
            tts_fn=lambda reply: [0.1, -0.1, 0.2, -0.2],
        )

        mgr.handle_media_stream_message(call_id, json.dumps({'event': 'start', 'start': {'streamSid': 'MZ123'}}))
        inbound_mulaw = jarvis_phone.float32_16k_to_mulaw_8k([0.25, -0.25, 0.5, -0.5])
        mgr.handle_media_stream_message(
            call_id,
            json.dumps({'event': 'media', 'media': {'payload': base64.b64encode(inbound_mulaw).decode('ascii')}}),
        )

        deadline = time.monotonic() + 2.0
        while not sent_events and time.monotonic() < deadline:
            time.sleep(0.02)

        self.assertTrue(transcribed)
        self.assertEqual(len(sent_events), 1)
        out_msg = json.loads(sent_events[0])
        self.assertEqual(out_msg['event'], 'media')
        self.assertEqual(out_msg['streamSid'], 'MZ123')
        self.assertTrue(out_msg['media']['payload'])

        mgr.handle_media_stream_message(call_id, json.dumps({'event': 'stop'}))
        time.sleep(0.05)
        self.assertEqual(mgr.get_status(call_id)['status'], 'ended')

    def test_webhook_twiml_and_websocket_media_stream_roundtrip(self):
        import base64
        import json
        import os
        import socket
        import struct
        import time
        import urllib.parse
        import urllib.request
        import xml.etree.ElementTree as ET

        transcribed = []
        replied = []
        mgr = jarvis_phone.CallManager(
            backend_factory=lambda: MockBackend(),
            transcribe_fn=lambda samples: transcribed.append(len(samples)) or 'ping jarvis',
            reply_fn=lambda text: replied.append(text) or f'pong: {text}',
            tts_fn=lambda reply: [0.1, -0.1, 0.2, -0.2],
        )
        srv = mgr.start_webhook_server(host='127.0.0.1', port=0)
        try:
            settings = {'my_number': '+15551234567', 'require_confirmation': True, 'from_number': '+15550001111'}
            started = mgr.start_call('555-123-4567', confirmed=True, settings=settings)
            call_id = started['call_id']

            req = urllib.request.Request(srv.twiml_url + '?call_id=' + call_id, data=b'CallSid=CA123', method='POST')
            with urllib.request.urlopen(req, timeout=3) as resp:
                self.assertEqual(resp.status, 200)
                self.assertIn('application/xml', resp.headers.get('Content-Type', ''))
                twiml_xml = resp.read().decode('utf8')

            root = ET.fromstring(twiml_xml)
            stream_el = root.find('.//Stream')
            self.assertIsNotNone(stream_el)
            ws_url = stream_el.attrib['url']
            parsed_ws = urllib.parse.urlparse(ws_url)
            self.assertEqual(parsed_ws.scheme, 'ws')
            self.assertEqual(parsed_ws.query, '')
            parameter = stream_el.find('Parameter')
            self.assertEqual(parameter.attrib, {'name':'call_id', 'value':call_id})

            def _send_masked_text(sock, text):
                data = text.encode('utf8')
                mask = os.urandom(4)
                header = bytearray([0x81])
                if len(data) < 126:
                    header.append(0x80 | len(data))
                else:
                    header.append(0x80 | 126)
                    header.extend(struct.pack('!H', len(data)))
                header.extend(mask)
                masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
                sock.sendall(bytes(header) + masked)

            with socket.create_connection((parsed_ws.hostname, parsed_ws.port), timeout=3) as sock:
                ws_key = base64.b64encode(os.urandom(16)).decode('ascii')
                path = parsed_ws.path + (f'?{parsed_ws.query}' if parsed_ws.query else '')
                handshake = (
                    f'GET {path} HTTP/1.1\r\n'
                    f'Host: {parsed_ws.netloc}\r\n'
                    'Upgrade: websocket\r\n'
                    'Connection: Upgrade\r\n'
                    f'Sec-WebSocket-Key: {ws_key}\r\n'
                    'Sec-WebSocket-Version: 13\r\n\r\n'
                ).encode('ascii')
                sock.sendall(handshake)
                resp_buf = b''
                while b'\r\n\r\n' not in resp_buf:
                    resp_buf += sock.recv(4096)
                self.assertIn(b'101 Switching Protocols', resp_buf)

                _send_masked_text(sock, json.dumps({'event': 'start', 'start': {'streamSid': 'MZ_LIVE_1'}}))
                inbound_mulaw = jarvis_phone.float32_16k_to_mulaw_8k([0.25, -0.25, 0.5, -0.5])
                _send_masked_text(
                    sock,
                    json.dumps({'event': 'media', 'media': {'payload': base64.b64encode(inbound_mulaw).decode('ascii')}}),
                )

                opcode, payload = jarvis_phone._ws_read_frame(sock)
                self.assertEqual(opcode, 0x1)
                out_msg = json.loads(payload.decode('utf8'))
                self.assertEqual(out_msg['event'], 'media')
                self.assertEqual(out_msg['streamSid'], 'MZ_LIVE_1')
                self.assertTrue(out_msg['media']['payload'])
                self.assertTrue(transcribed)
                self.assertEqual(replied, ['ping jarvis'])

                _send_masked_text(sock, json.dumps({'event': 'stop'}))
                time.sleep(0.05)
                self.assertEqual(mgr.get_status(call_id)['status'], 'ended')
        finally:
            mgr.stop_webhook_server()

    def test_mic_passthrough_forwarding_and_echo_gate(self):
        import base64
        backend = MockBackend()
        mgr = jarvis_phone.CallManager(backend_factory=lambda: backend)
        settings = {'my_number': '+15551234567', 'from_number': '+15550001111', 'require_confirmation': False}
        call = mgr.start_call('+15551234567', confirmed=True, settings=settings)
        call_id = call['call_id']

        sent_events = []
        inbound_frames = []
        transcribed = []

        bridge = mgr.attach_media_stream(
            call_id,
            send_event_fn=sent_events.append,
            transcribe_fn=lambda f: transcribed.append(f) or 'should not run',
            reply_fn=lambda t: 'should not reply',
            on_inbound_audio_fn=inbound_frames.append,
        )
        mgr.handle_media_stream_message(call_id, {'event': 'start', 'start': {'streamSid': 'MZ_MIC_1'}})

        with self.assertRaises(RuntimeError):
            mgr.send_mic_audio([0.1, -0.1, 0.2, -0.2], call_id=call_id)

        state = mgr.set_mic_passthrough(True, call_id=call_id)
        self.assertTrue(state['mic_passthrough'])

        res = mgr.send_mic_audio([0.25, -0.25, 0.5, -0.5], call_id=call_id)
        self.assertEqual(res['status'], 'sent')
        self.assertEqual(len(sent_events), 1)
        self.assertEqual(json.loads(sent_events[0])['streamSid'], 'MZ_MIC_1')

        # Wait past echo cooldown, then send inbound caller audio; it should route to on_inbound_audio_fn, not transcribe_fn
        time.sleep(0.4)
        inbound_mulaw = jarvis_phone.float32_16k_to_mulaw_8k([0.2, -0.2, 0.4, -0.4])
        mgr.handle_media_stream_message(
            call_id,
            {'event': 'media', 'media': {'payload': base64.b64encode(inbound_mulaw).decode('ascii')}},
        )
        time.sleep(0.15)
        self.assertTrue(inbound_frames)
        self.assertEqual(transcribed, [])

        mgr.hangup(call_id)

    def test_tools_expose_phone_controls(self):
        import jarvis_tools
        specs = {t['function']['name'] for t in jarvis_tools.tools_for(None, None)}
        self.assertTrue(
            {'phone_call_status', 'start_phone_call', 'hangup_phone_call', 'phone_mic_passthrough'}.issubset(specs)
        )


if __name__ == '__main__':
    unittest.main()
