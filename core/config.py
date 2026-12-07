#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""core/config.py — Profile Configuration & RunContext Engine (AVF-STAB-001).

Loads YAML profiles (prod.yaml, e2e_min.yaml) into strictly validated Pydantic models.
Eliminates scattered os.getenv calls across stage modules.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, List, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field

from core.paths import RunPaths
from core.run_manifest import RunManifest

# Single Source of Truth for active Google Flow AI Pro fleet (Rule 125)
CANONICAL_FLOW_ACCOUNTS: tuple[str, ...] = (
    "acc_02",
    "acc_04",
    "acc_06",
    "acc_07",
    "acc_08",
)
CANONICAL_FLOW_PRIORITY_ORDER: tuple[str, ...] = (
    "acc_08",
    "acc_04",
    "acc_02",
    "acc_07",
    "acc_06",
)
CANONICAL_DISABLED_FLOW_ACCOUNTS: dict[str, str] = {
    "acc_01": "Hết gói Pro (Free 50 credits/ngày) / Đã tắt khỏi vòng xoay Omni để chống lỗi",
    "acc_03": "Hết gói Pro / Đã tắt khỏi vòng xoay Omni để chống lỗi",
    "acc_05": "Bị rớt gói Pro / Đã tắt khỏi vòng xoay Omni để chống lỗi",
}


class LimitsConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_scenes: int = 0
    max_blocks: int = 0
    critic_max_rounds: int = 2


class VideoGenConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: Literal["omni", "veo"] = "omni"
    aspect: Literal["16:9", "9:16", "1:1"] = "16:9"
    duration_per_clip_sec: float = 10.0
    account_pool: List[str] = Field(default_factory=lambda: list(CANONICAL_FLOW_ACCOUNTS))
    circuit_breaker_threshold: int = 7


class VoiceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tts_engine: str = "edge_tts"
    voice_en: str = "en-US-ChristopherNeural"
    voice_kr: str = "ko-KR-InJoonNeural"
    voice_jp: str = "ja-JP-KeitaNeural"
    voice_vn: str = "vi-VN-NamMinhNeural"


class RenderConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: str = "remotion"
    fps: int = 30
    width: int = 1920
    height: int = 1080
    bgm_volume: float = 0.15


class LLMConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    s03_script_model: str = "claude-opus-5-5"
    s03_strict_no_fallback: bool = True
    s03_timeout_sec: float = 240.0
    s03_max_tokens: int = 24000
    s03_reasoning_effort: Optional[str] = "low"
    s04_critic_model: str = "gpt-6.2-astra"
    s04_critic_fallback: Optional[str] = "gpt-6-astra"
    s04_timeout_sec: float = 180.0
    s04_max_tokens: int = 7500
    s04_reasoning_effort: Optional[str] = "low"
    s05_director_model: str = "claude-opus-5-5"
    s05_director_fallback: Optional[str] = "gpt-6.2-astra"
    s05_timeout_sec: float = 180.0
    s05_max_tokens: int = 16000
    s05_reasoning_effort: Optional[str] = "low"


class PipelineConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    pipeline_version: str = "2.0.0"
    market: Optional[str] = None
    limits: LimitsConfig
    video_generation: VideoGenConfig
    voice: VoiceConfig
    render: RenderConfig
    llm: LLMConfig = Field(default_factory=LLMConfig)


class RunContext(BaseModel):
    """The canonical execution context passed to every Stage's run() method."""
    model_config = ConfigDict(arbitrary_types_allowed=True, extra="forbid")

    run_id: str
    paths: RunPaths
    manifest: RunManifest
    config: PipelineConfig
    force: bool = False
    dry_run: bool = False
    stills_only: bool = False
    preset: Optional[Any] = None
    topic: Optional[str] = None
    max_veo_shots: Optional[int] = None
    max_duration_sec: Optional[float] = None
    burn_subtitles: bool = False


def load_profile(profile_name: str = "prod", repo_root: Optional[Path] = None) -> PipelineConfig:
    """Loads and validates a profile YAML file from config/profiles/."""
    if repo_root is None:
        repo_root = Path(__file__).resolve().parent.parent

    profile_file = repo_root / "config" / "profiles" / f"{profile_name}.yaml"
    if not profile_file.exists():
        raise FileNotFoundError(f"Profile configuration file not found: {profile_file}")

    raw_data = yaml.safe_load(profile_file.read_text(encoding="utf-8"))
    return PipelineConfig.model_validate(raw_data)
