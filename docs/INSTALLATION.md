# Installation

## Requirements

- 64-bit Windows, CPython 3.13+, and a browser. This review reran the offline suite with CPython 3.13.3; it did not validate live runtime behavior.
- A Vulkan-capable AMD GPU and a compatible installed driver for the default inference path.
- A compatible Lumine 2 GGUF, its matching vision projector, and a complete Windows Vulkan build of llama.cpp.
- Tcl/Tk for the optional Python desktop dialogs.

No hardware support matrix or GPU benchmark is established by the supplied source package. Vulkan launch parameters are present in code, but model/runtime assets were not supplied for this review.

## External assets

The configured asset directory must have this layout:

```text
assets-root/
  models/
    Lumine2.Q4_K_M.gguf
    Lumine2.mmproj-f16.gguf
  runtime/
    llama-server.exe
    llama.dll
    ggml.dll
    ggml-base.dll
    ggml-vulkan.dll
    ...all other DLLs from the same runtime distribution...
```

Keep all runtime DLLs from one build together; do not assemble a runtime from unrelated releases. The model files were not supplied for this review, so no model hash, size, conversion revision, or runtime build is certified here.

The integration targets [LumineResearch/Lumine2](https://huggingface.co/LumineResearch/Lumine2). Obtain model conversions from a source you can verify against that model and obtain runtime builds from the [llama.cpp project](https://github.com/ggml-org/llama.cpp). No download is performed by this project. A reproducible model-conversion/runtime dependency lock remains to be established.

The integration expects the runtime's `/health`, `/props`, `/completion`, `/tokenize`, `/lora-adapters`, and embedding functionality. The general engine also uses `/v1/chat/completions`. A file passing the prerequisite checker does not prove compatibility with those operations.

Copy `config.example.json` to `config.local.json` and replace `REPLACE_WITH_LOCAL_ASSETS_DIRECTORY` with a private local directory. The following paths are illustrative placeholders, not developer installation paths:

```json
{
  "assets_root": "D:/AI/Lumine2-AMD-assets",
  "port": 18764,
  "game_paths": {
    "nishuihan": "D:/Games/SwordOfJustice/game/nshm.exe"
  }
}
```

Use your actual installed executable. No developer-specific game path is bundled. Leave `game_paths` empty if you launch the game yourself. Exact process matching works on an already-open game; registered Windows App Paths can also be discovered.

`LUMINE_ASSETS_ROOT` and `LUMINE_PORT` override configuration values. `LUMINE_CONFIG` selects a different JSON configuration file. Relative asset paths resolve from the project root.

```powershell
python -B scripts/doctor.py
python -B Lumine-Console.pyw
```

## Quest adapter

The specialized quest controller requires a compatible local adapter. To import your own existing run:

```powershell
python -B scripts/import_adapter.py --source 'D:\PrivateTraining\nishuihan-v1'
```

The importer verifies the weight checksum and installs only the adapter and minimal policy metadata into `training/nishuihan-v1`. It never overwrites an existing destination. Legacy reports without a goal require the sibling `demonstrations/manifest.jsonl` so the original goal can be recovered. Screenshots, logs, paths, and per-sample records are not copied.

Private adapter goals are preserved as model input. The public system prompt is English, so observation and new held-out evaluation are required before relying on an imported adapter's decisions. The importer does not claim to convert or validate the weights.

Alternatively, train a fresh candidate with the public training command and import that run after evaluation. The model policy supplies click/wait decisions; scene rules handle selected interactions. The experiment's `F` labels do not mean that the live model directly dispatches arbitrary `F` actions.

## Running

1. Open the game and sign in using its own launcher.
2. Open `Start-Console.cmd` or run `python -B Lumine-Console.pyw`.
3. Select the game and choose **Observe only**.
4. Inspect proposals before selecting **Control game**.
5. Keep the game visible. The default console pauses on focus loss and resumes after a fresh frame.

Only use an environment that explicitly permits automation. A built-in game profile is not permission to control a commercial client. This review did not start a game, run a model, or dispatch input. The `--play` launcher option requests automatic control. Console sessions have no fixed total step/time budget. The default-port console also starts a continuous supervisor, which can trigger candidate workers if reviewed data and historical baselines exist; it is not an explicit opt-in toggle in this version.

`Start-Observation.cmd` observes an existing Sword of Justice window using the general engine and never sends input. `Start-Training-Step.cmd` opens the single-step demonstration dialog; a demonstration may send the action explicitly selected there.

## Optional native capture

Foreground mode does not need the optional capture DLL. For background capture, use an x64 MSVC build environment with Windows SDK 10.0.19041 or newer:

```powershell
cmake -S native -B build/native -A x64
cmake --build build/native --config Release
cmake --install build/native --config Release --prefix 'D:/AI/Lumine2-AMD-assets'
```

This installs `runtime/lumine-wgc.dll`. Native compilation is not part of the recorded release validation. Background input remains unverified unless the exact local client passes its own checks; the default launcher does not enable it.

## Troubleshooting

| Symptom | Check |
|---|---|
| Missing model or server | Run `scripts/doctor.py`; check `assets_root` |
| Quest adapter unavailable | Import or train a compatible adapter; verify its report checksum |
| Console port occupied | Set another `port`; the console opens that address |
| Unrecognized quest screen | Use observation; collect and review new evidence before adding a rule |
| Black or stale frame | Restore the game, remove covering windows, or use windowed mode |
| Candidate learning has no baseline | Supply the historical baseline bundle or use the standalone public trainer |
| Old replay check cannot find screenshots | Those optional checks require private fixtures; run the synthetic test suite instead |
