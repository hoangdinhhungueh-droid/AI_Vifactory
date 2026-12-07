# AI Video Factory Studio — Product Specification

## 1. Purpose & Target Operator
AI Video Factory Studio is the canonical operator workbench for turning a single **Keyword / Topic** into an audit-verified, long-form **8–9 minute 2.5D Papercut Stop-Motion Documentary** (`S01` -> `S11`) across markets (`KR`, `EN`, `JA`, `VN`) with full Human-in-the-Loop (`HG1`, `HG2`, `HG3`) transparency.

## 2. Core User Workflows
1. **Keyword-to-Video Launch (`S01 -> S11`)**:
   - Enter a topic/keyword, pick target market (`KR`, `EN`, `JA`, `VN`) and preset (`papercut_stopmotion` 8–9m with `{\kf}` Subkara burn-in + Stereo audio, or `story_forensic`), toggle auto/human-gate mode, and launch `orchestrator.run_pipeline` directly from the web UI with live SSE terminal logs.
2. **Pipeline Milestone Stepper & Human Gates (`HG1` / `HG2` / `HG3`)**:
   - Inspect real status of all 11 canonical stages (`s01_ideation` through `s11_qc`) from `run_manifest.json`.
   - Approve or reject Human Gates (`HG1` Candidate Selection, `HG2` Audited Story Script, `HG3` Visual Seed Audit) and trigger the next execution window cleanly.
3. **Per-Scene Storyboard & Prompt Inspector**:
   - Browse every directed scene (`papercut_plan.json` / `director_plan.json`) with its exact timestamps, spoken narration, choreography mode, `composite_scene_XX.png` seed frame, inline `clip_scene_XX.mp4` preview, and expandable Image/Video prompts.
4. **Word-Level Subkara & Audio Sync Room**:
   - Play `audio/voice_narration.mp3` synchronized live with parsed `audio/subtitles.ass` (`{\kf}` word sweep indicator, clickable cue seek, CJK/Latin font verification).
5. **Master Render, YouTube Chapters & QC Telemetry**:
   - Stream `10_render/final.mp4`, jump by ground-truth `10_render/chapters.txt` timestamps, and audit real `s11_qc` metrics (`mean_motion`, `max_freeze`, `duration_sec`, loudness).
6. **Google Flow Omni `x1` Fleet Monitor**:
   - Inspect live active/disabled Google Flow AI Pro accounts (`acc_08`, `acc_04`, `acc_02`, `acc_07`, `acc_06` at `x1` single-output quota) and local profile readiness.

## 3. Hard Non-Negotiable Constraints
- **Zero Mock Data (Rule 118)**: Missing artifacts or telemetry must render as `Chưa có` / `N/A` — never fabricated numbers.
- **Single Canonical App (Rule 125)**: Mounted directly on FastAPI `app/main.py` (`/studio` + `/api/studio/*`), backed by `episodes/` and `orchestrator.run_pipeline`.
- **Fail-Closed Remote Auth**: Remote/Cloudflare Tunnel access requires `VF_API_TOKEN`.
