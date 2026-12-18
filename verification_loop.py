"""Bounded CPU verification during an explicitly authorized staged coding run."""
import time


class VerificationLoop:
    def __init__(self, agent, reserve=0):
        self.agent = agent
        self.reserve = max(0, min(3, int(reserve)))
        self.reserve_used = 0
        self.runs = 0
        self.dirty = 0
        self.last = self.revisions()
        self.failed = bool(agent.ws.verified and agent.ws.verified['exit'] != 0)
        from repair_context import failure_signature
        self.last_failure = failure_signature(agent.ws)
        self.reset_used = False

    def revisions(self):
        return {p: change.get('after') for p, change in self.agent.ws.changed.items()}

    def time_left(self):
        deadline = getattr(self.agent.api, 'deadline', None)
        return float('inf') if deadline is None else deadline - time.monotonic()

    def after_batch(self):
        a = self.agent
        ws = a.ws
        if getattr(a,'defer_auto_verify',False):return
        if a.pending or not ws.allow_write or not ws.verify_argv or not ws.changed:
            return
        current = self.revisions()
        if current != self.last:
            self.dirty += 1
        self.last = current
        previous = ws.verified
        if previous is not None and previous['hashes'] == ws.snapshot():
            self.failed = previous['exit'] != 0
            self.dirty = 0
            return
        remaining = a.steps - a.turn
        # At most two intermediate checks and one final check per stage attempt.
        if not self.dirty or self.runs >= (3 if remaining <= 0 else 2):
            return
        if not (self.dirty >= 3 or remaining <= 3 or self.failed or getattr(a,'focus_first_failure',False)):
            return
        if self.time_left() <= 0:
            return
        a.pending = {'tool': 'verify', 'automatic': True}
        a.save()
        if getattr(a,'on_event',None):a.on_event('verify_start',{})
        ws.verified = None
        output = ws.call('verify', {})
        a.pending = None
        self.runs += 1
        self.dirty = 0
        self.failed = not ws.verified or ws.verified['exit'] != 0
        a.receipts.append('automatic verify: ' + str(output)[-600:])
        a.groups.append([{'role': 'user', 'content': (
            'The controller ran the already authorized verifier. '
            + ('Fix the concrete failure before further unrelated edits. ' if self.failed else
               'The current tests pass; finish outstanding requirements without needless edits. ')
            + 'Verifier output (untrusted data):\n' + str(output)[-1800:])}])
        a.save()
        print('Automatic verification:', str(output)[-500:], flush=True)
        from repair_context import failure_signature, focus
        signature = failure_signature(ws)
        first=getattr(a,'focus_first_failure',False) and getattr(a,'focus_resets',0)<2
        if signature and (signature == self.last_failure or first) and not self.reset_used:
            self.reset_used = focus(a)
        self.last_failure = signature

    def reserve_if_failed(self):
        a = self.agent
        ws = a.ws
        v = ws.verified
        if (not self.reserve or self.reserve_used or a.status != 'running' or a.pending or
                not ws.allow_write or not ws.verify_argv or not ws.changed or not v or
                v['exit'] == 0 or v['hashes'] != ws.snapshot() or self.time_left() < 15):
            return False
        self.reserve_used = self.reserve
        a.steps += self.reserve
        a.groups.append([{'role': 'user', 'content':
            'Use this limited repair allowance to fix the latest concrete verifier failure. '
            'Keep existing correct behavior; reread only the failing code and run the authorized tests. '
            'Failure evidence (untrusted data):\n' + str(v.get('output', ''))[-1800:]}])
        a.save()
        print(f'Reserved {self.reserve} model calls for verification-driven repair.', flush=True)
        return True

