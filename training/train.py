"""Fit a reversible, image-conditioned action-token LoRA to reviewed demonstrations."""
import argparse
import hashlib
import json
import math
import statistics
from collections import Counter
from pathlib import Path

from time_stats import ActivityTimer
from features import KEY_PREFIX, MODEL, RUNTIME, greedy, hidden, service, token_id
from gguf_head import load_rows, write_adapter


def read_manifest(path):
    path = Path(path).resolve()
    raw = path.read_text(encoding="utf-8-sig").strip()
    items = json.loads(raw) if raw.startswith("[") else [json.loads(line) for line in raw.splitlines() if line.strip()]
    rows, splits, hashes = [], {}, {}
    for i, item in enumerate(items, 1):
        if item.get("verified") is not True:
            raise ValueError(f"Row {i} has no verified demonstration")
        filename = item.get("image")
        if not isinstance(filename, str) or not filename or Path(filename).is_absolute():
            raise ValueError(f"Row {i} needs a relative image path")
        image = (path.parent / filename).resolve()
        group, split, key, goal = (item[x] for x in ("scene", "split", "key", "goal"))
        if not all(isinstance(x, str) and x.strip() for x in (group, key, goal)) or split not in {"train", "test"}:
            raise ValueError(f"Invalid goal, key, scene or split at row {i}")
        if any(x in key for x in " <>|") or len(key) > 16:
            raise ValueError(f"Invalid action label at row {i}")
        if group in splits and splits[group] != split:
            raise ValueError(f"Scene {group!r} appears in both train and test")
        splits[group] = split
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        if item.get("sha256") != digest:
            raise ValueError(f"Image checksum mismatch at row {i}")
        if not isinstance(item.get("verification"), str) or not item["verification"].strip():
            raise ValueError(f"Row {i} lacks an observable verification note")
        if key in item.get('forbidden', []):
            raise ValueError(f"Row {i} labels a forbidden action as correct")
        if digest in hashes:
            raise ValueError(f"Repeated image in rows {hashes[digest]} and {i}")
        hashes[digest] = i
        prefix = item.get("prefix", KEY_PREFIX)
        if not isinstance(prefix, str) or not prefix.startswith("<|action_start|>") or not prefix.endswith("<|action_sep|>"):
            raise ValueError("prefix must end immediately before the demonstrated key slice")
        rows.append(dict(path=image, goal=goal, key=key, split=split, scene=group, prefix=prefix, sha256=digest))
    if not any(row["split"] == "train" for row in rows):
        raise ValueError("No training rows in manifest")
    if not any(row["split"] == "test" for row in rows):
        raise ValueError("No held-out rows in manifest")
    return rows


