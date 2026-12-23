"""Live speed estimates for providers that stream text without token counts."""


class StreamSpeed:
    def __init__(self):
        self.first = self.last_report = None
        self.chunks = 0

    def chunk(self, now, request_start):
        if self.first is None:
            self.first = self.last_report = now
        self.chunks += 1
        elapsed = now - self.first
        if self.chunks < 2 or elapsed < .25 or now - self.last_report < .35:
            return None
        self.last_report = now
        return {'tokens':self.chunks, 'predicted_n':self.chunks,
                'predicted_ms':elapsed*1000, 'decode_tps':(self.chunks-1)/elapsed,
                'decode_estimated':True, 'seconds':max(0,now-request_start)}

    def finish(self, timing):
        if timing.first_token_at is None or timing.done_at is None:
            return None
        elapsed = timing.done_at - timing.first_token_at
        count = timing.output_tokens or self.chunks
        if count < 2 or elapsed <= 0:
            return None
        return {'tokens':count, 'predicted_n':count, 'predicted_ms':elapsed*1000,
                'decode_tps':(count-1)/elapsed, 'decode_estimated':True,
                'seconds':timing.done_at-timing.request_start, 'prompt_n':timing.input_tokens,
                'final':True}
