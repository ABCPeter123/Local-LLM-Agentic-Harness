"""Outbound phone calling, audio conversion, and in-call turn loop for JARVIS."""
import base64
from dataclasses import dataclass, field
import hashlib
import http.server
import ipaddress
import json
import math
import os
from pathlib import Path
import queue
import re
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from xml.sax.saxutils import escape as _xml_escape

HOME = Path.home() / '.jarvis-local'
PHONE_CONFIG_FILE = HOME / 'phone.json'
KEYRING_SERVICE = 'jarvis-local-phone'

# G.711 mu-law constants
_MULAW_BIAS = 0x84
_MULAW_CLIP = 32635


def normalize_phone_number(number):
    """Normalize a phone number to a compact E.164-like string, or return '' if invalid."""
    raw = str(number or '').strip()
    if not raw:
        return ''
    has_plus = raw.startswith('+')
    digits = re.sub(r'\D', '', raw)
    if len(digits) < 7 or len(digits) > 15:
        return ''
    if has_plus:
        return '+' + digits
    if len(digits) == 10:
        return '+1' + digits
    if len(digits) == 11 and digits.startswith('1'):
        return '+' + digits
    return '+' + digits


def load_phone_settings():
    """Load phone settings from ~/.jarvis-local/phone.json."""
    try:
        data = json.loads(PHONE_CONFIG_FILE.read_text(encoding='utf8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_phone_settings(data):
    """Save phone settings atomically."""
    HOME.mkdir(parents=True, exist_ok=True)
    from agent import atomic
    atomic(PHONE_CONFIG_FILE, json.dumps(data, indent=2).encode('utf8'))


def _get_secret(env_name, keyring_key):
    val = os.environ.get(env_name, '').strip()
    if val:
        return val
    try:
        import keyring
        saved = keyring.get_password(KEYRING_SERVICE, keyring_key)
        return (saved or '').strip()
    except Exception:
        return ''


def get_allowed_numbers(settings=None):
    """Return the set of normalized allowlisted phone numbers."""
    cfg = settings if settings is not None else load_phone_settings()
    numbers = set()
    env_my = os.environ.get('JARVIS_PHONE_MY_NUMBER', '').strip()
    if env_my:
        norm = normalize_phone_number(env_my)
        if norm:
            numbers.add(norm)
    env_list = os.environ.get('JARVIS_PHONE_ALLOWLIST', '').strip()
    if env_list:
        for item in env_list.split(','):
            norm = normalize_phone_number(item)
            if norm:
                numbers.add(norm)
    cfg_my = cfg.get('my_number', '')
    if cfg_my:
        norm = normalize_phone_number(cfg_my)
        if norm:
            numbers.add(norm)
    for item in cfg.get('allowed_numbers', []) or []:
        norm = normalize_phone_number(item)
        if norm:
            numbers.add(norm)
    return sorted(numbers)


def is_public_https_url(value):
    """Check URL syntax without claiming the endpoint is reachable."""
    try:
        parsed = urllib.parse.urlsplit(str(value or '').strip())
        _ = parsed.port
        host = (parsed.hostname or '').lower().rstrip('.')
        if parsed.scheme.lower() != 'https' or not host or parsed.username or parsed.password:
            return False
        if host == 'localhost' or host.endswith(('.localhost', '.local')):
            return False
        try:
            return ipaddress.ip_address(host).is_global
        except ValueError:
            return '.' in host
    except ValueError:
        return False


def get_phone_status_info():
    """Return non-secret configuration and allowlist status."""
    cfg = load_phone_settings()
    provider = os.environ.get('JARVIS_PHONE_PROVIDER', '').strip() or cfg.get('provider', 'twilio')
    from_number = os.environ.get('JARVIS_TWILIO_FROM_NUMBER', '').strip() or cfg.get('from_number', '')
    allowed = get_allowed_numbers(cfg)
    has_sid = bool(_get_secret('JARVIS_TWILIO_ACCOUNT_SID', 'twilio_account_sid'))
    has_token = bool(_get_secret('JARVIS_TWILIO_AUTH_TOKEN', 'twilio_auth_token'))
    has_endpoint = is_public_https_url(os.environ.get('JARVIS_TWILIO_TWIML_URL', ''))
    configured = bool(provider == 'twilio' and has_sid and has_token and from_number and allowed and has_endpoint)
    return {
        'provider': provider,
        'configured': configured,
        'from_number_set': bool(from_number),
        'credentials_set': bool(has_sid and has_token),
        'endpoint_set': has_endpoint,
        'allowed_numbers': allowed,
        'require_confirmation': cfg.get('require_confirmation', True),
    }


def phone_capability_question(text):
    """Recognize a question about calling ability, not a request to place a call."""
    phrase = re.sub(r'^(?:hey\s+)?jarvis[\s,]+', '', str(text or '').strip(), flags=re.I)
    return bool(re.fullmatch(
        r'(?:can|could|are)\s+you\s+(?:able\s+to\s+)?(?:make|place|do)\s+(?:outbound\s+)?(?:phone\s+|telephone\s+)?calls?(?:\s+(?:now|yet|directly))?[.!?\s]*',
        phrase, re.I))


def phone_capability_answer(state=None):
    """Report observed setup without implying a real call has been verified."""
    if state is not None:
        from jarvis_remote_alert import configured
        if configured(state):
            return {'status': 'completed_unverified', 'answer': 'An iPhone alert is set up to ask you to open the paired Jarvis page. Notification delivery and remote voice still need a real-device test.'}
    info = get_phone_status_info()
    missing = []
    if not info['credentials_set']:
        missing.append('calling provider credentials')
    if not info['from_number_set']:
        missing.append('a provider phone number')
    if not info['allowed_numbers']:
        missing.append('your allowed number')
    if not is_public_https_url(os.environ.get('JARVIS_TWILIO_TWIML_URL', '')):
        missing.append('a publicly reachable calling connection')
    if missing:
        return {'status': 'incomplete', 'answer': 'Phone calling is partly implemented, but it is not ready. Missing: ' + ', '.join(missing) + '. A real call has not been verified.'}
    return {'status': 'completed_unverified', 'answer': 'Some phone calling settings are configured, but the connection and audio have not been verified in a real call.'}


def validate_recipient(to_number, settings=None):
    """Validate and normalize recipient against the explicit allowlist."""
    norm = normalize_phone_number(to_number)
    if not norm:
        raise ValueError('Invalid phone number format.')
    allowed = get_allowed_numbers(settings)
    if not allowed:
        raise PermissionError(
            'No allowed phone numbers configured. Set JARVIS_PHONE_MY_NUMBER or add my_number in ~/.jarvis-local/phone.json.'
        )
    if norm not in allowed:
        raise PermissionError(f'Recipient {norm} is not in the configured phone allowlist.')
    return norm


# --- Audio conversion: 16 kHz float32 mono <-> 8 kHz G.711 mu-law ---

def _linear_to_mulaw_sample(sample):
    """Encode one signed 16-bit PCM integer to 8-bit G.711 mu-law."""
    sign = 0
    if sample < 0:
        sign = 0x80
        sample = -sample
    if sample > _MULAW_CLIP:
        sample = _MULAW_CLIP
    sample += _MULAW_BIAS
    exponent = 7
    exp_mask = 0x4000
    while exponent > 0 and not (sample & exp_mask):
        exponent -= 1
        exp_mask >>= 1
    mantissa = (sample >> (exponent + 3)) & 0x0F
    return (~(sign | (exponent << 4) | mantissa)) & 0xFF


def _mulaw_to_linear_sample(u_val):
    """Decode one 8-bit G.711 mu-law byte to signed 16-bit PCM integer."""
    u_val = (~u_val) & 0xFF
    sign = u_val & 0x80
    exponent = (u_val >> 4) & 0x07
    mantissa = u_val & 0x0F
    sample = ((mantissa << 3) + _MULAW_BIAS) << exponent
    sample -= _MULAW_BIAS
    return -sample if sign else sample


def float32_16k_to_mulaw_8k(samples):
    """Convert 16 kHz mono float32 [-1.0, 1.0] samples to 8 kHz G.711 mu-law bytes."""
    if len(samples) == 0:
        return b''
    # Downsample 16 kHz -> 8 kHz by averaging pairs
    out = bytearray()
    n = len(samples)
    for i in range(0, n - 1, 2):
        avg = 0.5 * (float(samples[i]) + float(samples[i + 1]))
        clamped = max(-1.0, min(1.0, avg))
        pcm16 = int(round(clamped * 32767.0))
        out.append(_linear_to_mulaw_sample(pcm16))
    return bytes(out)


def mulaw_8k_to_float32_16k(payload):
    """Convert 8 kHz G.711 mu-law bytes to 16 kHz mono float32 [-1.0, 1.0] list."""
    if not payload:
        return []
    out = []
    prev = None
    for byte in payload:
        s = _mulaw_to_linear_sample(byte) / 32768.0
        if prev is not None:
            out.append(0.5 * (prev + s))
        out.append(s)
        prev = s
    if prev is not None:
        out.append(prev)
    return out


# --- Telephony Backend Interface ---

class PhoneBackendError(RuntimeError):
    """Raised when the telephony provider fails."""


class PhoneBackend:
    """Abstract telephony backend."""

    def start_call(self, to_number, from_number, media_url=None):
        raise NotImplementedError

    def hangup(self, provider_call_id):
        raise NotImplementedError

    def get_call_status(self, provider_call_id):
        raise NotImplementedError


class TwilioBackend(PhoneBackend):
    """Minimal Twilio REST API backend using stdlib urllib (no extra dependencies)."""

    def __init__(self, account_sid=None, auth_token=None, from_number=None, twiml_url=None):
        self.account_sid = account_sid or _get_secret('JARVIS_TWILIO_ACCOUNT_SID', 'twilio_account_sid')
        self.auth_token = auth_token or _get_secret('JARVIS_TWILIO_AUTH_TOKEN', 'twilio_auth_token')
        self.from_number = from_number or os.environ.get('JARVIS_TWILIO_FROM_NUMBER', '').strip()
        self.twiml_url = twiml_url or os.environ.get('JARVIS_TWILIO_TWIML_URL', '').strip()

    def _request(self, method, path, data=None):
        if not self.account_sid or not self.auth_token:
            raise PhoneBackendError('Twilio credentials are not configured.')
        url = f'https://api.twilio.com/2010-04-01/Accounts/{self.account_sid}/{path}'
        body = urllib.parse.urlencode(data).encode('utf8') if data else None
        req = urllib.request.Request(url, data=body, method=method)
        creds = base64.b64encode(f'{self.account_sid}:{self.auth_token}'.encode('utf8')).decode('ascii')
        req.add_header('Authorization', f'Basic {creds}')
        if body is not None:
            req.add_header('Content-Type', 'application/x-www-form-urlencoded')
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode('utf8'))
        except urllib.error.HTTPError as exc:
            raise PhoneBackendError(f'Twilio API error: HTTP {exc.code}') from None
        except urllib.error.URLError as exc:
            raise PhoneBackendError(f'Twilio network error: {exc.reason}') from None

    def start_call(self, to_number, from_number=None, media_url=None):
        sender = normalize_phone_number(from_number or self.from_number)
        if not sender:
            raise PhoneBackendError('Twilio from_number is not configured.')
        twiml = media_url or self.twiml_url
        if not twiml:
            raise PhoneBackendError('Twilio TwiML/Media Stream URL is not configured (JARVIS_TWILIO_TWIML_URL).')
        if not is_public_https_url(twiml):
            raise PhoneBackendError('Twilio requires a publicly reachable HTTPS TwiML URL.')
        res = self._request('POST', 'Calls.json', {
            'To': to_number,
            'From': sender,
            'Url': twiml,
        })
        return res.get('sid', '')

    def hangup(self, provider_call_id):
        if not provider_call_id:
            return
        self._request('POST', f'Calls/{provider_call_id}.json', {'Status': 'completed'})

    def get_call_status(self, provider_call_id):
        res = self._request('GET', f'Calls/{provider_call_id}.json')
        return res.get('status', 'unknown')


# --- Call Session & In-Call Turn Loop ---

@dataclass
class CallSession:
    """Manages one outbound phone call and its continuous half-duplex turn loop."""
    call_id: str
    to_number: str
    backend: PhoneBackend
    provider_call_id: str = ''
    status: str = 'dialing'
    error: str = ''
    is_speaking: bool = False
    mic_passthrough: bool = False
    last_tts_end: float = 0.0
    echo_cooldown_sec: float = 0.35
    created_at: float = field(default_factory=time.monotonic)
    _stop_event: threading.Event = field(default_factory=threading.Event)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def should_ignore_inbound_audio(self, now=None):
        """Half-duplex echo gate: ignore caller audio while JARVIS is speaking or cooling down."""
        t = time.monotonic() if now is None else now
        with self._lock:
            if self.is_speaking:
                return True
            if self.last_tts_end and (t - self.last_tts_end) < self.echo_cooldown_sec:
                return True
            return False

    def mark_speaking(self, speaking):
        with self._lock:
            self.is_speaking = bool(speaking)
            if not speaking:
                self.last_tts_end = time.monotonic()

    def set_mic_passthrough(self, enabled):
        """Enable or disable live microphone pass-through for this call."""
        with self._lock:
            self.mic_passthrough = bool(enabled)
        return self.mic_passthrough

    def run_turn_loop(self, recv_audio_fn, transcribe_fn, reply_fn, send_audio_fn, tts_fn=None, on_inbound_audio_fn=None):
        """Continuous in-call turn loop until hangup, cancellation, or error."""
        try:
            with self._lock:
                self.status = 'active'
            while not self._stop_event.is_set():
                frame = recv_audio_fn(timeout=0.1)
                if frame is None:
                    continue
                if self.should_ignore_inbound_audio():
                    continue
                with self._lock:
                    passthrough = self.mic_passthrough
                if passthrough:
                    if on_inbound_audio_fn is not None:
                        on_inbound_audio_fn(frame)
                    continue
                text = (transcribe_fn(frame) or '').strip()
                if not text or self._stop_event.is_set():
                    continue
                reply = (reply_fn(text) or '').strip()
                if not reply or self._stop_event.is_set():
                    continue
                self.mark_speaking(True)
                try:
                    if tts_fn is not None:
                        out_audio = tts_fn(reply)
                        if out_audio and not self._stop_event.is_set():
                            send_audio_fn(out_audio)
                    else:
                        send_audio_fn(reply)
                finally:
                    self.mark_speaking(False)
        except Exception as exc:
            with self._lock:
                self.status = 'failed'
                self.error = str(exc)
        finally:
            with self._lock:
                if self.status not in ('failed', 'ended'):
                    self.status = 'ended'

    def hangup(self):
        self._stop_event.set()
        try:
            if self.provider_call_id:
                self.backend.hangup(self.provider_call_id)
        finally:
            with self._lock:
                if self.status != 'failed':
                    self.status = 'ended'

    def summary(self):
        with self._lock:
            return {
                'call_id': self.call_id,
                'to_number': self.to_number,
                'provider_call_id': self.provider_call_id,
                'status': self.status,
                'error': self.error,
                'is_speaking': self.is_speaking,
                'mic_passthrough': self.mic_passthrough,
            }


class TwilioMediaStreamBridge:
    """Bridges Twilio Media Streams JSON events (8 kHz mu-law) to CallSession (16 kHz float32)."""

    def __init__(self, session, send_event_fn, max_queue_size=128):
        self.session = session
        self.send_event_fn = send_event_fn
        self.stream_sid = ''
        self.inbound_queue = queue.Queue(maxsize=max_queue_size)

    def handle_message(self, raw_message):
        """Process one Twilio Media Stream JSON message (str or dict)."""
        msg = json.loads(raw_message) if isinstance(raw_message, str) else dict(raw_message)
        event = msg.get('event', '')
        if event == 'start':
            start_info = msg.get('start') or {}
            self.stream_sid = start_info.get('streamSid') or msg.get('streamSid', '')
        elif event == 'media':
            if self.session.should_ignore_inbound_audio():
                return
            payload_b64 = (msg.get('media') or {}).get('payload', '')
            if not payload_b64:
                return
            mulaw_bytes = base64.b64decode(payload_b64)
            samples = mulaw_8k_to_float32_16k(mulaw_bytes)
            if samples:
                try:
                    self.inbound_queue.put_nowait(samples)
                except queue.Full:
                    pass
        elif event == 'stop':
            self.session._stop_event.set()
            try:
                self.inbound_queue.put_nowait(None)
            except queue.Full:
                pass

    def recv_audio(self, timeout=0.1):
        """Receive next 16 kHz float32 audio frame for CallSession.run_turn_loop."""
        if self.session._stop_event.is_set():
            return None
        try:
            return self.inbound_queue.get(timeout=timeout)
        except queue.Empty:
            return None

    def send_audio(self, audio_data):
        """Send 16 kHz float32 samples or raw 8 kHz mu-law bytes as a Twilio media event."""
        if self.session._stop_event.is_set():
            return
        if isinstance(audio_data, (bytes, bytearray)):
            mulaw_bytes = bytes(audio_data)
        else:
            mulaw_bytes = float32_16k_to_mulaw_8k(audio_data)
        if not mulaw_bytes:
            return
        payload_b64 = base64.b64encode(mulaw_bytes).decode('ascii')
        event = {
            'event': 'media',
            'streamSid': self.stream_sid,
            'media': {'payload': payload_b64},
        }
        self.send_event_fn(json.dumps(event))


class CallManager:
    """Singleton-style manager for active phone call sessions."""

    def __init__(self, backend_factory=None, transcribe_fn=None, reply_fn=None, tts_fn=None):
        self._backend_factory = backend_factory or (lambda: TwilioBackend())
        self._transcribe_fn = transcribe_fn
        self._reply_fn = reply_fn
        self._tts_fn = tts_fn
        self._lock = threading.Lock()
        self._sessions = {}
        self._bridges = {}
        self._threads = {}
        self._active_call_id = None
        self._webhook_server = None

    def configure_callbacks(self, transcribe_fn=None, reply_fn=None, tts_fn=None):
        """Configure default STT, reply, and TTS callbacks for live calls."""
        with self._lock:
            if transcribe_fn is not None:
                self._transcribe_fn = transcribe_fn
            if reply_fn is not None:
                self._reply_fn = reply_fn
            if tts_fn is not None:
                self._tts_fn = tts_fn

    def start_webhook_server(self, host='127.0.0.1', port=0, stream_url=None):
        """Start the local TwiML + Twilio Media Streams WebSocket server."""
        with self._lock:
            if self._webhook_server is not None:
                return self._webhook_server
            srv = PhoneWebhookServer(self, host=host, port=port, stream_url=stream_url)
            srv.start()
            self._webhook_server = srv
            return srv

    def stop_webhook_server(self):
        """Stop the local TwiML + Twilio Media Streams WebSocket server if running."""
        with self._lock:
            srv = self._webhook_server
            self._webhook_server = None
        if srv is not None:
            srv.stop()

    def start_call(self, to_number, confirmed=False, settings=None):
        norm = validate_recipient(to_number, settings=settings)
        cfg = settings if settings is not None else load_phone_settings()
        if cfg.get('require_confirmation', True) and not confirmed:
            return {
                'status': 'confirmation_required',
                'to_number': norm,
                'message': f'Confirmation required before calling {norm}. Re-run with confirmed=true.',
            }
        with self._lock:
            if self._active_call_id and self._active_call_id in self._sessions:
                active = self._sessions[self._active_call_id]
                if active.summary()['status'] in ('dialing', 'active'):
                    raise RuntimeError(f'A call is already active ({self._active_call_id}). Hang up first.')
            backend = self._backend_factory()
            call_id = 'call-' + uuid.uuid4().hex[:8]
            session = CallSession(call_id=call_id, to_number=norm, backend=backend)
            try:
                from_num = os.environ.get('JARVIS_TWILIO_FROM_NUMBER', '').strip() or cfg.get('from_number', '')
                session.provider_call_id = backend.start_call(norm, from_num)
                session.status = 'dialing'
            except Exception as exc:
                session.status = 'failed'
                session.error = str(exc)
                self._sessions[call_id] = session
                raise
            self._sessions[call_id] = session
            self._active_call_id = call_id
            return session.summary()

    def get_status(self, call_id=None):
        with self._lock:
            target_id = call_id or self._active_call_id
            if not target_id or target_id not in self._sessions:
                return {'status': 'idle', 'active_call': None, 'config': get_phone_status_info()}
            return {
                'status': self._sessions[target_id].summary()['status'],
                'active_call': self._sessions[target_id].summary(),
                'config': get_phone_status_info(),
            }

    def attach_media_stream(self, call_id, send_event_fn, transcribe_fn=None, reply_fn=None, tts_fn=None, on_inbound_audio_fn=None):
        """Attach a Twilio Media Stream transport to a session and start its turn loop."""
        with self._lock:
            target_id = call_id or self._active_call_id
            if not target_id or target_id not in self._sessions:
                raise KeyError(f'Unknown call_id: {target_id}')
            session = self._sessions[target_id]
            t_fn = transcribe_fn or self._transcribe_fn
            r_fn = reply_fn or self._reply_fn
            s_fn = tts_fn or self._tts_fn
            if not t_fn or not r_fn:
                raise ValueError('transcribe_fn and reply_fn are required to start the live call turn loop.')
            bridge = TwilioMediaStreamBridge(session, send_event_fn)
            self._bridges[target_id] = bridge
            thread = threading.Thread(
                target=session.run_turn_loop,
                args=(bridge.recv_audio, t_fn, r_fn, bridge.send_audio, s_fn, on_inbound_audio_fn),
                daemon=True,
                name=f'jarvis-phone-{target_id}',
            )
            self._threads[target_id] = thread
            thread.start()
            return bridge

    def set_mic_passthrough(self, enabled, call_id=None):
        """Enable or disable live microphone pass-through for an active call."""
        with self._lock:
            target_id = call_id or self._active_call_id
            if not target_id or target_id not in self._sessions:
                raise KeyError(f'Unknown call_id: {target_id}')
            session = self._sessions[target_id]
        session.set_mic_passthrough(enabled)
        return session.summary()

    def send_mic_audio(self, audio_data, call_id=None):
        """Stream live microphone audio (16 kHz float32 or 8 kHz mu-law) to an active call."""
        with self._lock:
            target_id = call_id or self._active_call_id
            if not target_id or target_id not in self._sessions:
                raise KeyError(f'Unknown call_id: {target_id}')
            session = self._sessions[target_id]
            bridge = self._bridges.get(target_id)
        if bridge is None:
            raise KeyError(f'No media stream attached for call_id: {target_id}')
        if not session.mic_passthrough:
            raise RuntimeError('Microphone pass-through is not enabled for this call.')
        session.mark_speaking(True)
        try:
            bridge.send_audio(audio_data)
        finally:
            session.mark_speaking(False)
        return {'status': 'sent', 'call_id': target_id}

    def handle_media_stream_message(self, call_id, raw_message):
        """Route an incoming Twilio Media Stream message to the attached bridge."""
        with self._lock:
            target_id = call_id or self._active_call_id
            bridge = self._bridges.get(target_id)
        if bridge is None:
            raise KeyError(f'No media stream attached for call_id: {target_id}')
        bridge.handle_message(raw_message)

    def hangup(self, call_id=None):
        with self._lock:
            target_id = call_id or self._active_call_id
            if not target_id or target_id not in self._sessions:
                return {'status': 'idle', 'message': 'No active call to hang up.'}
            session = self._sessions[target_id]
        session.hangup()
        return session.summary()


_WS_GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'


def _ws_encode_frame(payload_bytes, opcode=0x1):
    """Encode a server-to-client (unmasked) RFC 6455 WebSocket frame."""
    header = bytearray([0x80 | (opcode & 0x0F)])
    length = len(payload_bytes)
    if length < 126:
        header.append(length)
    elif length < 65536:
        header.append(126)
        header.extend(struct.pack('!H', length))
    else:
        header.append(127)
        header.extend(struct.pack('!Q', length))
    return bytes(header) + payload_bytes


def _ws_recv_exact(sock, n):
    """Read exactly n bytes from a socket, or return None on EOF."""
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def _ws_read_frame(sock):
    """Read one RFC 6455 WebSocket frame, returning (opcode, payload_bytes) or (None, None) on EOF."""
    head = _ws_recv_exact(sock, 2)
    if head is None:
        return None, None
    b1, b2 = head[0], head[1]
    opcode = b1 & 0x0F
    masked = bool(b2 & 0x80)
    length = b2 & 0x7F
    if length == 126:
        ext = _ws_recv_exact(sock, 2)
        if ext is None:
            return None, None
        length = struct.unpack('!H', ext)[0]
    elif length == 127:
        ext = _ws_recv_exact(sock, 8)
        if ext is None:
            return None, None
        length = struct.unpack('!Q', ext)[0]
    mask_key = _ws_recv_exact(sock, 4) if masked else None
    if masked and mask_key is None:
        return None, None
    payload = _ws_recv_exact(sock, length) if length else b''
    if payload is None:
        return None, None
    if masked:
        payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return opcode, payload


class PhoneWebhookServer:
    """HTTP + WebSocket server for Twilio TwiML and Media Streams."""

    def __init__(self, call_manager, host='127.0.0.1', port=0, stream_url=None):
        self.call_manager = call_manager
        self.host = host
        self.port = port
        self.stream_url = stream_url
        self._httpd = None
        self._thread = None

    @property
    def server_port(self):
        return self._httpd.server_address[1] if self._httpd else self.port

    @property
    def twiml_url(self):
        return f'http://{self.host}:{self.server_port}/twiml'

    @property
    def default_stream_url(self):
        return self.stream_url or f'ws://{self.host}:{self.server_port}/media-stream'

    def start(self):
        manager = self.call_manager
        configured_stream_url = self.stream_url

        class _Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = 'HTTP/1.1'

            def log_message(self, format, *args):
                return

            def _resolve_stream_url(self, query):
                if configured_stream_url:
                    base = configured_stream_url
                else:
                    host_hdr = self.headers.get('Host') or f'{self.server.server_address[0]}:{self.server.server_address[1]}'
                    proto = 'wss' if self.headers.get('X-Forwarded-Proto', '').lower() == 'https' else 'ws'
                    base = f'{proto}://{host_hdr}/media-stream'
                return base

            def _handle_twiml(self):
                parsed = urllib.parse.urlparse(self.path)
                query = urllib.parse.parse_qs(parsed.query)
                if self.command == 'POST':
                    length = int(self.headers.get('Content-Length') or 0)
                    if length > 0:
                        self.rfile.read(length)
                ws_url = self._resolve_stream_url(query)
                if urllib.parse.urlsplit(ws_url).query:
                    self.send_error(400, 'Media Stream URLs cannot include query parameters')
                    return
                call_id = (query.get('call_id') or [''])[0]
                parameter = (f'<Parameter name="call_id" value="{_xml_escape(call_id, {chr(34): "&quot;"})}" />'
                             if call_id else '')
                xml_body = (
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    f'<Response><Connect><Stream url="{_xml_escape(ws_url, {chr(34): "&quot;"})}">{parameter}</Stream></Connect></Response>\n'
                ).encode('utf8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/xml; charset=utf-8')
                self.send_header('Content-Length', str(len(xml_body)))
                self.end_headers()
                self.wfile.write(xml_body)

            def do_POST(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == '/twiml':
                    self._handle_twiml()
                    return
                self.send_error(404)

            def do_GET(self):
                parsed = urllib.parse.urlparse(self.path)
                if parsed.path == '/twiml':
                    self._handle_twiml()
                    return
                if parsed.path == '/media-stream':
                    self._handle_websocket(urllib.parse.parse_qs(parsed.query))
                    return
                self.send_error(404)

            def _handle_websocket(self, query):
                if self.headers.get('Upgrade', '').lower() != 'websocket':
                    self.send_error(400, 'Expected WebSocket upgrade')
                    return
                key = self.headers.get('Sec-WebSocket-Key', '').strip()
                if not key:
                    self.send_error(400, 'Missing Sec-WebSocket-Key')
                    return
                accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode('ascii')).digest()).decode('ascii')
                self.send_response(101, 'Switching Protocols')
                self.send_header('Upgrade', 'websocket')
                self.send_header('Connection', 'Upgrade')
                self.send_header('Sec-WebSocket-Accept', accept)
                self.end_headers()

                call_id = (query.get('call_id') or [''])[0] or None
                send_lock = threading.Lock()
                sock = self.connection

                def send_event_fn(text):
                    frame = _ws_encode_frame(text.encode('utf8'), opcode=0x1)
                    with send_lock:
                        sock.sendall(frame)

                try:
                    manager.attach_media_stream(call_id, send_event_fn=send_event_fn)
                except Exception:
                    return

                try:
                    while True:
                        opcode, payload = _ws_read_frame(sock)
                        if opcode is None or opcode == 0x8:
                            break
                        if opcode == 0x9:  # ping -> pong
                            with send_lock:
                                sock.sendall(_ws_encode_frame(payload, opcode=0xA))
                        elif opcode == 0x1:
                            manager.handle_media_stream_message(call_id, payload.decode('utf8'))
                except OSError:
                    pass

        self._httpd = http.server.ThreadingHTTPServer((self.host, self.port), _Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True, name='jarvis-phone-webhook')
        self._thread.start()
        return self

    def stop(self):
        if self._httpd is not None:
            self._httpd.shutdown()
            self._httpd.server_close()
            self._httpd = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None


