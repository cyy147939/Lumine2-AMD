"""Release boundary regressions; fixtures are synthetic and never real credentials."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.audit_release import audit


class ReleaseAudit(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(tempfile.TemporaryDirectory())
        self.root = Path(self.temp)

    def put(self, name, content='synthetic fixture'):
        file = self.root / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content, encoding='utf-8')

    def test_bilingual_documentation_allowed(self):
        self.put('README.md', '\u4e2d\u6587 documentation')
        self.assertEqual(audit(self.root), (1, []))

    def test_private_training_artifact_rejected(self):
        self.put('training/nishuihan-v1/report.json', '{}')
        self.assertTrue(audit(self.root)[1])

    def test_local_configuration_rejected(self):
        self.put('config.local.json', '{}')
        self.assertTrue(audit(self.root)[1])

    def test_unknown_binary_rejected(self):
        (self.root / 'capture.png').write_bytes(b'synthetic image marker')
        self.assertTrue(audit(self.root)[1])

    def test_secret_diagnostic_does_not_include_value(self):
        fixture = 'gh' + 'p_' + 'x' * 36
        self.put('example.txt', fixture)
        findings = audit(self.root)[1]
        self.assertTrue(findings)
        self.assertNotIn(fixture, '\n'.join(findings))

    def test_contact_information_requires_review(self):
        self.put('example.txt', 'person' + '@' + 'example.invalid')
        self.assertTrue(audit(self.root)[1])

    def test_invalid_utf8_reported(self):
        (self.root / 'example.txt').write_bytes(b'\xff\xfe\x00')
        self.assertTrue(audit(self.root)[1])


if __name__ == '__main__':
    unittest.main()
