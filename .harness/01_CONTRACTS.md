# 📜 01_CONTRACTS.md - KHẾ ƯỚC DỮ LIỆU VIDEO FACTORY (SSOT)

> **NGUỒN SỰ THẬT DUY NHẤT CHO PIPELINE S1–S11 & VOICE-FIRST PAPERTRAILS 3D ENGINE.**
> Tuân thủ Hiến pháp R118 (Zero-Mock), R120/R135 (Real Word Timestamps), R128 (Generic Contract), R132 (Decoupled Engine), R136 (Pure Beat Header) và R140 (Kinetic Vitality).

---

## 1. STATE MACHINE PIPELINE CHUẨN (CANONICAL VOICE-FIRST PAPERTRAILS 2.0)

```mermaid
stateDiagram-v2
    [*] --> S01_IDEATION : Google Trends RSS live
    S01_IDEATION --> S02_RESEARCH : Grounding Table & Causal Epochs
    S02_RESEARCH --> S03_SCRIPT : 5-Beat Docudrama Script
    S03_SCRIPT --> S04_CRITIC_SCRIPT : Adversarial Script Critic [HG2 Story Lock]
    S04_CRITIC_SCRIPT --> S09_VOICE_TTS : Edge-TTS WordBoundary + EBU R128 + faster-whisper ASR
    S09_VOICE_TTS --> S05_DIRECTOR_PLAN : LLM Semantic 3D Director -> timeline.json + DIRECTION.md (FT-301)
    S05_DIRECTOR_PLAN --> S08_STILLS_GATE : --stills-only Representative Frames Check [HG3]
    S08_STILLS_GATE --> S08_VIDEO_GEN : Parallel 2-Worker 1080p vox Render (15->30 CFR, jpeg, FT-302)
    S08_VIDEO_GEN --> S10_RENDER : Lossless -c:v copy + Seeded Foley SFX + EBU R128 + chapters.txt (FT-303)
    S10_RENDER --> S11_QC : Full Forensic QC Audit (FT-205)
    S11_QC --> [*]
```

- **Papercut Track (`--preset papercut_stopmotion`, `PAPERCUT_STOPMOTION_STAGES`)**: `S01..S04 -> S09 (ASR) -> S05 (Papercut Beats) -> S07 (Flow Nano Banana 2 16:9 + HG3) -> S08 (Flow I2V) -> S10 (Trim + 2f Blink + 60% Vignette + R128) -> S11_QC`.

---

## 2. PYDANTIC SCHEMAS CHUẨN TẮC

