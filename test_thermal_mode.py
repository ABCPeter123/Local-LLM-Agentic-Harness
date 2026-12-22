import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
import engine
import unified_local_ai as u
from orchestrator import CoolingAPI


class Tests(unittest.TestCase):
    def test_explicit_mode(self):
        with patch.dict(os.environ,{},clear=True):
            self.assertEqual(engine.thermal_mode(),'guarded')
        with patch.dict(os.environ,{'LOCALAI_THERMAL_MODE':'manual'}):
            self.assertEqual(engine.thermal_mode(),'manual')
        with patch.dict(os.environ,{'LOCALAI_THERMAL_MODE':'typo'}):
            with self.assertRaises(ValueError):engine.thermal_mode()

    def test_guard_manual_records_temperature_without_application_stop(self):
        proc=Mock();proc.poll.return_value=None
        guard=u.ThermalGuard(proc,None)
        with patch.object(u,'gpu',return_value={'temp':86,'vram_mib':2000}),patch.object(guard.done,'wait',side_effect=lambda _:guard.done.set()):
            guard.loop()
        self.assertEqual(guard.samples[0]['temp'],86);self.assertEqual(guard.reason,'');proc.terminate.assert_not_called()

    def test_guard_default_still_enforces_limit(self):
        proc=Mock();proc.poll.return_value=None
        guard=u.ThermalGuard(proc,85)
        with patch.object(u,'gpu',return_value={'temp':85}):guard.loop()
        self.assertIn('Temperature reached',guard.reason);proc.terminate.assert_called_once()

    def test_manual_telemetry_failure_does_not_stop(self):
        proc=Mock();proc.poll.return_value=None
        guard=u.ThermalGuard(proc,None)
        with patch.object(u,'gpu',side_effect=RuntimeError('unavailable')),patch.object(guard.done,'wait',side_effect=lambda _:guard.done.set()):
            guard.loop()
        self.assertEqual(guard.reason,'');proc.terminate.assert_not_called()

    def test_manual_skips_interturn_cooling_but_preserves_deadline(self):
        api=Mock();api.thermal_guard=None;api.manual_thermal=True;api.request.return_value='ok'
        with patch.object(u,'gpu',return_value={'temp':86}),patch.object(u,'wait_cool') as cool:
            self.assertEqual(CoolingAPI(api,10,clock=lambda:0).request('/v1/chat/completions',{},timeout=50),'ok')
            cool.assert_not_called();api.request.assert_called_once_with('/v1/chat/completions',{},timeout=10)
            with self.assertRaises(TimeoutError):CoolingAPI(api,0,clock=lambda:1).request('/v1/chat/completions',{})
        with patch.object(u,'gpu',side_effect=RuntimeError('unavailable')) as gpu:
            self.assertEqual(CoolingAPI(api,10,clock=lambda:0).request('/v1/chat/completions',{}),'ok')
            gpu.assert_not_called()

    def test_server_manual_startup_and_guard(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);proc=Mock();proc.poll.return_value=None
            guard=Mock();guard.reason='';api=Mock()
            for mode,limit in [('guarded',85),('manual',None)]:
                with patch.dict(os.environ,{'LOCALAI_THERMAL_MODE':mode}),patch.object(engine,'ensure_port'),patch.object(u,'inspect',return_value='--api-key'),patch.object(u,'wait_cool') as cool,patch.object(u,'gpu',return_value={'vram_mib':100}),patch.object(engine,'command',return_value=['fake']),patch.object(engine.subprocess,'Popen',return_value=proc),patch.object(u,'ThermalGuard') as g,patch.object(u,'API',return_value=api):
                    g.return_value.__enter__.return_value=guard
                    with engine.server(root) as ready:
                        self.assertIs(ready.api,api);self.assertEqual(ready.manual_thermal,mode=='manual')
                    g.assert_called_once_with(proc,limit)
                    if mode=='manual':cool.assert_not_called()
                    else:cool.assert_called_once_with(75,300)

if __name__=='__main__':unittest.main()
