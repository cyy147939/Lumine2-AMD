# Lumine2-AMD

**Local Windows game-agent experiments and supervised action-head learning.**

[中文](README.md) · [Installation](docs/INSTALLATION.md) · [Architecture](docs/ARCHITECTURE.md) · [Validation](VALIDATION.md)

This independent integration connects upstream [Lumine 2](https://github.com/LumineResearch/Lumine2) to Windows capture, action proposals, guarded input, an English local console, and reviewed-data training tools. The external inference path is configured for llama.cpp Vulkan. It is not an original foundation model or an official AMD or game-publisher product.

## Evidence and status

This edition is based on the supplied source archive rather than the earlier documentation-only starter. Source is present for the console, capture, input guards, specialized Sword of Justice quest rules, output-head fitting, frozen evaluation, and continuous review queue.

The current review reran **47 offline tests successfully on Windows / CPython 3.13.3**: 40 supplied tests and seven release-audit regressions. Input is mocked; images and HTTP storage are synthetic or temporary. This does not establish live accuracy, GPU compatibility, training results, or English-client support.

Models, runtime binaries, adapters, private datasets, screenshots, logs, and local configuration are not bundled. Historical scores and machine records in the supplied documents were not accompanied by evidence and are not presented as verified results here. See [validation](VALIDATION.md) and [status](docs/STATUS.md).

## Quick start

Use 64-bit Windows and CPython 3.13+. The Python application uses the standard library; Tcl/Tk supports optional desktop dialogs. Node.js is used for the JavaScript syntax check.

```powershell
python -B -m unittest discover -s tests -v
node --check console/app.js
python -B scripts/audit_release.py
Copy-Item config.example.json config.local.json
```

Replace the asset-directory placeholder locally using the [installation guide](docs/INSTALLATION.md), then run:

```powershell
python -B scripts/doctor.py
python -B Lumine-Console.pyw
```

The console uses `http://127.0.0.1:18764/` by default. Missing external assets are expected in a fresh checkout. Start with **Observe only**. **Control game** sends input; F8 or **Stop session** requests a stop. The `--play` option requests automatic control and is not an observation shortcut.

## Training and operating limits

The standalone workflow fits a small `output.weight` adapter from frozen multimodal features and reviewed actions. This is supervised logit correction, not full-model training or reinforcement learning. Evaluation measures the first action token, not coordinates, navigation, or quest completion. Visual rules and the game's navigation contribute separately.

See [training](docs/TRAINING.md) and [evaluation](docs/EVALUATION.md). The continuous supervisor is instantiated on the default console port and may start candidate workers when reviewed inputs and historical baselines exist. Those baselines are excluded. Candidates do not automatically replace the live adapter. Console sessions currently have no fixed total step/time budget.

## Collaboration

- [Overview](docs/PROJECT_OVERVIEW.md), [architecture](docs/ARCHITECTURE.md), [roadmap](docs/ROADMAP.md)
- [Contributing](CONTRIBUTING.md), [security](SECURITY.md), [publishing](docs/PUBLIC_RELEASE.md)
- [Bilingual application copy](docs/APPLICATION.md), [third-party notices](THIRD_PARTY_NOTICES.md)

Use only self-built, offline, or explicitly authorized environments. Profiles do not grant permission to automate commercial clients. Do not add anti-cheat evasion or unauthorized competitive automation. Original Chinese window identifiers remain matching data; additional games, devices, and language clients have not been validated.

The supplied [MIT License](LICENSE) is retained. The bundled font retains its OFL notice; external models, runtimes, games, and data retain their own terms. No GitHub publication or application submission was performed.