```python
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

# ==============================================================================
# [FT-301] PAPERTRAILS 3D TIMELINE SCHEMA (CANONICAL V1 - 35+1 PROPS - SSOT)
# ==============================================================================
class PapertrailsCaptionWord(BaseModel):
    """Mốc từ vựng đo thực tế từ faster-whisper / WordBoundary (0ms drift)."""
    word: str = Field(..., description="Từ đơn thực tế")
    start: float = Field(..., ge=0.0, description="Thời điểm bắt đầu (giây)")
    end: float = Field(..., ge=0.0, description="Thời điểm kết thúc (giây)")


class PapertrailsCaption(BaseModel):
    """Dải phụ đề giấy rách torn-paper tối đa ~3.5s / <= 8 từ."""
    start: float = Field(..., ge=0.0)
    end: float = Field(..., ge=0.0)
    text: str = Field(...)
    words: Optional[List[PapertrailsCaptionWord]] = Field(default=None)


class PapertrailsSceneCard(BaseModel):
    """Thẻ bằng chứng dán đè trên thế giới 3D (note hoặc photo)."""
    kind: str = Field(..., pattern=r"^(note|photo)$")
    head: Optional[str] = Field(default=None)
    lines: Optional[List[str]] = Field(default=None)
    numbered: Optional[bool] = Field(default=True)
    side: str = Field(default="right", pattern=r"^(left|right|center)$")
    big: Optional[bool] = Field(default=False)
    lineAt: Optional[List[float]] = Field(default=None)
    img: Optional[str] = Field(default=None)
    aspect: Optional[float] = Field(default=0.5625)
    hl: Optional[List[float]] = Field(default=None)
    hlAt: Optional[float] = Field(default=0.9)
    badge: Optional[str] = Field(default=None)
    badgeAt: Optional[float] = Field(default=None)
    caption: Optional[str] = Field(default=None)


class PapertrailsScene(BaseModel):
    """Phân cảnh 3D Pop-Up Book nhịp 2.0s-5.0s neo theo mốc từ thật."""
    id: str = Field(..., pattern=r"^shot-\d{3}$")
    start: float = Field(..., ge=0.0)
    end: float = Field(..., ge=0.0)
    narration: str = Field(...)
    title: str = Field(..., description="Tiêu đề 2-5 từ sạch sẽ (cấm rò mã nội bộ Rule 136)")
    biome: str = Field(..., pattern=r"^(heartland|desert|snow|blossom|pinewood)$")
    night: bool = Field(default=False)
    action: str = Field(default="reveal", pattern=r"^(walk|idle|reveal|celebrate|grow)$")
    prop: str = Field(
        default="ledger",
        pattern=(
            r"^(none|village|forest|bridge|mountain|sun|moon|house|tree|book|coin|chart|"
            r"factory|clock|people|water|globe|voice-note|edit-board|pop-up|film|bubble|mic|"
            r"courthouse|gavel|ledger|container|vault|scale|contract|megaphone|briefcase|shield|"
            r"hanko-stamp|brass-caliper|forensic-loupe)$"
        ),
    )
    camera: str = Field(default="push", pattern=r"^(push|orbit|crane|low|wide|close|top)$")
    color: str = Field(default="#d79a45", pattern=r"^#[0-9a-fA-F]{6}$")
    visual: str = Field(..., description="Ghi chú đạo diễn: subject -> action -> consequence")
    beat: Optional[int] = Field(default=None, ge=1, le=5, description="Nhịp 5-Beat cảm xúc (1..5)")
    connector: Optional[str] = Field(
        default=None,
        pattern=r"^(highlighter_sweep|timeline_rail|money_flow|red_yarn|paper_tear|pullback_mosaic)$",
        description="Kiểu liên kết không gian động giữa các shot theo mạch cảm xúc",
    )
    illustrationKey: Optional[str] = Field(default=None, description="Mã ảnh minh họa Vox Graphic Novel (ill_01..ill_12)")
    timing: Optional[Dict[str, Any]] = Field(default=None, description="Contact-Frame Timing Sheet (±2f)")
    card: Optional[PapertrailsSceneCard] = Field(default=None)


class PapertrailsTimelineSpec(BaseModel):
    """Khế ước Single Source of Truth giữa S05, S08, S10 và S11."""
    version: int = Field(default=1)
    stageMode: str = Field(default="forensic_desk", pattern=r"^(forensic_desk|storybook)$")
    market: Optional[str] = Field(default="EN", pattern=r"^[A-Z]{2}$")
    illustrations: Optional[Dict[str, str]] = Field(default=None, description="Map ill_XX -> data:image/jpeg;base64,...")
    width: int = Field(default=1920)
    height: int = Field(default=1080)
    fps: int = Field(default=30)
    seed: int = Field(default=42)
    duration: float = Field(..., gt=0.0)
    audio: str = Field(...)
    captions: List[PapertrailsCaption] = Field(..., min_length=1)
    scenes: List[PapertrailsScene] = Field(..., min_length=1)
    timing: Dict[str, Any] = Field(default_factory=dict)
    direction: Dict[str, Any] = Field(default_factory=dict)


class HG3VisualThresholdsSchema(BaseModel):
    """Mắt Thần HG3 deterministic pixel luminance, contrast, and edge-detail guardrails."""
    min_width: int = Field(default=1280, ge=320)
    min_height: int = Field(default=720, ge=240)
    min_mean_luma: float = Field(default=78.0, ge=0.0, le=255.0)
    max_mean_luma: float = Field(default=208.0, ge=0.0, le=255.0)
    min_median_luma: float = Field(default=60.0, ge=0.0, le=255.0)
    max_median_luma: float = Field(default=220.0, ge=0.0, le=255.0)
    max_crushed_black_pct: float = Field(default=18.0, ge=0.0, le=100.0)
    max_blown_white_pct: float = Field(default=16.0, ge=0.0, le=100.0)
    min_top30_luma: float = Field(default=45.0, ge=0.0, le=255.0)
    min_center_luma: float = Field(default=75.0, ge=0.0, le=255.0)
    min_dynamic_range: float = Field(default=45.0, ge=0.0, le=255.0)
    min_edge_energy: float = Field(default=4.5, ge=0.0)
    max_failed_frame_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class HG3VisualAuditReport(BaseModel):
    """Khế ước báo cáo `stills/hg3_visual_audit.json` do Mắt Thần HG3 xuất ra."""
    passed: bool
    total_stills: int = Field(..., ge=0)
    passed_stills: int = Field(..., ge=0)
    failed_stills: int = Field(..., ge=0)
    failed_ratio: float = Field(..., ge=0.0, le=1.0)
    summary: Dict[str, Any] = Field(default_factory=dict)
    violations: List[str] = Field(default_factory=list)
    frames: List[Dict[str, Any]] = Field(default_factory=list)
```

---

## 3. QUARANTINED LEGACY SCHEMAS (CHỈ PHỤC VỤ HERMETIC `e2e_min` BACKWARD COMPAT)

- `MasterSheetAssetBundle` (`FT-201`), `OmniTactilePlate` (`FT-203`), `RemotionSceneProp` (`FT-204`), `DynamicMasterArtManifest` (`FT-206`), `ContinuousDeskWorldProps` (`FT-207`) không còn được kích hoạt trong luồng `prod` sau HG2.

---

## 4. CHÍNH SÁCH THỊ TRƯỜNG ON-DEMAND (`VN` MANUAL-ONLY & PREVIEW-ONLY)

- `AUTO_SCHEDULED_MARKETS = ("EN", "KR", "JP")` — lịch tuần tự động giữ nguyên (`T2/T5 → EN`, `T3/T6 → KR`, `T4/T7 → JP`, `CN → Nghỉ`).
- `MANUAL_ONLY_MARKETS = ("VN",)` & `PREVIEW_ONLY_MARKETS = ("VN",)` — tuyệt đối không chạy trong cron hay `--force-all-markets`.
- Trigger thủ công hợp lệ:
  - CLI: `python3 scripts/run_trend_pipeline.py --market VN [--no-produce] [--term "..."]`
  - Web Studio API: `POST /api/studio/scans` & `POST /api/studio/scans/telegram-card`
  - Telegram Bot: lệnh `/scan_vn` (hoặc `/vn`) & callback `scan_vn:discover|produce|list`
- Guard Upload YouTube: `youtube_upload.upload_from_payload()` và `youtube_upload_market_ext.upload_from_payload_market()` trả về `{"upload_blocked": True, "reason": "vn_preview_only_no_auto_upload", "market": "VN"}` trừ khi `VF_ALLOW_VN_YOUTUBE_UPLOAD=1`.
- Agent Evaluation Contract: `GET /api/studio/reviews?market=VN` và `GET /api/studio/episodes/{run_id}/review-bundle` (chỉ đọc artifact thật trên đĩa, zero-mock).
