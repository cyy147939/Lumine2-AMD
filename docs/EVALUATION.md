# Evaluation scope / 评估范围

## Evidence in this edition

The supplied ZIP contains source and synthetic tests, not weights, adapters, raw frames, manifests, live logs, or original evaluation reports. Earlier documents described historical scores and asset inspections. Their supporting materials were not provided, so those numerical claims and the original-installation preservation audit are not repeated as verified facts.

本次能复核的是源码与离线测试。原文中的历史训练成绩、设备记录、模型大小及原安装校验陈述没有对应材料，因此不列为本版验证成果。这不否定原实验，只限定本次可证明的范围。

## What the code measures

The workflow compares the first action token under a supplied action prefix. It does not measure click coordinates, navigation, combat, quest completion, or unattended reliability. Explicit visual rules and the game's navigation contribute separately.

Use event-separated held-out data, disclose frame correlations, and fix prompt/model revisions. A prompt change prevents directly reusing old accuracy claims. Evaluation does not automatically deploy a candidate.

## Offline validation

See [VALIDATION.md](../VALIDATION.md). Tests use synthetic images, temporary storage, a loopback HTTP server with a fake controller, and mocked input. They verify these boundaries, not live outcomes.

## Future result requirements

Record code revision, model/runtime hashes, prompt checksum, hardware/software versions, authorized data provenance, event counts, split, seeds where relevant, exact commands, failure cases, and original reports. Distinguish simulated replay, model replay, and live gameplay. Publish only redacted summaries and properly licensed fixtures.

No end-to-end gameplay, training improvement, GPU speedup, or adoption figure is established by this package.
