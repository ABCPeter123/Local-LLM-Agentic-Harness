import tempfile
import unittest
import socket
import urllib.error
import io
from pathlib import Path
from unittest.mock import patch

import jarvis_remote_alert as alerts


class RemoteAlertTests(unittest.TestCase):
    def test_setup_is_stable_and_invalid_settings_are_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            topic = alerts.setup(tmp)
            self.assertRegex(topic, alerts.TOPIC_RE)
            self.assertEqual(topic, alerts.setup(tmp))
            Path(tmp, 'remote-alert.json').write_text('{}', encoding='utf8')
            with self.assertRaises(ValueError):
                alerts.setup(tmp)

    def test_publish_only_sends_generic_message_and_does_not_claim_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            topic = alerts.setup(tmp)
            with patch('jarvis_remote_alert.urllib.request.urlopen') as send:
                send.return_value.__enter__.return_value.status = 200
                result = alerts.send_notification(tmp)
            request = send.call_args.args[0]
            self.assertEqual(request.full_url, 'https://ntfy.sh/' + topic)
            self.assertEqual(request.data, alerts.MESSAGE)
            # Cached generic messages can be recovered when a phone reconnects.
            self.assertIsNone(request.get_header('Cache'))
            self.assertEqual(result['status'], 'sent_unverified')
            self.assertNotIn(topic, str(result))

    def test_missing_configuration_and_failure_do_not_leak_topic(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(alerts.send_notification(tmp)['status'], 'unavailable')
            topic = alerts.setup(tmp)
            with patch('jarvis_remote_alert.urllib.request.urlopen', side_effect=OSError(topic)):
                result = alerts.send_notification(tmp)
            self.assertEqual(result['status'], 'failed')
            self.assertNotIn(topic, str(result))

    def test_only_direct_immediate_requests_are_recognized(self):
        for text in ('call me', 'Hey Jarvis, can you call my iPhone now?', 'please notify my phone'):
            self.assertTrue(alerts.is_conversation_request(text), text)
        for text in ('do not call me', 'call me tomorrow', 'can you make phone calls?',
                     'call me in 5 minutes', 'call me and send an email'):
            self.assertFalse(alerts.is_conversation_request(text), text)

    def test_connection_errors_are_useful_and_do_not_reveal_topic(self):
        with tempfile.TemporaryDirectory() as tmp:
            topic = alerts.setup(tmp)
            cases = [
                (urllib.error.HTTPError('https://ntfy.sh/' + topic, 429, '', {}, None), 'HTTP 429'),
                (urllib.error.URLError(socket.gaierror('DNS failure')), 'resolve ntfy.sh'),
                (urllib.error.URLError(TimeoutError('timeout')), 'timed out'),
            ]
            for error, expected in cases:
                with patch('jarvis_remote_alert.urllib.request.urlopen', side_effect=error):
                    result = alerts.send_notification(tmp)
                self.assertIn(expected, result['message'])
                self.assertNotIn(topic, str(result))

    def test_diagnose_checks_the_published_message_without_exposing_topic(self):
        with tempfile.TemporaryDirectory() as tmp:
            topic = alerts.setup(tmp)
            with patch('jarvis_remote_alert.send_notification', return_value={
                    'status': 'sent_unverified', 'message_id': 'test-id'}), \
                 patch('jarvis_remote_alert.urllib.request.urlopen') as poll:
                poll.return_value.__enter__.return_value = io.BytesIO(b'{"event":"message","id":"test-id"}\n')
                result = alerts.diagnose(tmp)
            self.assertIn('stored the test message', result)
            self.assertNotIn(topic, result)


if __name__ == '__main__':
    unittest.main()
