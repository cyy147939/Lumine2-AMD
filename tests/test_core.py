"""Offline behavior checks. No game inputs or model processes are started."""
import hashlib
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'training')]
from local_engine import parse_action, START, SEP, END
from activity import ActionTrace, indicator
from train import read_manifest, solve_spd, fit
from settings import assets_root, console_port, game_paths
from pixel_identity import checked_pixels
from scripts.import_adapter import install, prepare


def png(color):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    header = struct.pack('>IIBBBBB', 4, 4, 8, 2, 0, 0, 0)
    pixels = b''.join(b'\0' + bytes(color) * 4 for _ in range(4))
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(pixels)) + chunk(b'IEND', b'')


class ActionProtocol(unittest.TestCase):
    def action(self, keys=None, motion='0 0 0'):
        return START + motion + SEP + SEP.join(keys or [''] * 6) + END

    def test_six_empty_slices_release_all_keys(self):
        self.assertEqual(parse_action(self.action()), (0, 0, 0, ((),) * 6))

    def test_valid_motion_and_simultaneous_keys(self):
        self.assertEqual(parse_action(self.action(['W Shift', 'W', '', '', '', ''], '12 -5 1'))[:3], (12, -5, 1))

    def test_rejects_incomplete_and_ambiguous_protocol(self):
        for value in ('', self.action() + 'extra', self.action() * 2, self.action(['W'] * 5),
                      self.action(['Meta'] * 6), self.action(motion='0.5 0 0'),
                      self.action(motion='10001 0 0'), self.action(motion='0 0 121'),
                      'unclosed reasoning' + self.action()):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_action(value)

    def test_closed_thought_allowed(self):
        self.assertEqual(parse_action('<|thought_start|>Wait<|thought_end|>' + self.action())[0], 0)


