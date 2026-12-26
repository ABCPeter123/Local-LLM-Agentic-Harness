"""Unit tests for hands-free multi-agent delegation tool (agent_delegate.py)."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agent_delegate as ad


class TestAgentDelegate(unittest.TestCase):
    def test_normalize_agent_aliases(self) -> None:
        self.assertEqual(ad.normalize_agent("qwen"), "qwen")
        self.assertEqual(ad.normalize_agent("qwen-code"), "qwen")
        self.assertEqual(ad.normalize_agent("codex"), "codex")
        self.assertEqual(ad.normalize_agent("gemini"), "gemini")
        self.assertEqual(ad.normalize_agent("antigravity"), "gemini")
        self.assertEqual(ad.normalize_agent("agy"), "gemini")
        with self.assertRaises(ValueError):
            ad.normalize_agent("unknown-agent")

    def test_cost_policy_blocks_high_effort_for_paid_agents(self) -> None:
        ad.validate_cost_policy("codex", "low", allow_high_cost=False)
        ad.validate_cost_policy("gemini", "low", allow_high_cost=False)
        with self.assertRaises(ValueError):
            ad.validate_cost_policy("codex", "high", allow_high_cost=False)
        with self.assertRaises(ValueError):
            ad.validate_cost_policy("gemini", "xhigh", allow_high_cost=False)
        # Explicit opt-in succeeds
        ad.validate_cost_policy("codex", "high", allow_high_cost=True)

    @mock.patch.object(ad, "resolve_executable", return_value=["qwen.cmd"])
    def test_build_qwen_command_read_only(self, _mock_exec: mock.Mock) -> None:
        argv, env, model = ad.build_agent_command(
            agent="qwen",
            prompt="hello",
            cwd=Path(r"E:\workspace\jarvis-freefall"),
            mode="read-only",
            qwen_base_url="http://127.0.0.1:8081/v1",
            qwen_api_key="test-secret-key",
        )
        self.assertEqual(model, "local-agent")
        self.assertIn("--approval-mode", argv)
        self.assertIn("plan", argv)
        self.assertIn("-o", argv)
        self.assertIn("json", argv)
        self.assertEqual(env["OPENAI_API_KEY"], "test-secret-key")

    @mock.patch.object(ad, "resolve_executable", return_value=["agy.exe"])
    def test_build_gemini_command_low_effort(self, _mock_exec: mock.Mock) -> None:
        argv, _env, model = ad.build_agent_command(
            agent="antigravity",
            prompt="review this",
            cwd=Path(r"E:\workspace\jarvis-freefall"),
            mode="read-only",
        )
        self.assertEqual(model, "gemini-4-hydrogen")
        self.assertEqual(argv[-2:], ["--print", "review this"])
        self.assertIn("--effort", argv)
        self.assertIn("low", argv)
        self.assertIn("--mode", argv)
        self.assertIn("plan", argv)

    def test_parse_qwen_event_array_json(self) -> None:
        payload = json.dumps([
            {"type": "system", "subtype": "init"},
            {"type": "assistant", "message": {"content": [{"type": "text", "text": "Voice files: jarvis_live_audio.py"}]}},
            {"type": "result", "subtype": "success", "result": "Voice files: jarvis_live_audio.py"},
        ])
        self.assertEqual(ad.parse_agent_stdout("qwen", payload), "Voice files: jarvis_live_audio.py")

    def test_parse_codex_output_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            out_file = Path(td) / "last.txt"
            out_file.write_text("VERIFIED: paths exist.", encoding="utf-8")
            self.assertEqual(ad.parse_agent_stdout("codex", "noisy stdout", codex_output_file=out_file), "VERIFIED: paths exist.")

    def test_redact_secrets(self) -> None:
        self.assertEqual(
            ad.redact_secrets("key=orca-qwen-sandbox-local-only-20261225 ok", ["orca-qwen-sandbox-local-only-20261225"]),
            "key=[REDACTED] ok",
        )

    @mock.patch.object(ad, "run_delegation")
    def test_chain_passes_worker_output_to_reviewer(self, mock_run: mock.Mock) -> None:
        mock_run.side_effect = [
            {"ok": True, "agent": "qwen", "model": "local-agent", "result": "Found jarvis_live_audio.py"},
            {"ok": True, "agent": "gemini", "model": "gemini-4-hydrogen", "result": "VERIFIED"},
        ]
        res = ad.run_chain(worker_agent="qwen", reviewer_agent="gemini", task="Find voice files")
        self.assertTrue(res["ok"])
        self.assertIsNone(res["stage_failed"])
        self.assertEqual(mock_run.call_count, 2)
        reviewer_call_kwargs = mock_run.call_args_list[1].kwargs
        self.assertEqual(reviewer_call_kwargs["mode"], "read-only")
        self.assertIn("Found jarvis_live_audio.py", reviewer_call_kwargs["task"])


if __name__ == "__main__":
    unittest.main()
