"""Opt-in, generic notifications to the owner's iPhone through ntfy.sh."""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import socket
import ssl
import time
import urllib.error
import urllib.request


TOPIC_RE = re.compile(r'jarvis-[A-Za-z0-9_-]{32}\Z')
MESSAGE = b'Jarvis would like to talk. Open your paired Jarvis page.'


def is_conversation_request(text):
    """Recognize only a direct, immediate request to contact the owner."""
    return bool(re.fullmatch(
        r'\s*(?:hey\s+jarvis[, ]+)?(?:please\s+)?'
        r'(?:(?:can|could|would)\s+you\s+)?'
        r'(?:call|ring|notify|alert|phone)\s+(?:me|my\s+(?:iphone|phone))'
        r'(?:\s+(?:now|please))?[.!?\s]*', str(text), re.I))


def conversation_answer(state):
    result = send_notification(state)
    return {'status': 'completed_unverified' if result['status'] == 'sent_unverified' else 'incomplete',
            'answer': result['message']}


def _file(state):
    return Path(state) / 'remote-alert.json'


def _topic(state):
    try:
        data = json.loads(_file(state).read_text(encoding='utf8'))
        topic = data.get('topic', '') if isinstance(data, dict) else ''
        return topic if isinstance(topic, str) and TOPIC_RE.fullmatch(topic) else None
    except (OSError, ValueError):
        return None


def setup(state):
    """Create an unpredictable topic once; never replace an existing subscription."""
    path = _file(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = _topic(state)
    if existing:
        return existing
    topic = 'jarvis-' + secrets.token_urlsafe(24)
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        existing = _topic(state)
        if existing:
            return existing
        raise ValueError('Notification settings exist but are invalid; no changes were made.')
    with os.fdopen(fd, 'w', encoding='utf8') as handle:
        json.dump({'topic': topic}, handle)
    return topic


def configured(state):
    return bool(_topic(state))


def send_notification(state, *, include_id=False):
    """Send a fixed generic message; a successful publish does not prove delivery."""
    topic = _topic(state)
    if not topic:
        return {'status': 'unavailable', 'message': 'iPhone notifications have not been set up.'}
    request = urllib.request.Request('https://ntfy.sh/' + topic, data=MESSAGE, method='POST',
        headers={'Title': 'Jarvis', 'Content-Type': 'text/plain; charset=utf-8'})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            if not 200 <= response.status < 300:
                return {'status': 'failed', 'message': 'The notification service did not accept the request.'}
            message_id = None
            if include_id:
                try:
                    message_id = json.loads(response.read(16384)).get('id')
                except (ValueError, AttributeError, UnicodeError):
                    pass
    except urllib.error.HTTPError as error:
        return {'status': 'failed', 'message': f'ntfy rejected the notification (HTTP {error.code}).'}
    except (OSError, ValueError, urllib.error.URLError) as error:
        reason = getattr(error, 'reason', error)
        if isinstance(reason, ssl.SSLError):
            detail = 'The secure connection to ntfy failed.'
        elif isinstance(reason, (TimeoutError, socket.timeout)):
            detail = 'The connection to ntfy timed out.'
        elif isinstance(reason, socket.gaierror):
            detail = 'The PC could not resolve ntfy.sh. Check DNS and internet access.'
        else:
            detail = 'The PC could not connect to ntfy.sh. Check internet and firewall settings.'
        return {'status': 'failed', 'message': detail}
    result = {'status': 'sent_unverified', 'message': 'Notification sent. Delivery and answer are not yet confirmed.'}
    if include_id:
        result['message_id'] = message_id
    return result


def diagnose(state):
    """Publish once, then check whether ntfy can replay that exact message."""
    result = send_notification(state, include_id=True)
    if result['status'] != 'sent_unverified':
        return result['message']
    message_id = result.get('message_id')
    if not isinstance(message_id, str) or not message_id:
        return 'ntfy accepted the message, but did not return an ID to check it.'
    topic = _topic(state)
    seen = 0
    for attempt in range(3):
        if attempt:
            time.sleep(2)
        try:
            request = urllib.request.Request('https://ntfy.sh/' + topic + '/json?poll=1&since=all',
                headers={'Cache-Control': 'no-cache'})
            with urllib.request.urlopen(request, timeout=8) as response:
                for index, line in enumerate(response):
                    if index >= 256:
                        break
                    if len(line) > 16384:
                        continue
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeError):
                        continue
                    if isinstance(event, dict) and event.get('event') == 'message':
                        seen += 1
                        if event.get('id') == message_id:
                            return 'ntfy stored the test message. Check that your iPhone uses the exact same topic on ntfy.sh.'
        except (OSError, ValueError, urllib.error.URLError):
            return 'ntfy accepted the message, but checking its stored messages failed.'
    return f'ntfy accepted the message, but the test was not found after three checks. Other stored messages seen: {seen}.'


def main():
    parser = argparse.ArgumentParser(description='Set up a private ntfy topic for Jarvis notifications.')
    parser.add_argument('action', choices=('setup', 'status', 'test', 'diagnose'))
    parser.add_argument('--state', type=Path, default=Path(os.environ.get('JARVIS_DATA_DIR') or Path(__file__).resolve().parent / 'jarvis-data') / 'state')
    args = parser.parse_args()
    if args.action == 'setup':
        print('Subscribe to this private topic in the ntfy iPhone app. Do not share it:')
        print(setup(args.state))
    elif args.action == 'status':
        print('iPhone alert configured.' if _topic(args.state) else 'iPhone alert is not configured.')
    elif args.action == 'diagnose':
        print(diagnose(args.state))
    else:
        result = send_notification(args.state)
        print(result['message'])
        return 0 if result['status'] == 'sent_unverified' else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