_DEFAULT_MANAGER = CallManager()


def default_call_manager():
    return _DEFAULT_MANAGER


# --- Live speech adapters (STT in the isolated voice venv, TTS via NeuralSpeaker) ---

def _resample_linear(samples, src_rate, dst_rate):
    if src_rate == dst_rate or not samples:
        return list(samples)
    n_out = int(len(samples) * dst_rate / src_rate)
    out = []
    ratio = src_rate / dst_rate
    for i in range(n_out):
        pos = i * ratio
        j = int(pos)
        frac = pos - j
        a = samples[j]
        b = samples[j + 1] if j + 1 < len(samples) else a
        out.append(a + (b - a) * frac)
    return out


def wav_bytes_to_mulaw_8k(wav_bytes):
    """Decode a PCM16 WAV (any rate/channels) to 8 kHz G.711 mu-law bytes."""
    import io
    import wave
    with wave.open(io.BytesIO(wav_bytes), 'rb') as w:
        ch, width, rate = w.getnchannels(), w.getsampwidth(), w.getframerate()
        frames = w.readframes(w.getnframes())
    if width != 2:
        raise ValueError('Only 16-bit WAV is supported for phone TTS.')
    count = len(frames) // 2
    pcm = struct.unpack('<%dh' % count, frames[:count * 2])
    if ch > 1:
        pcm = [sum(pcm[i:i + ch]) / ch for i in range(0, len(pcm) - ch + 1, ch)]
    samples = _resample_linear([float(s) / 32768.0 for s in pcm], rate, 8000)
    return bytes(_linear_to_mulaw_sample(int(round(max(-1.0, min(1.0, s)) * 32767.0))) for s in samples)