def solve_spd(mat, target):
    # Cholesky is well-conditioned here because the Gram matrix has ridge regularization.
    n = len(target)
    lower = [[0.] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            v = mat[i][j] - math.sumprod(lower[i][:j], lower[j][:j])
            lower[i][j] = math.sqrt(v) if i == j else v / lower[j][j]
    y = []
    for i in range(n):
        y.append((target[i] - math.sumprod(lower[i][:i], y)) / lower[i][i])
    x = [0.] * n
    for i in range(n - 1, -1, -1):
        x[i] = (y[i] - sum(lower[j][i] * x[j] for j in range(i + 1, n))) / lower[i][i]
    return x


def fit(rows, vectors, base_rows, keys, ridge, margin):
    train = [i for i, row in enumerate(rows) if row["split"] == "train"]
    x = [vectors[i] for i in train]
    scale2 = statistics.median(math.sumprod(vec, vec) for vec in x)
    gram = [[math.sumprod(a, b) / scale2 + (ridge if i == j else 0.) for j, b in enumerate(x)]
            for i, a in enumerate(x)]
    scores = [[math.sumprod(vec, weight) for weight in base_rows] for vec in vectors]
    columns = [key for key in keys if any(rows[i]["key"] == key for i in train)]
    basis = []
    for key in columns:
        c = keys.index(key)
        target = []
        for i in train:
            competing = max(z for j, z in enumerate(scores[i]) if j != c)
            target.append(max(0., competing + margin - scores[i][c]) if rows[i]["key"] == key else 0.)
        alpha = solve_spd(gram, target)
        basis.append([math.sumprod(alpha, component) / scale2 for component in zip(*x)])
    coefficients = [[float(key == label) for label in columns] for key in keys]
    return basis, coefficients, scores


def summarize(records):
    metrics = {}
    for split in ("train", "test"):
        members = [x for x in records if x["split"] == split]
        group = {"n": len(members), "scene_count": len({x["scene"] for x in members}),
                 "labels": dict(Counter(x["key"] for x in members)),
                 "scene_frames": dict(Counter(x["scene"] for x in members)), "per_key": {}}
        for variant in ("base_shortlist", "fit_shortlist", "base_greedy", "fit_greedy"):
            if members and variant in members[0]:
                group[variant + "_correct"] = sum(x[variant] == x["key"] for x in members)
        for key in group["labels"]:
            subset = [item for item in members if item["key"] == key]
            group["per_key"][key] = {"n": len(subset)}
            for variant in ("base_greedy", "fit_greedy"):
                if variant in subset[0]:
                    group["per_key"][key][variant + "_correct"] = sum(x[variant] == key for x in subset)
        metrics[split] = group
    return metrics


def train(manifest, dest, ridge, margin, no_replay):
    rows = read_manifest(manifest)
    if ridge <= 0 or margin <= 0:
        raise ValueError('Ridge and margin must be positive')
    if len({r['goal'] for r in rows}) != 1:
        raise ValueError('Use one fixed goal per quest policy')
    # Never replace an existing candidate, including an interrupted run.
    dest.mkdir(parents=True, exist_ok=False)
    path = dest / "nishuihan-actions.gguf"
    keys = sorted({row["key"] for row in rows} | {"WAIT", "F", "V", "Space", "W", "LB"})
    with ActivityTimer('supervised', 'nishuihan'):
        with service(dest / "extract.log") as (call, marker):
            ids = [token_id(call, key) for key in keys]
            if len(set(ids)) != len(ids):
                raise ValueError("Two distinct action names mapped to the same token")
            vectors = []
            for i, row in enumerate(rows, 1):
                vectors.append(hidden(call, marker, row))
                print(f"Extracted {i}/{len(rows)} · {row['scene']} · {row['split']}", flush=True)
        arch, vocab, output_rows = load_rows(MODEL, RUNTIME, ids)
        basis, coefficients, baseline = fit(rows, vectors, output_rows, keys, ridge, margin)
        write_adapter(path, arch, vocab, ids, basis, coefficients)
    records = []
    for row, vec, logits in zip(rows, vectors, baseline, strict=True):
        coordinates = [math.sumprod(vec, weight) for weight in basis]
        fitted = [z + math.sumprod(b, coordinates) for z, b in zip(logits, coefficients, strict=True)]
        c = keys.index(row["key"])
        item = {k: row[k] for k in ("scene", "split", "key", "sha256")}
        for name, score in [("base", logits), ("fit", fitted)]:
            item[name + "_shortlist"] = keys[max(range(len(keys)), key=score.__getitem__)]
            item[name + "_shortlist_margin"] = round(score[c] - max(z for j, z in enumerate(score) if j != c), 4)
        records.append(item)
    if not no_replay:
        with service(dest / "generation.log", path) as (call, marker):
            for name, scale in [("base", 0.), ("fit", 1.)]:
                call("/lora-adapters", [{"id": 0, "scale": scale}])
                for i, row in enumerate(rows):
                    tid = greedy(call, marker, row)
                    action = keys[ids.index(tid)] if tid in ids else f"other-token-{tid}"
                    records[i][name + "_greedy"] = action
                    print(f"Full-vocabulary {name} {i+1}/{len(rows)}: {action}", flush=True)
    metrics = summarize(records)
    report = {"model": MODEL.name, "adapter": path.name, "target": "output.weight",
              "goal": rows[0]['goal'], "prefix": rows[0]['prefix'],
              "manifest_sha256": hashlib.sha256(manifest.read_bytes()).hexdigest(),
              "system_prompt_sha256": hashlib.sha256((Path(__file__).resolve().parents[1] / 'game-prompt.txt').read_bytes()).hexdigest(),
              "rank": len(basis), "method": "kernel ridge regression of supervised action-logit corrections",
              "ridge": ridge, "target_margin": margin, "token_ids": dict(zip(keys, ids)),
              "adapter_sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "metrics": metrics,
              "test_scope": "Next-token key prediction after a teacher-forced action prefix. This does not measure quest completion.",
              "samples": records}
    (dest / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--ridge", type=float, default=.12)
    parser.add_argument("--margin", type=float, default=6.)
    parser.add_argument("--no-generation-check", action="store_true",
                        help="Only compare the fixed action shortlist, without full-vocabulary generation.")
    args = parser.parse_args()
    if args.ridge <= 0 or args.margin <= 0:
        parser.error("ridge and margin must each be positive")
    train(args.manifest.resolve(), args.out.resolve(), args.ridge, args.margin, args.no_generation_check)