class ManifestIntegrity(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.path = self.root / 'manifest.jsonl'
        self.rows = []
        for i, split in enumerate(('train', 'test')):
            content = png((i * 80, 20, 30))
            name = f'{i}.png'
            (self.root / name).write_bytes(content)
            self.rows.append(dict(image=name, sha256=hashlib.sha256(content).hexdigest(),
                                 scene=f'event-{i}', split=split, key='WAIT', goal='Wait.',
                                 verified=True, verification='Synthetic fixture, not game evidence.'))

    def save(self):
        self.path.write_text('\n'.join(json.dumps(r) for r in self.rows), encoding='utf-8')
        return read_manifest(self.path)

    def test_valid_event_split(self):
        self.assertEqual(len(self.save()), 2)

    def test_tampered_image_rejected(self):
        (self.root / '0.png').write_bytes(png((200, 100, 100)))
        with self.assertRaisesRegex(ValueError, 'checksum'):
            self.save()

    def test_event_leakage_rejected(self):
        self.rows[1]['scene'] = self.rows[0]['scene']
        with self.assertRaisesRegex(ValueError, 'both train and test'):
            self.save()

    def test_duplicate_image_rejected(self):
        self.rows[1].update(image=self.rows[0]['image'], sha256=self.rows[0]['sha256'])
        with self.assertRaisesRegex(ValueError, 'Repeated image'):
            self.save()

    def test_unreviewed_rejected(self):
        self.rows[0]['verified'] = False
        with self.assertRaisesRegex(ValueError, 'verified'):
            self.save()

    def test_empty_evidence_rejected(self):
        self.rows[0]['verification'] = ''
        with self.assertRaisesRegex(ValueError, 'verification'):
            self.save()

    def test_forbidden_label_rejected(self):
        self.rows[0]['forbidden'] = ['WAIT']
        with self.assertRaisesRegex(ValueError, 'forbidden'):
            self.save()

    def test_holdout_required(self):
        self.rows[1]['split'] = 'train'
        with self.assertRaisesRegex(ValueError, 'held-out'):
            self.save()

    def test_absolute_image_path_rejected(self):
        self.rows[0]['image'] = str(self.root / '0.png')
        with self.assertRaisesRegex(ValueError, 'relative'):
            self.save()

    def test_pixel_identity_rejects_corrupt_data(self):
        self.assertTrue(checked_pixels(self.root / '0.png', self.rows[0]['sha256']))
        (self.root / '0.png').write_bytes(b'not a PNG')
        with self.assertRaises((ValueError, RuntimeError)):
            checked_pixels(self.root / '0.png', self.rows[0]['sha256'])


class LocalSettings(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = Path(self.temp.name) / 'config.json'
        self.environment = patch.dict(os.environ, {'LUMINE_CONFIG': str(self.config)}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_default_assets_need_no_file(self):
        self.assertEqual(assets_root(), ROOT)
        self.assertFalse(self.config.exists())

    def test_environment_overrides_config(self):
        self.config.write_text('{"assets_root":"ignored","port":18766}', encoding='utf-8')
        with patch.dict(os.environ, {'LUMINE_ASSETS_ROOT': str(self.config.parent), 'LUMINE_PORT': '18767'}):
            # assets_root() resolves the override. On Windows CI the temp directory
            # can be an 8.3 short path (RUNNER~1) that resolve() expands.
            self.assertEqual(assets_root(), self.config.parent.resolve())
            self.assertEqual(console_port(), 18767)

    def test_invalid_port_rejected(self):
        for value in ('0', '65536', 'abc'):
            with patch.dict(os.environ, {'LUMINE_PORT': value}), self.assertRaises(ValueError):
                console_port()

    def test_relative_assets_resolve_from_checkout(self):
        self.config.write_text('{"assets_root":"external-assets"}', encoding='utf-8')
        self.assertEqual(assets_root(), ROOT / 'external-assets')

    def test_invalid_game_path_rejected(self):
        self.config.write_text('{"game_paths":{"example":"relative.exe"}}', encoding='utf-8')
        with self.assertRaises(ValueError):
            game_paths()


class TrainingMath(unittest.TestCase):
    def test_cholesky_solution(self):
        x = solve_spd([[4., 1.], [1., 3.]], [1., 2.])
        self.assertAlmostEqual(x[0], 1 / 11)
        self.assertAlmostEqual(x[1], 7 / 11)

    def test_heldout_label_cannot_change_fitted_weights(self):
        rows = [dict(split='train', key='WAIT'), dict(split='test', key='LB')]
        args = ([[1., 0.], [0., 1.]], [[0., 0.], [0., 0.]], ['WAIT', 'LB'], .12, 6.)
        first = fit(rows, *args)
        rows[1]['key'] = 'WAIT'
        self.assertEqual(first, fit(rows, *args))


class EnglishActivity(unittest.TestCase):
    def test_english_action_and_wait_parser(self):
        trace = ActionTrace()
        trace.record('2026-01-01T00:00:00+00:00', 'Step 1 · 0.90 s · Clicked [12, 20] · Objective')
        self.assertEqual(trace.data['kind'], 'action')
        trace.record('2026-01-01T00:00:01+00:00', 'Step 2 · 0.90 s · Waiting · Model WAIT · Model chose to wait')
        self.assertEqual(trace.data['kind'], 'waiting')
        self.assertFalse(trace.data['blocked'])

    def test_observation_is_not_playing(self):
        trace = ActionTrace()
        trace.record('2026-01-01T00:00:00+00:00', 'Step 1 · 0.90 s · Suggested LB')
        state = indicator('nishuihan', 'observe', 'running', trace=trace.data, now=1767225601)
        self.assertEqual(state['kind'], 'observing')


class AdapterImport(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = Path(self.temp.name) / 'source'
        self.source.mkdir()
        blob = b'GGUF' + b'\0' * 32
        (self.source / 'adapter.gguf').write_bytes(blob)
        self.report = dict(adapter='adapter.gguf', adapter_sha256=hashlib.sha256(blob).hexdigest(),
                           goal='Wait.', private_path='do not copy', samples=[{'private': 'do not copy'}])
        self.save()

    def save(self):
        (self.source / 'report.json').write_text(json.dumps(self.report), encoding='utf-8')

    def test_only_selected_metadata_imported(self):
        target = Path(self.temp.name) / 'installed'
        install(self.source, target)
        data = json.loads((target / 'report.json').read_text())
        self.assertNotIn('private_path', data)
        self.assertNotIn('samples', data)
        with self.assertRaises(FileExistsError):
            install(self.source, target)

    def test_invalid_weight_rejected(self):
        (self.source / 'adapter.gguf').write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError, 'checksum'):
            prepare(self.source)

    def test_path_traversal_rejected(self):
        self.report['adapter'] = '../adapter.gguf'
        self.save()
        with self.assertRaises(ValueError):
            prepare(self.source)


if __name__ == '__main__':
    unittest.main()
