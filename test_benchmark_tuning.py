import contextlib
import unittest

from jarvis_benchmark import (MAX_CONFIGS, SMOKE_PROMPT, candidates, code_smoke, json_smoke,
                              launch_settings, run_tuning)


CODE='def merge_sorted(left, right):\n    """Merge lists."""\n    return sorted(left + right)\n'


class Clock:
    def __init__(self):self.now=0
    def __call__(self):return self.now
    def advance(self,amount):self.now+=amount


class FakeRuntime:
    def __init__(self,clock):
        self.clock=clock;self.active=0;self.started=[];self.timeouts=[];self.bad_depth=None
        self.failure=None;self.payloads=[]

    @contextlib.contextmanager
    def server(self,root,port,**kwargs):
        self.started.append(kwargs)
        if self.failure:raise RuntimeError(self.failure)
        if self.active:raise AssertionError('parallel server')
        self.active+=1;self.clock.advance(.1)
        runtime=self;depth=kwargs['depth']
        class API:
            def request(self,path,data,timeout):
                runtime.timeouts.append(timeout)
                runtime.payloads.append(data)
                assert path=='/v1/chat/completions'
                prompt=data['messages'][0]['content']
                runtime.clock.advance({0:2,2:1,4:.5,6:.75}[depth])
                text='{"answer":42}' if prompt==SMOKE_PROMPT else CODE
                if depth==runtime.bad_depth:text='invalid'
                return {'choices':[{'message':{'content':text},'finish_reason':'stop'}],
                        'timings':{'predicted_n':20,'predicted_per_second':30,'prompt_per_second':100}}
        try:yield API()
        finally:self.active-=1


class TuningTests(unittest.TestCase):
    def test_single_variable_candidates_and_cap(self):
        configs=candidates(['auto','throughput'],layers=[20,99],threads=[4],batch_threads=[6],
                           batch_sizes=[64,128],checkpoint_steps=[512],kv_types=['f16','q8_0'])
        base=configs[0]
        self.assertEqual([c['depth'] for c in configs[2:5]],[0,4,6])
        for cfg in configs[1:]:
            changed=[k for k in base if k!='name' and cfg[k]!=base[k]]
            self.assertEqual(len(changed),1,cfg)
        self.assertEqual(launch_settings(configs[-1])['--cache-type-v'],'f16')
        with self.assertRaises(ValueError):candidates(['auto'],threads=list(range(1,MAX_CONFIGS+1)),
                                                     layers=list(range(MAX_CONFIGS)))

    def test_smoke_never_executes_generated_code(self):
        self.assertTrue(code_smoke(CODE))
        self.assertTrue(code_smoke('```python\n'+CODE+'```'))
        self.assertFalse(code_smoke('raise RuntimeError("do not run")'))
        self.assertFalse(code_smoke('def merge_sorted(left,right):\n    return []'))
        self.assertTrue(json_smoke('{"answer":42}'))
        self.assertFalse(json_smoke('The answer is 42'))

    def test_merge_behavior_rejects_wrong_and_unsupported_code(self):
        self.assertFalse(code_smoke('def merge_sorted(left,right):\n    """Merge."""\n    return []'))
        self.assertFalse(code_smoke('def merge_sorted(left,right):\n    """Merge."""\n    return left + right'))
        self.assertFalse(code_smoke('def merge_sorted(left,right):\n    """Merge."""\n    while True:\n        pass'))
        self.assertFalse(code_smoke('def merge_sorted(left,right):\n    """Merge."""\n    return __import__("os")'))
        loop='''def merge_sorted(left, right):
    """Merge."""
    result = []
    i = j = 0
    while i < len(left) and j < len(right):
        if left[i] <= right[j]:
            result.append(left[i])
            i += 1
        else:
            result.append(right[j])
            j += 1
    return result + left[i:] + right[j:]
'''
        self.assertTrue(code_smoke(loop))

    def test_sequential_latency_selection_excludes_quality_failures(self):
        clock=Clock();runtime=FakeRuntime(clock);runtime.bad_depth=4
        report=run_tuning('root',8081,candidates(['auto']),runs=3,budget_seconds=100,
                          request_timeout=10,server_factory=runtime.server,clock=clock)
        self.assertEqual(report['winner']['depth'],6)
        self.assertEqual(report['winner_median_seconds'],.75)
        self.assertEqual(len(runtime.started),4)
        self.assertEqual(runtime.active,0)
        self.assertTrue(all(0<t<=10 for t in runtime.timeouts))
        self.assertFalse(next(r for r in report['results'] if r['configuration']['depth']==4)['eligible'])

    def test_budget_stops_before_next_server(self):
        clock=Clock();runtime=FakeRuntime(clock)
        report=run_tuning('root',8081,candidates(['auto']),runs=1,budget_seconds=1,
                          server_factory=runtime.server,clock=clock)
        self.assertEqual(len(runtime.started),1)
        self.assertEqual(report['stop_reason'],'Benchmark time budget reached')
        self.assertIsNone(report['winner'])

    def test_existing_server_guard_stops_sweep(self):
        clock=Clock();runtime=FakeRuntime(clock)
        runtime.failure='GPU memory telemetry missing or other model servers are active'
        report=run_tuning('root',8081,candidates(['auto']),server_factory=runtime.server,clock=clock)
        self.assertEqual(len(runtime.started),1)
        self.assertIn('other model servers',report['stop_reason'])
        self.assertIsNone(report['winner'])

    def test_shared_prefix_requests_and_profile_settings_are_recorded(self):
        clock=Clock();runtime=FakeRuntime(clock)
        configs=candidates(['auto'],depths=[2],cache_reuse=[256])
        self.assertEqual(launch_settings(configs[1])['--cache-reuse'],'256')
        report=run_tuning('root',8081,configs,runs=2,budget_seconds=100,
                          server_factory=runtime.server,clock=clock)
        self.assertIn('auto',report['profile_settings'])
        prompts=[p['messages'][0]['content'] for p in runtime.payloads[:3]]
        self.assertEqual(len(set(prompts)),3)
        self.assertEqual(prompts[0].split('\nRequest 0:')[0],prompts[1].split('\nRequest 1:')[0])
        self.assertTrue(all(p['cache_prompt'] for p in runtime.payloads[:3]))
        self.assertFalse(runtime.payloads[3]['cache_prompt'])


if __name__=='__main__':unittest.main()
