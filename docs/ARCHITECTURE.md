# Architecture

This describes the supplied source paths, not a live system validated in this review. See `VALIDATION.md` for offline evidence. A Chinese walkthrough is available in [ARCHITECTURE.zh-CN.md](ARCHITECTURE.zh-CN.md).

## Runtime path

```mermaid
flowchart LR
  UI[English local console] --> API[Loopback HTTP API]
  API --> Session[Live session]
  Session --> Capture[Window capture]
  Capture --> Model[Lumine 2 / Vulkan]
  Model --> Proposal[Action proposal]
  Capture --> Rules[Visual quest rules]
  Rules --> Proposal
  Proposal --> Check[Fresh-frame and focus checks]
  Check --> Observe[Observation output]
  Check --> Input[Guarded game input]
  Input --> Capture
```

The generic engine requests six keyboard/mouse slices. The quest policy instead scores the first action token under a fixed prefix. Its live action vocabulary is click (`LB`) or wait (`WAIT`); other model tokens abstain. Independent visual rules locate the gold quest objective and handle a small set of confirmed UI transitions.

The game client's own quest navigation performs much of the movement after a click. This project does not implement a general world-navigation or combat planner.

Before dispatch, the controller checks the target process, window focus, visibility, and relevant scene conditions. F8 and stop requests interrupt the loop. The shared controller mutex prevents simultaneous control sessions from this project family. Observation mode still performs capture and inference but does not dispatch input.

## Learning path

```mermaid
flowchart LR
  Frames[Local frames and action evidence] --> Review[Human or verified-transition review]
  Review --> Split[Event-separated train / test manifest]
  Split --> Features[Frozen multimodal features]
  Features --> Fit[Regularized action-logit fitting]
  Fit --> Candidate[Separate output-head LoRA]
  Candidate --> Replay[Full-vocabulary token replay]
  Replay --> Report[Immutable run report]
  Report --> Decision[Manual deployment decision]
```

The fitting code solves a regularized small linear system over frozen feature vectors. It writes a GGUF adapter for `output.weight`, not a new foundation model. Held-out labels do not participate in the fitted correction. The public trainer requires reviewed rows, matching image checksums, and an event-separated held-out split.

The continuous supervisor stores cases, checks selected before/action/after transitions, and trains isolated candidates in a worker. The default-port console instantiates it automatically. That workflow depends on historical baseline datasets and reports which are not bundled. A completed candidate does not replace the live adapter. Console sessions currently lack a fixed total step/time budget.

## Storage boundaries

Source, neutral UI artwork, documentation, and synthetic tests belong in Git. `models`, `runtime`, `data`, `logs`, private `training` runs, and `local-data` remain local. The release builder rejects private artifacts instead of silently shipping them.

Both the console and inference services bind to loopback. Console requests validate Host and Origin. Generated inference API keys live in process memory. This is a local desktop application, not a multi-user network service.
