"""Check distributable source for private artifacts and common secret formats."""
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
TEXT = {'.py', '.pyw', '.js', '.html', '.css', '.md', '.json', '.jsonl', '.toml', '.yml', '.txt', '.cmd', '.cpp', '.jinja', '.svg'}
FORBIDDEN_ROOTS = {'models', 'runtime', 'logs', 'data', 'local-data', '.venv', '__pycache__', 'node_modules', 'datasets', 'checkpoints'}
PRIVATE_SUFFIXES = {'.gguf', '.sqlite3', '.sqlite', '.db', '.log', '.exe', '.dll', '.lnk', '.pem', '.key', '.pfx', '.p12', '.pyc', '.zip', '.7z', '.pt', '.pth', '.onnx', '.safetensors'}
SECRET = re.compile(r'(?:sk-[A-Za-z0-9_-]{24,}|gh[pousr]_[A-Za-z0-9]{24,}|github_pat_[A-Za-z0-9_]{24,}|AKIA[0-9A-Z]{16}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----)')
PRIVATE_PATH = re.compile(r'(?i)[a-z]:[\\/]+users[\\/]')
EMAIL = re.compile(r'\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b', re.I)


def audit(root=ROOT):
    findings = []
    count = 0
    for path in sorted(root.rglob('*')):
        rel = path.relative_to(root)
        if '.git' in rel.parts or not path.is_file():
            if '.git' not in rel.parts and path.is_symlink():
                findings.append(f'{rel}: symbolic link requires manual review')
            continue
        count += 1
        if path.is_symlink():
            findings.append(f'{rel}: symbolic link requires manual review')
            continue
        if (rel.parts[0] in FORBIDDEN_ROOTS or '__pycache__' in rel.parts
                or path.name == 'config.local.json' or path.name.startswith('.env')
                or path.suffix.lower() in PRIVATE_SUFFIXES
                or (len(rel.parts) > 1 and rel.parts[0] == 'training' and (
                    rel.parts[1].startswith(('demonstrations', 'nishuihan', '.candidate'))
                    or rel.parts[1] in {'continuous', 'panel-demonstrations', 'action-review', 'deployed-policy.json'}))):
            findings.append(f'{rel}: private or generated artifact')
        if path.suffix.lower() in TEXT or path.name in {'LICENSE', '.gitignore', '.gitattributes'}:
            try:
                text = path.read_text(encoding='utf-8-sig')
            except (UnicodeError, OSError):
                findings.append(f'{rel}: unreadable text file')
                continue
            for number, line in enumerate(text.splitlines(), 1):
                if SECRET.search(line):
                    findings.append(f'{rel}:{number}: potential credential (value not displayed)')
                if PRIVATE_PATH.search(line):
                    findings.append(f'{rel}:{number}: user-specific absolute path')
                if EMAIL.search(line):
                    findings.append(f'{rel}:{number}: email address requires private review')
        elif rel.as_posix() != 'console/assets/dm-sans.woff2':
            findings.append(f'{rel}: unrecognized file type requires manual review')
    return count, findings


if __name__ == '__main__':
    count, findings = audit()
    for finding in findings:
        print(finding)
    print(f'Audited {count} public files; {len(findings)} findings.')
    raise SystemExit(bool(findings))
