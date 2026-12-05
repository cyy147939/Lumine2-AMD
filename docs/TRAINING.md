# Training and reproducibility

## Standalone public workflow

The public entry point is `training/train.py`. It can create a new output-head adapter from reviewed screenshots without requiring the original v1-v5 experiment folders. Model assets and the runtime are still required.

Use a separate directory such as `local-data`. Capture your own PNG frames. Record the action outcome before marking a row verified. Keep complete events in one split; do not split consecutive frames from one event across training and test.

Each line of `manifest.jsonl` is an object:

```json
{
  "image": "frames/event-001-before.png",
  "sha256": "REPLACE_WITH_THE_ACTUAL_IMAGE_SHA256",
  "scene": "event-001",
  "phase": "before-quest-click",
  "split": "train",
  "key": "LB",
  "goal": "Click the new main quest objective when stationary; wait during travel or dialogue.",
  "prefix": "<|action_start|>0 0 0<|action_sep|>",
  "verified": true,
  "verification": "The recorded click was followed by visible navigation toward this objective.",
  "forbidden": ["F"]
}
```

This is a schema example, not training evidence. Supply real images and hashes. Use a different `scene` with `split: "test"` for held-out events. Relative paths may refer to sibling frame directories; do not publish private source paths. At least one training row and one held-out row are required, and the quest training entry point requires one fixed goal.

```powershell
Get-FileHash local-data/frames/event-001-before.png -Algorithm SHA256
python -B scripts/validate_manifest.py local-data/manifest.jsonl
$env:LUMINE_FEATURE_DEVICE = 'cpu'
python -B training/train.py --manifest local-data/manifest.jsonl --out local-data/candidate-001
```

CPU mode uses six threads for feature inference. The default service uses Vulkan. A run extracts features, fits an independent correction, writes an adapter, and checks base and fitted predictions over the full vocabulary. Base-model weights remain unchanged. Use a new output directory for every attempt.

The report records the adapter checksum, prompt and manifest checksums, method, rank, regularization, action token IDs, and per-sample predictions. `--no-generation-check` skips full-vocabulary replay; such a report is incomplete for deployment evaluation.

## Frozen evaluation

```powershell
python -B training/evaluate.py --manifest local-data/manifest.jsonl --run local-data/candidate-001 --out local-data/evaluation-001
```

The evaluator checks the adapter hash and compares the unadapted model with the frozen candidate on the same instructions. It writes a new evaluation directory. If the recorded system prompt differs, it refuses by default; `--allow-prompt-change` explicitly creates a comparison labeled as a changed-prompt experiment.

The metric is first action token accuracy. It does not score mouse coordinates, navigation success, key delivery, quest completion, or unattended reliability. Screens from one event are correlated; report event counts and error types alongside frame accuracy.

## Local deployment

After observation and evaluation, use `scripts/import_adapter.py --source local-data/candidate-001` to install a compatible run into the local v1 slot. Existing slots are never overwritten. Public packaging excludes this local slot. Do not translate an imported adapter's goal while claiming its old evaluation still applies.

## Historical experiments and continuous supervision

`train_expanded.py`, `train_residual.py`, and `train_panels.py` preserve the original experiment recipes. They depend on historical manifests, images, baseline weights, or reports; they are not fresh-checkout examples. In particular, residual training expects the original v1 head and v2 metadata.

The continuous queue additionally needs a complete versioned baseline such as `demonstrations-v5/manifest.jsonl` and `nishuihan-v5/report.json`, their matching images/weights, plus the earlier baselines used by residual evaluation. Newly reviewed evidence goes to `training/continuous/reviewed.jsonl`. The collector checks scene splits, pixel identity, reviewer labels, and before/after outcome evidence. It does not auto-promote candidates.

The input documentation described an older episode experiment, but no adapter, report, or data for it was supplied here. No reproduction or accuracy claim is made for it. New experiments should use a complete event-separated manifest and record their own results.
