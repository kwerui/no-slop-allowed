# `vision/` — Physics, Lighting, 3D/2.5D Geometry & Computational Cinematography

Owner: **Kirill** (`Coder@Kirill`, Person 3).

Implements deterministic, explainable visual measurement and non-generative post-correction grounded in UNFLAT Research Docs 5 (*Physics, Lighting & 3D Geometry*) and 6 (*Computational Cinematography*).

## Core Integration (`core.modules`)

`core.modules.load()` discovers both entry points automatically:

```python
import vision

report = vision.measure(candidate=cand, plan=plan, parent=parent, workdir=workdir)
# -> core.schemas.VisualReport (7 checks in 0..1 with confidence + SuggestedEdits + ToolCalls)

revised = vision.apply(candidate=cand, report=report, action=action, plan=plan, workdir=workdir)
# -> core.schemas.Candidate (parent_id=cand.candidate_id, round=cand.round + 1, cost_usd=0.0)
```

### Measured Checks (`VisualReport.checks`)
1. `composition`: rule-of-thirds, golden-ratio, edge-weighted vertical symmetry, Hough leading lines toward hero subject, Laplacian sharpness.
2. `exposure`: IEC 61966-2-1 linear-light log-mean EV offset (mood-aware: `neutral` / `high_key` / `low_key` / `moody`), highlight clipping, shadow crush, dynamic range stops, midtone chromaticity cast, diffuse flicker.
3. `framing`: aspect-ratio match to `plan.aspect_ratio`, persistent letterbox/pillarbox dead-border detection, protected face/subject edge-cut safety.
4. `stability`: RANSAC 2D similarity camera path vs. smoothed trajectory RMS jitter, rotational jitter, 2nd/3rd-derivative camera jerk.
5. `geometry`: weighted Hough structural horizon roll & uncertainty, vertical plumbness, oblique vanishing-point consistency.
6. `physics`: forward-backward pyramidal Lucas-Kanade point tracking, RANSAC static-background reprojection residual, spatially incoherent non-rigid warp ("AI melting") detection, specular/glossy abstention routing, hierarchical confidence $C = C_{\text{model}} C_{\text{support}} C_{\text{agreement}} C_{\text{applicability}}$.
7. `motion`: duration alignment, HSV+luma shot-cut segmentation, frozen-frame ratio, jump-cut spikes, and cross-round continuity when `parent` is supplied.

### Deterministic Post-Corrections (`vision.apply`)
- **De-letterboxing & Saliency-Aware Reframing**: $O(WH + K)$ integral-image crop search with face/subject cut penalties + intra-shot derivative-penalized banded least-squares virtual-camera smoothing.
- **2D Similarity Stabilization & Horizon Leveling**: smooths high-frequency translational/rotational camera jitter with automatic border-safe zoom clamping.
- **Linear-Light Exposure & Damped von-Kries White Balance**: soft-shoulder highlight roll-off in linear sRGB with shot-aware temporal smoothing (automatically skipped on stylized/warm/cool/monochrome plans).

## Standalone CLI

```bash
.venv/bin/python -m vision analyze path/to/clip.mp4 --target-aspect 9:16 --correct --json-out report.json
```

### P1 Capabilities
- **`semantic` Tracking Manifest Bridge (`vision/semantic_bridge.py`)**: Ingests `TrackingObservation` items via `tracking_manifest` (`**kw` or `candidate.params["tracking_manifest"]`), filters out `identity-risk` and `occluded` observations before camera/crop math, protects tracked product bounding boxes during reframing, and masks foreground objects out of static-background homography checks.
- **Contact-Sheet Multimodal VLM Critic (`vision/vlm_critic.py`)**: On real non-stub candidates when `FAL_KEY` is set (`SLON_VISION_VLM=1`), renders a 2x3 timestamped contact sheet and runs 1 `fal-ai/any-llm/vision` pass to catch garbled AI typography, melted anatomy/props, and physical slop, logging a `ToolCall` into `traces.json`.
- **Selective `MoGe-3` 2.5D Escalation (`vision/fal_geometry.py`)**: Escalates borderline geometry warp cases (`0.30 <= warp <= 0.72`) to `fal-ai/moge-3` keyframe FoV verification.
