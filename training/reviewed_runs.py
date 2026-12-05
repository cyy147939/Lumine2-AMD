"""Train isolated candidates when reviewed before/action/after demonstrations arrive."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import time
import uuid

if __package__:
    from .pixel_identity import checked_pixels
else:
    from pixel_identity import checked_pixels


HERE = Path(__file__).resolve().parent
PREFIX = '<|action_start|>0 0 0<|action_sep|>'
KEYS = {'LB', 'WAIT', 'F', 'W', 'V', 'Space'}


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def store(path, value):
    tmp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def contained(base, name, boundary):
    if not isinstance(name, str) or not name or Path(name).is_absolute() or ':' in name:
        raise ValueError('A local relative file path is required')
    path = (base / name).resolve(strict=True)
    if not path.is_file() or not path.is_relative_to(boundary.resolve()):
        raise ValueError('File is outside the demonstration directory')
    return path


@contextmanager
def gpu_slot(training_root, *, name='gpu.lock'):
    """Cross-process, nonblocking lock. Released by the OS if the owner exits."""
    directory = Path(training_root) / 'continuous'
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / name).open('a+b') as handle:
        if not handle.tell():
            handle.write(b'\0')
            handle.flush()
        handle.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except (PermissionError, BlockingIOError):
            yield False
        else:
            yield True


def file_stamp(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=8)
def published_report(path, stamp):
    return read_json(path)


def baseline_source(root):
    versions = [(int(m[1]), path) for path in root.glob('demonstrations-v*')
                if (m := re.fullmatch(r'demonstrations-v(\d+)', path.name))]
    for version, path in sorted(versions, reverse=True):
        manifest = path / 'manifest.jsonl'
        report_path = root / f'nishuihan-v{version}' / 'report.json'
        try:
            manifest_stamp = file_stamp(manifest)
            report_stamp = file_stamp(report_path)
            report = published_report(report_path, report_stamp)
            if not report.get('metrics', {}).get('test', {}).get('n'):
                continue
            adapter = contained(report_path.parent,report.get('adapter'),report_path.parent)
            adapter_stamp = file_stamp(adapter)
        except (FileNotFoundError, json.JSONDecodeError):
            continue
        stamp = [version, *manifest_stamp, *report_stamp, report['adapter'], *adapter_stamp]
        return manifest, report, adapter, stamp


def latest_baseline(root, source=None):
    source = source or baseline_source(root)
    if source:
        manifest, report, adapter, stamp = source
        version = stamp[0]
        if digest(manifest) != report.get('manifest_sha256'):
            raise ValueError(f'v{version} Baseline manifest checksum mismatch')
        if digest(adapter) != report.get('adapter_sha256'):
            raise ValueError(f'v{version} Baseline candidate weight checksum mismatch')
        return manifest, report
    raise ValueError('No completed baseline with held-out results found')


def lines(path):
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if line.strip():
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError('Demonstration record must be a JSON  object')
            yield row


def collect(root, inbox, baseline=None):
    """Return verified source rows and freeze the train/test assignment for each episode."""
    manifest, report = latest_baseline(root, baseline)
    rows, seen, scenes, partitions = [], {}, {}, {}
    new_fit = 0
    for source in (manifest, inbox):
        extra = source == inbox
        for row in lines(source):
            if row.get('verified') is not True or not str(row.get('verification') or '').strip():
                raise ValueError('Demonstration lacks verified action outcome')
            if row.get('key') not in KEYS or row['key'] in row.get('forbidden', []):
                raise ValueError('Invalid demonstration action')
            scene = row.get('scene')
            if not isinstance(scene, str) or not scene.strip() or not row.get('phase'):
                raise ValueError('Demonstration lacks scene or phase')
            split = row.setdefault('split', 'train')
            if split not in ('train','test') or scenes.setdefault(scene, split) != split:
                raise ValueError('An event cannot appear in both training and held-out splits')
            if row.setdefault('goal', report['goal']) != report['goal'] or row.setdefault('prefix', PREFIX) != PREFIX:
                raise ValueError('Demonstration goal or action prefix differs from baseline')
            row.setdefault('cohort', 'fit' if split == 'train' else 'held_out')
            row.setdefault('forbidden', [])
            if row['cohort'] in ('legacy_regression', 'held_out') and split != 'test':
                raise ValueError('Held-out events cannot enter the training split')
            source_boundary = inbox.parent if extra else root
            image = contained(source.parent, row['image'], source_boundary)
            sha = row['sha256']
            if image.suffix.lower() != '.png' or sha != digest(image):
                raise ValueError('Demonstration input frame failed verification')
            pixels = checked_pixels(image, sha)
            if partitions.setdefault(pixels, split) != split:
                raise ValueError('Duplicate frames across training and held-out splits')
            if extra:
                reviewer = row.get('reviewed_by')
                if reviewer not in ('operator', 'human', 'assistant', 'agent','verified_transition'):
                    raise ValueError('New demonstration lacks a reviewer')
                after = contained(source.parent, row['after'], source_boundary)
                after_sha = row['after_sha256']
                if after.suffix.lower() != '.png' or after_sha != digest(after) or after_sha == sha:
                    raise ValueError('New demonstration lacks a verifiable distinct outcome frame')
                after_pixels = checked_pixels(after, after_sha)
                if after_pixels == pixels:
                    raise ValueError('The outcome frame repeats the source pixels')
                if partitions.setdefault(after_pixels, split) != split:
                    raise ValueError('Outcome frame duplicates another data split')
                evidence = row.get('evidence')
                if not isinstance(evidence, list) or not evidence:
                    raise ValueError('New demonstration lacks a source record')
                for name in evidence:
                    contained(source.parent, name, source_boundary)
                if reviewer == 'verified_transition':
                    if row.get('evidence_type') != 'verified_screen_transition':
                        raise ValueError('Automatic demonstration lacks verifiable live transition evidence')
                    from training.learning_supervisor import validate_transition
                    validate_transition(row, source.parent)
            identity = row['key'], split, scene
            if pixels in seen:
                if seen[pixels] != identity:
                    raise ValueError('A frame has conflicting labels or splits')
                continue
            seen[pixels] = identity
            rows.append((row, image, extra))
            new_fit += int(extra and split == 'train')
    return rows, new_fit


def train_id(rows):
    # Reordering the inbox, changing prose, or adding only holdouts cannot trigger another fit.
    labels = sorted((r['sha256'], r['key'], r['scene'], r['goal'], r['prefix'])
                    for r, _, _ in rows if r['split'] == 'train')
    return hashlib.sha256(json.dumps(labels, ensure_ascii=False).encode()).hexdigest()


def freeze(rows, dataset, intake):
    def copy(source, section, expected=None):
        contents = source.read_bytes()
        sha = hashlib.sha256(contents).hexdigest()
        if expected is not None and sha != expected:
            raise ValueError('Source frame changed while freezing the dataset')
        # Keep derived paths usable in Windows programs that still impose MAX_PATH.
        relative = Path(section) / (sha[:20] + source.suffix.lower())
        target = dataset / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if digest(target) != sha:
                raise ValueError('Snapshot filename conflicts with another sample')
        else:
            target.write_bytes(contents)
        return relative.as_posix()

    records = []
    for row, source, extra in rows:
        frozen = {**row, 'image':copy(source,'frames',row['sha256'])}
        if extra:
            frozen['after'] = copy(contained(intake,row['after'],intake),'outcomes',row['after_sha256'])
            frozen['evidence'] = [copy(contained(intake, name, intake),'evidence') for name in row['evidence']]
        records.append(json.dumps(frozen, ensure_ascii=False))
    manifest = dataset / 'manifest.jsonl'
    manifest.write_text('\n'.join(records)+'\n', encoding='utf-8')
    return manifest


def run_trainer(root, script, args):
    if script not in ('train_residual.py','train_expanded.py'):
        raise ValueError('Unsupported training entry point')
    old_args = sys.argv
    sys.path.insert(0, str(root))
    try:
        sys.argv = [str(root/script), *args]
        runpy.run_path(sys.argv[0], run_name='__main__')
    finally:
        sys.argv = old_args
        sys.path.pop(0)


def verify_result(folder, manifest):
    result = read_json(folder/'report.json')
    adapter = contained(folder, result['adapter'], folder)
    test = result['metrics']['test']
    if (digest(manifest) != result.get('manifest_sha256') or digest(adapter) != result.get('adapter_sha256')
            or test['n'] < 1 or 'v1_greedy_correct' not in test or 'v1_same_goal_greedy_correct' not in test
            or result['deployment_review']['activated'] is not False):
        raise ValueError('Candidate training or held-out evaluation is incomplete')
    return {'heldOut':test['n'], 'correct':test['fit_greedy_correct'],
            'parentCorrect':test['v1_greedy_correct'],
            'sameGoalParentCorrect':test['v1_same_goal_greedy_correct'], 'report':str(folder/'report.json')}


def completed_metrics(run):
    receipt = run/'result.json'
    metrics = read_json(receipt)
    if 'sameGoalParentCorrect' not in metrics:
        # Older receipts reported the comparison prompt in place of the deployed V1 prompt.
        report = Path(metrics['report']).resolve(strict=True)
        attempt = report.parent.parent
        if attempt.parent != run.resolve() or report != attempt/'candidate'/'report.json':
            raise ValueError('Candidate report does not belong to this run')
        metrics = verify_result(report.parent, attempt/'dataset'/'manifest.jsonl')
        store(receipt, metrics)
    return metrics


def source_snapshot(inbox):
    mtime, size = file_stamp(inbox)
    baseline = baseline_source(inbox.parent.parent) if size else None
    return [mtime, size, baseline[3] if baseline else None], baseline


def process(root):
    folder = root/'continuous'
    inbox = folder/'reviewed.jsonl'
    def publish(state, detail, **extra):
        value = {'state':state, 'detail':detail, 'source':source, 'updatedAt':time.time(), **extra}
        store(folder/'candidate-state.json',value)
        return value

    with gpu_slot(root, name='review-worker.lock') as exclusive:
        if not exclusive:
            return
        source, baseline = source_snapshot(inbox)
        try:
            rows, added = collect(root, inbox, baseline)
            if not added:
                return publish('waiting_review','Waiting for new reviewed training samples')
            fingerprint = train_id(rows)
            run = folder/'runs'/fingerprint[:20]
            run.mkdir(parents=True,exist_ok=True)
            identity = run/'fingerprint.json'
            if identity.exists() and read_json(identity) != fingerprint:
                raise ValueError('Dataset fingerprint directory conflicts with another candidate')
            if not identity.exists():
                store(identity,fingerprint)
            receipt = run/'result.json'
            if receipt.is_file():
                return publish('completed','This demonstration batch already has a trained candidate', **completed_metrics(run))
            with gpu_slot(root) as available:
                if not available:
                    return publish('waiting_training','Another training job is running, Candidate queued')
                # At most two attempts for a given immutable set, including a crash mid-fit.
                attempts = sorted(run.glob('attempt-*'))
                for attempt in reversed(attempts):
                    try:
                        metrics = verify_result(attempt/'candidate', attempt/'dataset'/'manifest.jsonl')
                    except (OSError, ValueError, KeyError, TypeError):
                        continue
                    store(receipt, metrics)
                    return publish('completed','Recovered completed candidate evaluation', **metrics)
                if len(attempts) >= 2:
                    return publish('error','This candidate failed to finish in two attempts, See the training log', directory=str(run))
                attempt = run/f'attempt-{len(attempts)+1}'
                attempt.mkdir()
                manifest = freeze(rows, attempt/'dataset',inbox.parent)
                publish('training','Using CPU Train and evaluate an isolated candidate', directory=str(attempt), newSamples=added, device='cpu')
                with (attempt/'trainer.log').open('w',encoding='utf-8', buffering=1) as log, redirect_stdout(log), redirect_stderr(log):
                    previous = os.environ.get('LUMINE_FEATURE_DEVICE')
                    try:
                        # Concurrent Vulkan fits have caused driver resets on the game machine.
                        os.environ['LUMINE_FEATURE_DEVICE'] = 'cpu'
                        run_trainer(root,'train_residual.py',['both','--manifest',str(manifest),'--out',str(attempt/'candidate')])
                    except Exception as exc:
                        log.write(f'\n{type(exc).__name__}: {exc}\n')
                        return publish('retry' if not attempts else 'error', str(exc), directory=str(attempt))
                    finally:
                        if previous is None:
                            os.environ.pop('LUMINE_FEATURE_DEVICE', None)
                        else:
                            os.environ['LUMINE_FEATURE_DEVICE'] = previous
                metrics = verify_result(attempt/'candidate',manifest)
                store(receipt,metrics)
                return publish('completed','Candidate evaluation completed, The deployed policy remains unchanged', **metrics)
        except (OSError, ValueError, TypeError, KeyError, ImportError) as exc:
            return publish('error', f'{type(exc).__name__}: {exc}')


class ReviewedRuns:
    """Nonblocking service-side trigger. The isolated worker survives UI/server restarts."""
    def __init__(self, training_root):
        self.root = Path(training_root).resolve()
        self.folder = self.root/'continuous'
        self.worker = None
        self.last_start = 0.
        self.closed = False

    def snapshot(self):
        try:
            return read_json(self.folder/'candidate-state.json')
        except (OSError,ValueError):
            return {'state':'waiting_review','detail':'Waiting for new reviewed training samples'}

    def tick(self):
        if self.closed or (self.worker is not None and self.worker.poll() is None):
            return
        try:
            version, _ = source_snapshot(self.folder/'reviewed.jsonl')
        except FileNotFoundError:
            return
        if not version[1]:
            return
        status = self.snapshot()
        unchanged = status.get('source') == version
        old_receipt = status['state'] == 'completed' and 'sameGoalParentCorrect' not in status
        if unchanged and not old_receipt and status['state'] not in ('waiting_training','training','retry'):
            return
        delay = 30 if unchanged else 2
        if time.monotonic()-self.last_start < delay:
            return
        self.last_start = time.monotonic()
        if status.get('state') == 'training':
            # A worker from a previous server instance may still own the older baseline.
            with gpu_slot(self.root, name='review-worker.lock') as available:
                if not available:
                    return
        self.worker = subprocess.Popen([sys.executable,'-B',str(Path(__file__).resolve()),'--worker',str(self.root)],
                                       cwd=self.root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                       stderr=subprocess.DEVNULL, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))

    def close(self):
        self.closed = True


if __name__ == '__main__':
    sys.path.insert(0, str(HERE.parent))
    if len(sys.argv)==3 and sys.argv[1]=='--worker':
        process(Path(sys.argv[2]).resolve())
    elif len(sys.argv)>=4 and sys.argv[1]=='--guard':
        with gpu_slot(HERE) as acquired:
            if not acquired:
                raise SystemExit(75)
            os.environ['LUMINE_FEATURE_DEVICE'] = 'cpu'
            run_trainer(HERE,sys.argv[2],sys.argv[3:])
    else:
        raise SystemExit('reviewed_runs.py --guard train_residual.py both [--manifest PATH --out PATH]')
