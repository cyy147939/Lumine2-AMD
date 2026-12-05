"""Check local prerequisites without launching a model or sending game input."""
import argparse
import json
import platform
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from settings import assets_root, console_port


def checks(root=None):
    root = Path(root).resolve() if root else assets_root()
    result = [
        {'name': 'Windows', 'ok': sys.platform == 'win32', 'detail': platform.system()},
        {'name': 'Python 3.13+', 'ok': sys.version_info >= (3, 13), 'detail': platform.python_version()},
        {'name': '64-bit Python', 'ok': sys.maxsize > 2**32, 'detail': platform.architecture()[0]},
    ]
    for name in ('models/Lumine2.Q4_K_M.gguf', 'models/Lumine2.mmproj-f16.gguf',
                 'runtime/llama-server.exe', 'runtime/llama.dll', 'runtime/ggml.dll',
                 'runtime/ggml-base.dll', 'runtime/ggml-vulkan.dll'):
        path = root / name
        ok = path.is_file() and path.stat().st_size > 0
        if ok and path.suffix == '.gguf':
            with path.open('rb') as stream:
                ok = stream.read(4) == b'GGUF'
        result.append({'name': name, 'ok': ok, 'detail': 'present' if ok else 'missing or invalid'})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--assets-root', type=Path)
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    result = checks(args.assets_root)
    if args.json:
        print(json.dumps({'checks': result, 'port': console_port(),
                          'scope': 'File/header checks only; no model or GPU execution.'}, indent=2))
    else:
        for item in result:
            print(f"{'OK' if item['ok'] else 'MISSING'}  {item['name']}: {item['detail']}")
        print(f'Console: http://127.0.0.1:{console_port()}/')
        print('Quest adapters and the optional native capture DLL are installed separately.')
    return 0 if all(item['ok'] for item in result) else 1


if __name__ == '__main__':
    raise SystemExit(main())
