# Jewelry reconstruction pipeline

Implemented flow: capture/upload → preserved color photos → prompted SAM 2.1 mask → per-photo human approval → RealityKit custom masked samples → textured OBJ → validated GLB → user review.

## Engine setup

Install root requirements, then on the Mac engine only:

```sh
SAM2_BUILD_CUDA=0 .venv/bin/python -m pip install -r engines/model_3d/requirements.txt
```

Download the official SAM 2.1 small checkpoint from:
https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_small.pt

The default checkpoint location is `.models/sam2.1_hiera_small.pt` under the project root (ignored by Git). To override it, set engine environment:

```text
SAM2_CHECKPOINT=/absolute/path/to/sam2.1_hiera_small.pt
SAM2_CONFIG=configs/sam2.1/sam2.1_hiera_s.yaml
SAM2_DEVICE=cpu
REALITYKIT_DETAIL=full
```

CPU is the conservative initial setting. Benchmark `mps` on the Mac before enabling it. The model loads lazily and predictor access is serialized. No checkpoint downloads happen in an HTTP request. The gateway must not install SAM or PyTorch.

Deploy gateway, Mac engine and frontend together. Gateway startup adds nullable mask keys and approval flags to existing photos. Existing photos need masks before rebuilding; existing models are not deleted. Back up the database before deployment as usual. Production still requires MAC_ENGINE_URL.

## Using the flow

1. Keep jewelry stationary on a matte support under diffuse light. Keep fingers clear. Photograph overlapping viewpoints; use 12–80 photos (40–80 is a starting capture budget, not an accuracy guarantee).
2. On each photo, open **Review jewelry mask**. Add keep points on jewelry and exclude points on hands/background. Generate, inspect the white/black mask, and approve it. If a finger hides a surface, retake the view.
3. Build the model after all masks are approved. Masks are immutable files; approval checks the exact revision being reviewed.
4. Inspect the result against photographs. Thin chains, transparent stones, specular metal, and hidden surfaces remain difficult. True physical scale is not calibrated.

## Accuracy decisions

- New uploads are normalized for EXIF orientation and stored as lossless PNG. This preserves decoded pixels, not the original camera file/metadata. Previously stored JPEGs cannot recover discarded detail.
- Original pixels and masks remain separate. No skin-color deletion, painted backgrounds, cropping, generative repair, hole filling, or unmasked retries.
- SAM post-processing that fills holes or deletes small regions is disabled. Approval is required because generic segmentation can miss thin parts.
- Exact decoded-image duplicates, corrupt/small images, missing/empty/full/misaligned masks are rejected. Low-detail and bright-region measurements are warnings, not proof of sharpness or reflectivity.
- RealityKit receives explicit same-size objectMask pixel buffers, not undocumented filename sidecars. Masking stays enabled and requested reconstruction detail is preserved.
- CLI recompiles when Swift source changes. Builds are serialized and the gateway timeout exceeds the reconstruction timeout.
- GLB export checks mesh presence, finite vertices and UV/material presence. This is structural validation, not a product-fidelity certificate.
- Capture no longer invents camera azimuth from photo count or treats device orientation as camera position. AI guidance is advisory and cannot auto-complete a scan.

## Current limits

This first implementation uses deliberate per-photo mask review, not automatic mask propagation or a live geometric coverage map. SAM inference and RealityKit output must be validated on representative real jewelry before deployment. The automated suite uses synthetic images and mocked transport; it does not establish reconstruction accuracy. A single gateway process is still required by the existing job dispatcher.

Checks:

```sh
.venv/bin/python -m unittest discover -s tests -v
npm run build --prefix web
swiftc -parse-as-library -typecheck engines/model_3d/realitykit_cli.swift
```

## Local validation record

The engine-only dependencies and official small checkpoint were installed locally. A real CPU SAM inference on the existing synthetic bottle image produced a same-size foreground mask. This checks model loading/inference and mask output only; it is not a jewelry accuracy test. PyTorch 2.7.1 and torchvision 0.22.1 are pinned because the latest PyTorch tested removed `torch.jit.script`, which this SAM revision requires.

24 automated tests passed, the frontend production build passed, and the Swift CLI compiled and launched. A complete real-jewelry reconstruction and live gateway/database/browser workflow have not been validated. No live deployment or database migration was performed during this change.