class PhoneSpeech:
    """Utterance-endpointing STT and mu-law TTS adapters for live phone calls."""

    def __init__(self, assets, stt_python=None, speaker=None, rms_threshold=0.012,
                 end_silence_sec=0.8, min_speech_sec=0.3, max_utt_sec=20.0):
        self.assets = Path(assets)
        self.stt_python = stt_python or str(self.assets / 'venv' / 'Scripts' / 'python.exe')
        self._speaker = speaker
        self.rms_threshold = rms_threshold
        self.end_silence = int(end_silence_sec * 16000)
        self.min_speech = int(min_speech_sec * 16000)
        self.max_utt = int(max_utt_sec * 16000)
        self._buf = []
        self._speech = 0
        self._silence = 0
        self._proc = None
        self._lock = threading.Lock()

    def _worker(self):
        if self._proc is None or self._proc.poll() is not None:
            import subprocess
            script = str(Path(__file__).with_name('jarvis_phone_stt_worker.py').resolve())
            self._proc = subprocess.Popen([self.stt_python, '-u', script, str(self.assets)],
                                          stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                          stderr=subprocess.DEVNULL)
            json.loads(self._proc.stdout.readline() or b'{}')
        return self._proc

    def _run_stt(self, samples):
        with self._lock:
            proc = self._worker()
            data = struct.pack('<%df' % len(samples), *samples)
            proc.stdin.write(struct.pack('<I', len(data)) + data)
            proc.stdin.flush()
            line = proc.stdout.readline()
        return (json.loads(line or b'{}').get('text') or '').strip()

    def transcribe_samples(self, frame):
        """Accumulate 16 kHz float32 frames; return text only when an utterance ends."""
        if not frame:
            return ''
        rms = math.sqrt(sum(s * s for s in frame) / len(frame))
        if rms >= self.rms_threshold:
            self._speech += len(frame)
            self._silence = 0
            self._buf.extend(frame)
        elif self._buf:
            self._silence += len(frame)
            self._buf.extend(frame)
        if not self._buf:
            return ''
        if self._silence >= self.end_silence or len(self._buf) >= self.max_utt:
            samples, speech = self._buf, self._speech
            self._buf, self._speech, self._silence = [], 0, 0
            if speech >= self.min_speech:
                return self._run_stt(samples)
        return ''

    def synthesize_samples(self, text):
        """Return 8 kHz mu-law bytes for the reply text."""
        if self._speaker is None:
            from jarvis_neural_voice import NeuralSpeaker
            self._speaker = NeuralSpeaker(self.assets)
        out = bytearray()
        for chunk in re.split(r'(?<=[.!?])\s+', text.strip()):
            chunk = chunk.strip()[:700]
            if chunk:
                out += wav_bytes_to_mulaw_8k(base64.b64decode(self._speaker.synthesize(chunk)))
        return bytes(out)

    def close(self):
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        if self._speaker is not None and hasattr(self._speaker, 'close'):
            self._speaker.close()


def webhook_settings_from_env(env=None):
    """Return (host, port, stream_url) for the always-on webhook server."""
    env = os.environ if env is None else env
    host = env.get('JARVIS_PHONE_WEBHOOK_HOST', '').strip() or '127.0.0.1'
    port = int(env.get('JARVIS_PHONE_WEBHOOK_PORT', '').strip() or 8765)
    return host, port, env.get('JARVIS_PHONE_STREAM_URL', '').strip() or None


def start_phone_services(manager=None, assets=None, env=None):
    """Wire speech callbacks and start the webhook server when phone calling is configured."""
    mgr = manager or default_call_manager()
    if not get_phone_status_info()['configured']:
        return None
    host, port, stream_url = webhook_settings_from_env(env)
    srv = mgr.start_webhook_server(host=host, port=port, stream_url=stream_url)
    if assets is not None and mgr._transcribe_fn is None:
        speech = PhoneSpeech(assets)
        mgr.configure_callbacks(transcribe_fn=speech.transcribe_samples, tts_fn=speech.synthesize_samples)
        mgr._speech = speech
    return srv
