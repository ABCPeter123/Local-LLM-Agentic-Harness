import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import jarvis
import engine


class ModelSelectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.workspace = self.root / 'workspace'
        self.workspace.mkdir()
        self.model = self.root / 'alternate.gguf'
        self.model.write_bytes(b'GGUFtest')
        self.args = ['--root', str(self.root), '--workspace', str(self.workspace)]

    def factory_options(self, extra):
        with patch('jarvis_ui.serve', return_value=0) as serve:
            self.assertEqual(jarvis.main(self.args + extra), 0)
        return serve.call_args.args[3].keywords

    def test_standard_model_keeps_existing_defaults(self):
        options = self.factory_options([])
        self.assertTrue(options['prompt_lookup'])
        self.assertNotIn('model', options)
        self.assertNotIn('depth', options)
        self.assertEqual(self.factory_options(['--gpu-layers','5'])['layers'],5)

    def test_alternate_model_disables_speculation_by_default(self):
        options = self.factory_options(['--model', str(self.model), '--gpu-layers', '24',
                                        '--context-size', '4096'])
        self.assertEqual(options['model'], self.model.resolve())
        self.assertEqual(options['depth'], 0)
        self.assertEqual(options['layers'], 24)
        self.assertEqual(options['context_size'], '4096')
        self.assertFalse(options['prompt_lookup'])

    def test_explicit_lookup_and_zero_layers_are_preserved(self):
        options = self.factory_options(['--model', str(self.model), '--gpu-layers', '0',
                                        '--prompt-lookup'])
        self.assertEqual(options['layers'], 0)
        self.assertTrue(options['prompt_lookup'])

    def test_runtime_command_uses_alternate_without_mtp(self):
        executable = self.root / engine.EXE
        executable.parent.mkdir(parents=True)
        executable.touch()
        help_text = ' '.join(engine.BASE) + ' --spec-type draft-mtp ngram-mod'
        with patch('engine.u.device_for', return_value='CUDA0'):
            command = engine.command(self.root, 8081, help_text, depth=0, model=self.model,
                                     layers=16, config={'--ctx-size': '4096'})
        self.assertEqual(command[command.index('-m') + 1], str(self.model.resolve()))
        self.assertEqual(command[command.index('--gpu-layers') + 1], '16')
        self.assertEqual(command[command.index('--spec-type') + 1], 'none')
        self.assertNotIn('draft-mtp', command)

    def test_rejects_invalid_models_and_conflicting_options(self):
        for extra in (['--gpu-layers', '100'], ['--model', str(self.model), '--gpu-layers', '100'],
                      ['--model', str(self.root / 'missing.gguf')],
                      ['--model', str(self.model), '--runtime-profile', 'profile.json']):
            with self.subTest(extra=extra), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as error:
                    jarvis.main(self.args + extra)
                self.assertEqual(error.exception.code, 2)


if __name__ == '__main__':
    unittest.main()
