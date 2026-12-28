#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""app/routes/studio.py — AI Video Factory Studio Web UI & Control API.

Serves the operator workbench (`/studio`) and real-time pipeline control endpoints
(`/api/studio/*`) backed 100% by real disk artifacts under episodes/ and
orchestrator.run_pipeline (Rule 118 Zero-Mock, Rule 125 Single App).
"""

from __future__ import annotations

import asyncio
import datetime
import hmac
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import deque
from pathlib import Path
from typing import Any, Deque, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.services.market_scheduler import (
    AUTO_SCHEDULED_MARKETS,
    MANUAL_ONLY_MARKETS,
    PREVIEW_ONLY_MARKETS,
    is_manual_only_market,
    is_preview_only_market,
    normalize_market_code,
)
from app.services.preset_loader import list_available_presets, load_preset
from core.config import (
    CANONICAL_DISABLED_FLOW_ACCOUNTS,
    CANONICAL_FLOW_PRIORITY_ORDER,
)
from core.contracts.stages import StageID

logger = logging.getLogger("app.routes.studio")

router = APIRouter(tags=["studio"])

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
STUDIO_WEB_DIR = REPO_ROOT / "app" / "web" / "studio"
_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SAFE_ASSET_RE = re.compile(r"^[A-Za-z0-9._-]+\.(?:css|js|html|svg|png|ico)$")
_ALLOWED_MEDIA_EXTS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".mp4",
    ".mp3",
    ".wav",
    ".m4a",
    ".ass",
    ".srt",
    ".txt",
    ".json",
    ".html",
}

_STAGE_DISPLAY_NAMES: Dict[str, str] = {
    StageID.S1_IDEATION.value: "S01 Ideation",
    StageID.S2_RESEARCH.value: "S02 Research",
    StageID.S3_SCRIPT.value: "S03 Script",
    StageID.S4_CRITIC_SCRIPT.value: "S04 Critic Script",
    StageID.S5_DIRECTOR_PLAN.value: "S05 Director Plan",
    StageID.S6_CRITIC_VISUAL.value: "S06 Visual Critic",
    StageID.S7_IMAGE_GEN.value: "S07 Images (Flow)",
    StageID.S8_VIDEO_GEN.value: "S08 Videos (Omni x1)",
    StageID.S9_VOICE_TTS.value: "S09 Voice & Subkara",
    StageID.S10_RENDER.value: "S10 Master Render",
    StageID.S11_QC.value: "S11 QC Gate",
}

_JOBS_LOCK = threading.Lock()
_JOBS: Dict[str, Dict[str, Any]] = {}


def _resolve_episodes_root() -> Path:
    """Resolves canonical episodes directory across Windows local and Linux VPS."""
    env_dir = os.getenv("VF_EPISODES_DIR", "").strip()
    if env_dir:
        return Path(env_dir).resolve()
    if os.name != "nt":
        vps_eps = Path("/var/vf/episodes")
        if vps_eps.exists():
            return vps_eps.resolve()
    return (REPO_ROOT / "episodes").resolve()


def _resolve_api_token() -> str:
    return os.getenv("VF_API_TOKEN", "").strip()


def _is_loopback_request(request: Request) -> bool:
    client_host = getattr(getattr(request, "client", None), "host", "") or ""
    has_forwarded = bool(request.headers.get("x-forwarded-for") or request.headers.get("cf-connecting-ip"))
    is_test_mode = os.getenv("VF_TEST_MODE") in ("1", "true", "True") or bool(os.getenv("PYTEST_CURRENT_TEST"))
    allowed_hosts = {"127.0.0.1", "::1", "localhost", ""}
    if is_test_mode:
        allowed_hosts.add("testclient")
    return (client_host in allowed_hosts) and not has_forwarded


def _verify_studio_auth(request: Request) -> None:
    """Verifies Studio API access: seamless on verified loopback, fail-closed Bearer/Cookie remotely."""
    token = _resolve_api_token()
    is_loopback = _is_loopback_request(request)
    allow_loopback = (
        os.getenv("VF_ALLOW_UNAUTH_LOOPBACK") == "1"
        or os.getenv("ALLOW_UNAUTHENTICATED_LOOPBACK") == "1"
        or os.getenv("VF_STUDIO_LOCAL_MODE") == "1"
        or not token
    )
    if is_loopback and allow_loopback:
        return

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Unauthorized: remote access requires VF_API_TOKEN (fail-closed)",
        )

    auth_header = request.headers.get("Authorization", "")
    cookie_tok = request.cookies.get("vf_studio_token", "")
    expected_bearer = f"Bearer {token}".encode("utf-8")
    bearer_ok = bool(auth_header) and hmac.compare_digest(auth_header.encode("utf-8"), expected_bearer)
    cookie_ok = bool(cookie_tok) and hmac.compare_digest(cookie_tok.encode("utf-8"), token.encode("utf-8"))
    if not (bearer_ok or cookie_ok):
        raise HTTPException(status_code=401, detail="Unauthorized: invalid or missing studio credentials")


def _safe_read_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError) as exc:
        logger.debug("[studio] Failed reading JSON %s: %s", path, exc)
        return None


def _parse_ass_time_to_sec(raw: str) -> float:
    parts = str(raw or "").strip().split(":")
    if len(parts) != 3:
        return 0.0
    try:
        h = int(parts[0])
        m = int(parts[1])
        s = float(parts[2])
        return round(h * 3600.0 + m * 60.0 + s, 3)
    except ValueError:
        return 0.0


def _parse_ass_subtitles(ass_path: Path) -> Dict[str, Any]:
    """Parses ASS subtitles into timed plain cues and detects genuine {\\kf} karaoke tags."""
    if not ass_path.is_file():
        return {"font": None, "has_karaoke_kf": False, "cues": []}
    try:
        raw_text = ass_path.read_text(encoding="utf-8")
    except OSError as exc:
        logger.debug("[studio] Failed reading ASS %s: %s", ass_path, exc)
        return {"font": None, "has_karaoke_kf": False, "cues": []}

    font_name: Optional[str] = None
    cues: List[Dict[str, Any]] = []
    has_kf = False
    for line in raw_text.splitlines():
        if line.startswith("Style:"):
            cols = line.split(",")
            if len(cols) >= 2:
                font_name = cols[1].strip()
        elif line.startswith("Dialogue:"):
            parts = line.split(",", 9)
            if len(parts) < 10:
                continue
            st = _parse_ass_time_to_sec(parts[1])
            en = _parse_ass_time_to_sec(parts[2])
            body = parts[9].strip()
            if r"\kf" in body or r"\k" in body:
                has_kf = True
            plain = re.sub(r"\{[^}]*\}", "", body).strip()
            cues.append({
                "idx": len(cues) + 1,
                "start": st,
                "end": en,
                "text": plain,
                "raw": body,
            })
    return {"font": font_name, "has_karaoke_kf": has_kf, "cues": cues}


def _parse_chapters_file(chapters_path: Path) -> List[Dict[str, str]]:
    if not chapters_path.is_file():
        return []
    out: List[Dict[str, str]] = []
    try:
        for ln in chapters_path.read_text(encoding="utf-8").splitlines():
            line = ln.strip()
            if not line:
                continue
            m = re.match(r"^(\d{1,2}:\d{2}(?::\d{2})?)\s*[-–—]?\s*(.*)$", line)
            if m:
                tc = m.group(1)
                parts = [int(x) for x in tc.split(":")]
                sec = parts[0] * 60 + parts[1] if len(parts) == 2 else parts[0] * 3600 + parts[1] * 60 + parts[2]
                out.append({"timecode": tc, "start_sec": str(sec), "title": (m.group(2) or "Chapter").strip()})
    except OSError as exc:
        logger.debug("[studio] Failed reading chapters %s: %s", chapters_path, exc)
    return out


def _media_url(run_id: str, ep_dir: Path, file_path: Path) -> Optional[str]:
    if not file_path.is_file():
        return None
    try:
        rel = file_path.resolve().relative_to(ep_dir.resolve()).as_posix()
        return f"/api/studio/episodes/{run_id}/media/{rel}"
    except ValueError:
        return None


def _build_episode_summary(ep_dir: Path) -> Optional[Dict[str, Any]]:
    run_id = ep_dir.name
    if not _SAFE_RUN_ID_RE.match(run_id):
        return None
    manifest = _safe_read_json(ep_dir / "run_manifest.json")
    pc_plan = _safe_read_json(ep_dir / "papercut_plan.json")
    s3_art = _safe_read_json(ep_dir / "s03_script" / "artifact.json")
    s11_art = _safe_read_json(ep_dir / "s11_qc" / "artifact.json")

    if not any((manifest, pc_plan, s3_art)):
        return None

    stages_raw = (manifest or {}).get("stages") or {}
    stage_statuses: Dict[str, str] = {}
    done_count = 0
    for st in StageID:
        st_info = stages_raw.get(st.value) or {}
        st_status = str(st_info.get("status") or "pending")
        stage_statuses[st.value] = st_status
        if st_status == "done":
            done_count += 1

    market = (
        (manifest or {}).get("market")
        or (pc_plan or {}).get("market")
        or (run_id.split("_", 1)[0] if "_" in run_id else "EN")
    )
    title = (
        (s3_art or {}).get("payload", {}).get("title")
        or (pc_plan or {}).get("title")
        or run_id
    )
    duration_sec = (
        (pc_plan or {}).get("duration")
        or (s3_art or {}).get("payload", {}).get("est_duration_s")
    )
    scene_count = len((pc_plan or {}).get("scenes") or [])
    final_mp4 = ep_dir / "10_render" / "final.mp4"
    ass_file = ep_dir / "audio" / "subtitles.ass"
    s11_payload = (s11_art or {}).get("payload") or {}
    qc_verdict = (
        s11_payload.get("qc_verdict")
        or s11_payload.get("verdict")
        or ((s11_payload.get("qc_details") or {}).get("status"))
        or ((s11_art or {}).get("status").upper() if s11_art else None)
    )

    return {
        "run_id": run_id,
        "title": title,
        "market": str(market).upper(),
        "preset": (manifest or {}).get("preset") or (pc_plan or {}).get("engine") or "papercut_stopmotion",
        "updated_at": (manifest or {}).get("updated_at")
        or datetime.datetime.fromtimestamp(ep_dir.stat().st_mtime).isoformat(),
        "done_stages": done_count,
        "total_stages": len(StageID),
        "stage_statuses": stage_statuses,
        "duration_sec": round(float(duration_sec), 1) if duration_sec else None,
        "scene_count": scene_count,
        "has_final_mp4": final_mp4.is_file() and final_mp4.stat().st_size > 1024,
        "has_subtitles": ass_file.is_file() and ass_file.stat().st_size > 20,
        "qc_verdict": qc_verdict,
    }


def _evaluate_human_gates(ep_dir: Path, stage_statuses: Dict[str, str], gates_doc: Dict[str, Any]) -> List[Dict[str, Any]]:
    decisions = gates_doc.get("gates") or {}
    specs = [
        ("HG1", "Chọn Chủ Đề (S01)", StageID.S1_IDEATION.value, StageID.S2_RESEARCH.value),
        ("HG2", "Duyệt Kịch Bản & Audit (S04)", StageID.S4_CRITIC_SCRIPT.value, StageID.S9_VOICE_TTS.value),
        ("HG3", "Duyệt Ảnh & Storyboard (S07)", StageID.S7_IMAGE_GEN.value, StageID.S8_VIDEO_GEN.value),
    ]
    out: List[Dict[str, Any]] = []
    for gid, label, req_stage, next_stage in specs:
        req_done = stage_statuses.get(req_stage) == "done"
        next_started = stage_statuses.get(next_stage) in ("running", "done")
        dec = decisions.get(gid) or {}
        if dec.get("action") == "reject":
            status = "rejected"
        elif dec.get("action") == "approve" or next_started:
            status = "approved"
        elif req_done:
            status = "awaiting_approval"
        else:
            status = "locked"
        out.append({
            "gate_id": gid,
            "label": label,
            "required_stage": req_stage,
            "next_stage": next_stage,
            "status": status,
            "source": dec.get("source") or ("pipeline_resume" if next_started else None),
            "actor": dec.get("actor"),
            "updated_at": dec.get("updated_at"),
            "note": dec.get("note"),
        })
    return out


def _file_ref(run_id: str, ep_dir: Path, rel_path: str, label: str) -> Dict[str, Any]:
    fp = ep_dir / rel_path
    exists = fp.is_file()
    return {
        "label": label,
        "rel_path": rel_path,
        "exists": exists,
        "size_bytes": fp.stat().st_size if exists else 0,
        "url": _media_url(run_id, ep_dir, fp) if exists else None,
    }


def _glob_summary(run_id: str, ep_dir: Path, rel_dir: str, pattern: str, label: str) -> Dict[str, Any]:
    d = ep_dir / rel_dir
    files = sorted(p for p in d.glob(pattern) if p.is_file()) if d.is_dir() else []
    total_bytes = sum(p.stat().st_size for p in files)
    first_url = _media_url(run_id, ep_dir, files[0]) if files else None
    return {
        "label": label,
        "rel_path": f"{rel_dir}/{pattern}",
        "exists": len(files) > 0,
        "count": len(files),
        "size_bytes": total_bytes,
        "url": first_url,
    }


def _build_asset_lineage(
    run_id: str,
    ep_dir: Path,
    preset_name: str,
    stages_list: List[Dict[str, Any]],
    human_gates: List[Dict[str, Any]],
    flow_progress: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """Constructs authentic stage-by-stage Inputs -> Runner -> Stored Outputs -> Handoff chain."""
    stage_by_id = {s["stage"]: s for s in stages_list}
    gate_after_stage = {g["required_stage"]: g for g in human_gates}
    fp_stages = (flow_progress or {}).get("stages") or {}

    if preset_name == "papercut_stopmotion":
        order = [
            StageID.S1_IDEATION.value,
            StageID.S2_RESEARCH.value,
            StageID.S3_SCRIPT.value,
            StageID.S4_CRITIC_SCRIPT.value,
            StageID.S9_VOICE_TTS.value,
            StageID.S5_DIRECTOR_PLAN.value,
            StageID.S7_IMAGE_GEN.value,
            StageID.S8_VIDEO_GEN.value,
            StageID.S10_RENDER.value,
            StageID.S11_QC.value,
        ]
    else:
        order = [st.value for st in StageID]

    specs: Dict[str, Dict[str, Any]] = {
        StageID.S1_IDEATION.value: {
            "runner": "VPS Cloud · GPT-6-Astra",
            "storage_dir": "s01_ideation/",
            "inputs": lambda: [{"label": "Keyword / Trends RSS", "rel_path": "CLI --topic / Trends", "exists": True, "size_bytes": 0, "url": None}],
            "outputs": lambda: [_file_ref(run_id, ep_dir, "s01_ideation/artifact.json", "Candidate JSON")],
            "handoff": "Chờ duyệt HG1 → S02 Research",
        },
        StageID.S2_RESEARCH.value: {
            "runner": "VPS Cloud · Search & Ledger",
            "storage_dir": "s02_research/",
            "inputs": lambda: [_file_ref(run_id, ep_dir, "s01_ideation/artifact.json", "S01 Candidate")],
            "outputs": lambda: [_file_ref(run_id, ep_dir, "s02_research/artifact.json", "Evidence Ledger")],
            "handoff": "Nạp Evidence Ledger → S03 Script",
        },
        StageID.S3_SCRIPT.value: {
            "runner": "VPS Cloud · Claude Opus 5.5",
            "storage_dir": "s03_script/",
            "inputs": lambda: [_file_ref(run_id, ep_dir, "s02_research/artifact.json", "S02 Evidence")],
            "outputs": lambda: [_file_ref(run_id, ep_dir, "s03_script/artifact.json", "5-Beat Script")],
            "handoff": "Nạp Script → S04 Critic Script",
        },
        StageID.S4_CRITIC_SCRIPT.value: {
            "runner": "VPS Cloud · Astra Critic",
            "storage_dir": "s04_critic_script/",
            "inputs": lambda: [_file_ref(run_id, ep_dir, "s03_script/artifact.json", "S03 Script")],
            "outputs": lambda: [_file_ref(run_id, ep_dir, "s04_critic_script/artifact.json", "Critic PASS")],
            "handoff": "Chờ duyệt HG2 → S09 Voice & Subkara",
        },
        StageID.S9_VOICE_TTS.value: {
            "runner": "VPS / Local · Edge-TTS + Whisper",
            "storage_dir": "audio/",
            "inputs": lambda: [_file_ref(run_id, ep_dir, "s03_script/artifact.json", "Verified Script")],
            "outputs": lambda: [
                _file_ref(run_id, ep_dir, "audio/voice_narration.mp3", "Voice MP3"),
                _file_ref(run_id, ep_dir, "audio/subtitles.ass", "Subkara ASS"),
                _file_ref(run_id, ep_dir, "audio/transcript_segments.json", "Word Timestamps"),
            ],
            "handoff": "Khóa nhịp 0ms drift → S05 Director Plan",
        },
        StageID.S5_DIRECTOR_PLAN.value: {
            "runner": "VPS / Local · Opus 5.5 Director",
            "storage_dir": "papercut_plan.json",
            "inputs": lambda: [
                _file_ref(run_id, ep_dir, "audio/transcript_segments.json", "ASR Segments"),
                _file_ref(run_id, ep_dir, "s02_research/artifact.json", "S02 Facts"),
            ],
            "outputs": lambda: [
                _file_ref(run_id, ep_dir, "papercut_plan.json", "Papercut Plan"),
                _file_ref(run_id, ep_dir, "bulk_image_prompts.txt", "Image Prompts"),
                _file_ref(run_id, ep_dir, "flow_video_manifest.json", "Omni Manifest"),
            ],
            "handoff": "Cấp Prompt & Slots → S07 Images",
        },
        StageID.S6_CRITIC_VISUAL.value: {
            "runner": "VPS Cloud · Visual Critic",
            "storage_dir": "s06_critic_visual/",
            "inputs": lambda: [_file_ref(run_id, ep_dir, "papercut_plan.json", "Director Plan")],
            "outputs": lambda: [_file_ref(run_id, ep_dir, "s06_critic_visual/artifact.json", "Visual PASS")],
            "handoff": "Xác nhận mỹ thuật → S07 Images",
        },
        StageID.S7_IMAGE_GEN.value: {
            "runner": "Local Playwright · 5 Acc (Nano Banana 2.1 · x1)",
            "storage_dir": "composite_seeds/",
            "inputs": lambda: [
                _file_ref(run_id, ep_dir, "papercut_plan.json", "Scene Prompts"),
                _file_ref(run_id, ep_dir, "bulk_image_prompts.txt", "Bulk Prompts"),
            ],
            "outputs": lambda: [
                _glob_summary(run_id, ep_dir, "composite_seeds", "composite_scene_*.png", "Composite Seeds PNG"),
                _file_ref(run_id, ep_dir, "master_sheets/master_sheet_scenes.png", "Master Scene Sheet"),
            ],
            "handoff": "Chờ duyệt HG3 → S08 Omni Video",
        },
        StageID.S8_VIDEO_GEN.value: {
            "runner": "Local Playwright · 5 Acc (Omni 1.2 Flash · x1)",
            "storage_dir": "video_clips/",
            "inputs": lambda: [
                _glob_summary(run_id, ep_dir, "composite_seeds", "composite_scene_*.png", "Seed PNGs"),
                _file_ref(run_id, ep_dir, "flow_video_manifest.json", "Omni Manifest"),
            ],
            "outputs": lambda: [
                _glob_summary(run_id, ep_dir, "video_clips", "clip_scene_*.mp4", "I2V Video Clips MP4"),
            ],
            "handoff": "Ghép chuỗi + Subkara + Stereo → S10 Render",
        },
        StageID.S10_RENDER.value: {
            "runner": "VPS / Local · FFmpeg Assembler (Stereo AAC)",
            "storage_dir": "10_render/",
            "inputs": lambda: [
                _glob_summary(run_id, ep_dir, "video_clips", "clip_scene_*.mp4", "I2V Clips"),
                _file_ref(run_id, ep_dir, "audio/voice_narration.mp3", "Voice MP3"),
                _file_ref(run_id, ep_dir, "audio/subtitles.ass", "Subkara ASS"),
            ],
            "outputs": lambda: [
                _file_ref(run_id, ep_dir, "10_render/final.mp4", "Master Final MP4"),
                _file_ref(run_id, ep_dir, "10_render/chapters.txt", "YouTube Chapters"),
            ],
            "handoff": "Kiểm định kỹ thuật & âm lượng → S11 QC",
        },
        StageID.S11_QC.value: {
            "runner": "VPS / Local · Optical & EBU R128 QC",
            "storage_dir": "s11_qc/",
            "inputs": lambda: [_file_ref(run_id, ep_dir, "10_render/final.mp4", "Final MP4")],
            "outputs": lambda: [_file_ref(run_id, ep_dir, "s11_qc/artifact.json", "QC Verdict Report")],
            "handoff": "Sẵn sàng Upload YouTube (HG5)",
        },
    }

    chain: List[Dict[str, Any]] = []
    for st_id in order:
        st_meta = stage_by_id.get(st_id) or {"stage": st_id, "label": _STAGE_DISPLAY_NAMES.get(st_id, st_id), "status": "pending"}
        spec = specs.get(st_id)
        if spec is None:
            continue
        fp = fp_stages.get(st_id)
        chain.append({
            "stage": st_id,
            "label": st_meta.get("label"),
            "status": st_meta.get("status", "pending"),
            "latency_sec": st_meta.get("latency_sec"),
            "runner": spec["runner"],
            "storage_dir": spec["storage_dir"],
            "inputs": spec["inputs"](),
            "outputs": spec["outputs"](),
            "handoff": spec["handoff"],
            "gate_after": gate_after_stage.get(st_id),
            "flow_rotation": fp,
        })
    return chain


class CreateRunRequest(BaseModel):
    keyword: str = Field(..., min_length=2, max_length=300)
    market: str = Field(default="KR", pattern=r"^(KR|EN|JA|VN)$")
    preset: str = Field(default="papercut_stopmotion", min_length=2, max_length=80)
    burn_subtitles: bool = True
    auto_mode: bool = False
    dry_run: bool = False
    max_duration: Optional[float] = Field(default=None, gt=20.0, le=900.0)


class GateDecisionRequest(BaseModel):
    action: str = Field(..., pattern=r"^(approve|reject)$")
    note: str = Field(default="", max_length=500)
    resume: bool = False


class AuthLoginRequest(BaseModel):
    token: str = Field(..., min_length=1, max_length=512)


class ManualScanRequest(BaseModel):
    market: str = Field(default="VN", pattern=r"^(VN|VI|KR|EN|JA|JP)$")
    mode: str = Field(default="discover", pattern=r"^(discover|produce)$")
    preset: str = Field(default="papercut_stopmotion", min_length=2, max_length=80)
    custom_term: Optional[str] = Field(default=None, max_length=200)
    max_candidates: int = Field(default=15, ge=1, le=50)
    dry_run: bool = False


def _slugify_keyword(keyword: str) -> str:
    ascii_part = re.sub(r"[^a-z0-9]+", "_", keyword.lower()).strip("_")
    if len(ascii_part) >= 4:
        return ascii_part[:28].strip("_")
    import hashlib
    digest = hashlib.sha1(keyword.encode("utf-8")).hexdigest()[:8]
    return f"topic_{digest}"


def _next_run_id(ep_root: Path, market: str, keyword: str) -> str:
    prefix = f"{market}_EP"
    max_num = 0
    if ep_root.exists():
        for child in ep_root.iterdir():
            if not child.is_dir():
                continue
            m = re.match(rf"^{re.escape(market)}_EP(\d{{4}})\b", child.name)
            if m:
                max_num = max(max_num, int(m.group(1)))
    slug = _slugify_keyword(keyword)
    return f"{prefix}{max_num + 1:04d}_{slug}"


def _launch_pipeline_job(cmd: List[str], run_id: str, label: str, ep_root: Path) -> Dict[str, Any]:
    job_id = f"job_{uuid.uuid4().hex[:10]}"
    log_dir = ep_root / "_studio_logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / f"{job_id}.log"

    buf: Deque[str] = deque(maxlen=600)
    cond = threading.Condition()
    env = dict(os.environ)
    env["PYTHONUNBUFFERED"] = "1"
    env["VF_EPISODES_DIR"] = str(ep_root)

    proc = subprocess.Popen(
        cmd,
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
        env=env,
    )

    job: Dict[str, Any] = {
        "job_id": job_id,
        "run_id": run_id,
        "label": label,
        "command": " ".join(cmd),
        "status": "running",
        "exit_code": None,
        "started_at": datetime.datetime.now().isoformat(),
        "finished_at": None,
        "log_file": str(log_file),
        "logs": buf,
        "cond": cond,
        "proc": proc,
    }
    with _JOBS_LOCK:
        _JOBS[job_id] = job

    def _pump_stdout() -> None:
        try:
            with open(log_file, "w", encoding="utf-8") as lf:
                if proc.stdout is not None:
                    for raw_line in proc.stdout:
                        line = raw_line.rstrip("\r\n")
                        lf.write(line + "\n")
                        lf.flush()
                        with cond:
                            buf.append(line)
                            cond.notify_all()
        except OSError as exc:
            logger.warning("[studio] Log stream notice for %s: %s", job_id, exc)
        finally:
            rc = proc.wait()
            with cond:
                job["exit_code"] = rc
                job["status"] = "completed" if rc == 0 else "failed"
                job["finished_at"] = datetime.datetime.now().isoformat()
                cond.notify_all()

    threading.Thread(target=_pump_stdout, name=f"studio-{job_id}", daemon=True).start()
    return {
        "job_id": job_id,
        "run_id": run_id,
        "label": label,
        "status": "running",
        "started_at": job["started_at"],
    }


@router.get("/studio", response_class=HTMLResponse)
@router.get("/studio/", response_class=HTMLResponse)
def studio_index() -> HTMLResponse:
    html_file = STUDIO_WEB_DIR / "index.html"
    if not html_file.is_file():
        raise HTTPException(status_code=404, detail="Studio UI bundle missing")
    return HTMLResponse(content=html_file.read_text(encoding="utf-8"))


@router.get("/studio/assets/{asset_name}")
@router.get("/studio/{asset_name}")
def studio_asset(asset_name: str) -> FileResponse:
    if not _SAFE_ASSET_RE.match(asset_name):
        raise HTTPException(status_code=404, detail="Asset not found")
    target = (STUDIO_WEB_DIR / asset_name).resolve()
    if not target.is_relative_to(STUDIO_WEB_DIR.resolve()) or not target.is_file():
        raise HTTPException(status_code=404, detail="Asset not found")
    return FileResponse(path=target)


@router.get("/studio.css")
def studio_css_root() -> FileResponse:
    return studio_asset("studio.css")


@router.get("/studio.js")
def studio_js_root() -> FileResponse:
    return studio_asset("studio.js")


@router.get("/api/studio/auth/status")
def studio_auth_status(request: Request) -> Dict[str, Any]:
    token = _resolve_api_token()
    is_loopback = _is_loopback_request(request)
    try:
        _verify_studio_auth(request)
        authed = True
    except HTTPException:
        authed = False
    return {
        "authenticated": authed,
        "requires_token": bool(token) and not is_loopback,
        "mode": "local_loopback" if is_loopback else "remote_vps",
    }


@router.post("/api/studio/auth/login")
def studio_auth_login(body: AuthLoginRequest, response: Response) -> Dict[str, Any]:
    token = _resolve_api_token()
    if not token:
        return {"authenticated": True, "mode": "open_local"}
    if not hmac.compare_digest(body.token.strip().encode("utf-8"), token.encode("utf-8")):
        raise HTTPException(status_code=401, detail="Invalid studio access token")
    response.set_cookie(
        key="vf_studio_token",
        value=token,
        httponly=True,
        samesite="strict",
        max_age=60 * 60 * 12,
    )
    return {"authenticated": True}


@router.post("/api/studio/auth/logout")
def studio_auth_logout(response: Response) -> Dict[str, Any]:
    response.delete_cookie("vf_studio_token")
    return {"authenticated": False}


@router.get("/api/studio/overview", dependencies=[Depends(_verify_studio_auth)])
def studio_overview() -> Dict[str, Any]:
    ep_root = _resolve_episodes_root()
    presets_data: List[Dict[str, Any]] = []
    for pname in sorted(list_available_presets(REPO_ROOT)):
        try:
            p = load_preset(pname, repo_root=REPO_ROOT)
            presets_data.append({
                "name": p.name,
                "duration_min_s": p.duration_window_s.min,
                "duration_target_s": p.duration_window_s.target,
                "duration_max_s": p.duration_window_s.max,
                "beat_duration_min_s": p.beat_duration_min_s,
                "beat_duration_max_s": p.beat_duration_max_s,
                "burn_subtitles_default": p.burn_subtitles,
                "aspect_ratio": p.aspect_ratio,
            })
        except Exception as exc:
            logger.debug("[studio] Skipping preset %s: %s", pname, exc)

    profiles_root = Path.home() / ".gemini" / "profiles"
    flow_accounts = []
    for idx, acc_id in enumerate(CANONICAL_FLOW_PRIORITY_ORDER, start=1):
        prof_dir = profiles_root / acc_id
        flow_accounts.append({
            "account_id": acc_id,
            "priority": idx,
            "status": "active",
            "output_quota": "x1",
            "profile_present": prof_dir.exists(),
        })
    for acc_id, reason in sorted(CANONICAL_DISABLED_FLOW_ACCOUNTS.items()):
        flow_accounts.append({
            "account_id": acc_id,
            "priority": 99,
            "status": "disabled",
            "output_quota": "off",
            "reason": reason,
            "profile_present": (profiles_root / acc_id).exists(),
        })

    with _JOBS_LOCK:
        active_jobs = sum(1 for j in _JOBS.values() if j["status"] == "running")

    return {
        "episodes_dir": str(ep_root),
        "presets": presets_data,
        "markets": ["KR", "EN", "JA", "VN"],
        "market_policies": {
            "auto_scheduled": list(AUTO_SCHEDULED_MARKETS),
            "manual_only": list(MANUAL_ONLY_MARKETS),
            "preview_only_no_upload": list(PREVIEW_ONLY_MARKETS),
        },
        "flow_fleet": {
            "active_count": len(CANONICAL_FLOW_PRIORITY_ORDER),
            "disabled_count": len(CANONICAL_DISABLED_FLOW_ACCOUNTS),
            "output_mode": "x1",
            "video_model": "Omni 1.2 Flash",
            "image_model": "Nano Banana 2.1",
            "accounts": flow_accounts,
        },
        "active_jobs": active_jobs,
    }


@router.get("/api/studio/episodes", dependencies=[Depends(_verify_studio_auth)])
def studio_list_episodes(market: Optional[str] = None) -> Dict[str, Any]:
    ep_root = _resolve_episodes_root()
    mkt_filter = normalize_market_code(market) if market and market.strip().upper() != "ALL" else None
    items: List[Dict[str, Any]] = []
    if ep_root.exists():
        for child in ep_root.iterdir():
            if not child.is_dir() or child.name.startswith((".", "_")):
                continue
            summary = _build_episode_summary(child)
            if summary is None:
                continue
            ep_mkt = normalize_market_code(str(summary.get("market") or ""))
            if mkt_filter and ep_mkt != mkt_filter:
                continue
            summary["is_manual_only"] = is_manual_only_market(ep_mkt)
            summary["is_preview_only"] = is_preview_only_market(ep_mkt)
            items.append(summary)
    items.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
    return {"episodes": items, "count": len(items), "market_filter": mkt_filter or "ALL"}


@router.get("/api/studio/episodes/{run_id}", dependencies=[Depends(_verify_studio_auth)])
def studio_episode_detail(run_id: str) -> Dict[str, Any]:
    if not _SAFE_RUN_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run_id")
    ep_root = _resolve_episodes_root()
    ep_dir = (ep_root / run_id).resolve()
    if not ep_dir.is_relative_to(ep_root) or not ep_dir.is_dir():
        raise HTTPException(status_code=404, detail="Episode not found")

    summary = _build_episode_summary(ep_dir)
    if summary is None:
        raise HTTPException(status_code=404, detail="Episode has no recognizable pipeline artifacts")

    manifest = _safe_read_json(ep_dir / "run_manifest.json") or {}
    stages_raw = manifest.get("stages") or {}
    stages_list: List[Dict[str, Any]] = []
    for st in StageID:
        st_info = stages_raw.get(st.value) or {}
        art_path = ep_dir / st.value / "artifact.json"
        art_doc = _safe_read_json(art_path)
        stages_list.append({
            "stage": st.value,
            "label": _STAGE_DISPLAY_NAMES.get(st.value, st.value),
            "status": str(st_info.get("status") or "pending"),
            "attempts": int(st_info.get("attempts") or 0),
            "started_at": st_info.get("started_at"),
            "finished_at": st_info.get("finished_at"),
            "error": st_info.get("error"),
            "latency_sec": (art_doc or {}).get("provenance", {}).get("latency_sec"),
            "has_artifact": art_path.is_file(),
        })

    gates_doc = _safe_read_json(ep_dir / "studio_gates.json") or {}
    human_gates = _evaluate_human_gates(ep_dir, summary["stage_statuses"], gates_doc)

    s3_art = _safe_read_json(ep_dir / StageID.S3_SCRIPT.value / "artifact.json") or {}
    s3_payload = s3_art.get("payload") or {}
    script_data = {
        "title": s3_payload.get("title") or summary["title"],
        "topic": s3_payload.get("topic"),
        "total_words": s3_payload.get("total_words"),
        "est_duration_s": s3_payload.get("est_duration_s"),
        "beats": s3_payload.get("beats") or [],
    }

    pc_plan = _safe_read_json(ep_dir / "papercut_plan.json")
    dir_plan = _safe_read_json(ep_dir / "director_plan.json")
    raw_scenes = (pc_plan or dir_plan or {}).get("scenes") or []
    scenes_out: List[Dict[str, Any]] = []
    for idx, sc in enumerate(raw_scenes):
        if not isinstance(sc, dict):
            continue
        sc_id = str(sc.get("scene_id") or f"SCENE_{idx + 1:02d}")
        sc_low = sc_id.lower()
        img_file = ep_dir / "composite_seeds" / f"composite_{sc_low}.png"
        clip_file = ep_dir / "video_clips" / f"clip_{sc_low}.mp4"
        scenes_out.append({
            "idx": sc.get("idx", idx),
            "scene_id": sc_id,
            "beat": sc.get("beat"),
            "start": sc.get("start"),
            "end": sc.get("end"),
            "duration_sec": sc.get("duration_sec"),
            "narration": sc.get("narration") or "",
            "chapter_title": sc.get("chapter_title") or sc.get("headline"),
            "hero_object": sc.get("hero_object"),
            "choreography_mode": sc.get("choreography_mode"),
            "image_prompt": sc.get("image_prompt"),
            "video_prompt": sc.get("video_prompt"),
            "image_url": _media_url(run_id, ep_dir, img_file),
            "clip_url": _media_url(run_id, ep_dir, clip_file),
        })

    ass_path = ep_dir / "audio" / "subtitles.ass"
    voice_path = ep_dir / "audio" / "voice_narration.mp3"
    sub_parsed = _parse_ass_subtitles(ass_path)
    word_ts = _safe_read_json(ep_dir / "audio" / "transcript_segments.json")

    final_mp4 = ep_dir / "10_render" / "final.mp4"
    chapters_file = ep_dir / "10_render" / "chapters.txt"
    master_sheet_png = ep_dir / "master_sheets" / "master_sheet_scenes.png"
    master_sheet_html = ep_dir / "master_sheets" / "master_sheet_scenes.html"
    s11_art = _safe_read_json(ep_dir / StageID.S11_QC.value / "artifact.json") or {}
    s11_payload = s11_art.get("payload") or {}
    qc_details = s11_payload.get("qc_details") or {}
    s10_art = _safe_read_json(ep_dir / StageID.S10_RENDER.value / "artifact.json") or {}
    s10_payload = s10_art.get("payload") or {}

    from app.services.flow_progress_tracker import read_or_reconcile_flow_progress
    from app.services import telegram_buttons as _tb
    from app.services import telegram_poller as _tp

    flow_progress = read_or_reconcile_flow_progress(ep_dir)
    lineage = _build_asset_lineage(
        run_id=run_id,
        ep_dir=ep_dir,
        preset_name=str(summary.get("preset") or "papercut_stopmotion"),
        stages_list=stages_list,
        human_gates=human_gates,
        flow_progress=flow_progress,
    )

    return {
        "summary": summary,
        "stages": stages_list,
        "human_gates": human_gates,
        "telegram_sync": {
            "enabled": _tb.is_enabled(),
            "poller_active": _tp.is_poller_enabled(),
        },
        "flow_progress": flow_progress,
        "lineage": lineage,
        "script": script_data,
        "scenes": scenes_out,
        "subtitles": {
            "font": sub_parsed["font"],
            "has_karaoke_kf": sub_parsed["has_karaoke_kf"],
            "cues": sub_parsed["cues"],
            "ass_url": _media_url(run_id, ep_dir, ass_path),
            "audio_url": _media_url(run_id, ep_dir, voice_path),
            "audio_duration_sec": (word_ts or {}).get("duration") or summary["duration_sec"],
            "timing_source": (word_ts or {}).get("timing_source"),
        },
        "render": {
            "final_mp4_url": _media_url(run_id, ep_dir, final_mp4),
            "file_size_bytes": final_mp4.stat().st_size if final_mp4.is_file() else None,
            "chapters": _parse_chapters_file(chapters_file),
            "chapters_url": _media_url(run_id, ep_dir, chapters_file),
            "master_sheet_png_url": _media_url(run_id, ep_dir, master_sheet_png),
            "master_sheet_html_url": _media_url(run_id, ep_dir, master_sheet_html),
        },
        "qc": {
            "verdict": s11_payload.get("qc_verdict") or s11_payload.get("verdict") or qc_details.get("status") or summary["qc_verdict"],
            "mean_motion": qc_details.get("mean_motion_energy_pct") if qc_details.get("mean_motion_energy_pct") is not None else s11_payload.get("mean_motion"),
            "max_freeze": qc_details.get("max_freeze_duration_sec") if qc_details.get("max_freeze_duration_sec") is not None else (s11_payload.get("max_freeze_sec") or s11_payload.get("max_freeze")),
            "duration_sec": qc_details.get("actual_duration_sec") or s11_payload.get("duration_sec") or s10_payload.get("duration_sec") or summary["duration_sec"],
            "loudness_lufs": qc_details.get("integrated_loudness_lufs") if qc_details.get("integrated_loudness_lufs") is not None else (s10_payload.get("loudness") or {}).get("integrated_lufs"),
            "true_peak_dbtp": qc_details.get("true_peak_dbtp") if qc_details.get("true_peak_dbtp") is not None else (s10_payload.get("loudness") or {}).get("true_peak_dbtp"),
        },
    }


@router.get("/api/studio/episodes/{run_id}/media/{rel_path:path}", dependencies=[Depends(_verify_studio_auth)])
def studio_episode_media(run_id: str, rel_path: str) -> FileResponse:
    if not _SAFE_RUN_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run_id")
    ep_root = _resolve_episodes_root()
    ep_dir = (ep_root / run_id).resolve()
    if not ep_dir.is_relative_to(ep_root) or not ep_dir.is_dir():
        raise HTTPException(status_code=404, detail="Episode not found")

    target = (ep_dir / rel_path).resolve()
    if not target.is_relative_to(ep_dir):
        raise HTTPException(status_code=403, detail="Forbidden path traversal")
    if target.suffix.lower() not in _ALLOWED_MEDIA_EXTS:
        raise HTTPException(status_code=403, detail="Unsupported media extension")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Media file not found")

    return FileResponse(path=target)


@router.post("/api/studio/runs", dependencies=[Depends(_verify_studio_auth)])
def studio_create_run(req: CreateRunRequest) -> Dict[str, Any]:
    available = set(list_available_presets(REPO_ROOT))
    if req.preset not in available:
        raise HTTPException(status_code=400, detail=f"Unknown preset: {req.preset}")

    ep_root = _resolve_episodes_root()
    run_id = _next_run_id(ep_root, req.market, req.keyword)
    cmd = [
        sys.executable,
        "-m",
        "orchestrator.run_pipeline",
        "--profile",
        "prod",
        "--run-id",
        run_id,
        "--topic",
        req.keyword.strip(),
        "--market",
        req.market,
        "--preset",
        req.preset,
    ]
    if req.burn_subtitles:
        cmd.append("--burn-subtitles")
    if req.auto_mode:
        cmd.append("--auto")
    else:
        cmd.append("--human-gates")
    if req.dry_run:
        cmd.append("--dry-run")
    if req.max_duration is not None:
        cmd.extend(["--max-duration", str(req.max_duration)])

    return _launch_pipeline_job(cmd=cmd, run_id=run_id, label=f"Launch {req.market}: {req.keyword.strip()}", ep_root=ep_root)


@router.get("/api/studio/jobs", dependencies=[Depends(_verify_studio_auth)])
def studio_list_jobs() -> Dict[str, Any]:
    with _JOBS_LOCK:
        jobs_out = [
            {
                "job_id": j["job_id"],
                "run_id": j["run_id"],
                "label": j["label"],
                "status": j["status"],
                "exit_code": j["exit_code"],
                "started_at": j["started_at"],
                "finished_at": j["finished_at"],
                "tail_lines": list(j["logs"])[-80:],
            }
            for j in _JOBS.values()
        ]
    jobs_out.sort(key=lambda x: x["started_at"], reverse=True)
    return {"jobs": jobs_out}


@router.get("/api/studio/jobs/{job_id}/stream", dependencies=[Depends(_verify_studio_auth)])
async def studio_stream_job(job_id: str) -> StreamingResponse:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")

    async def _event_gen():
        sent_idx = 0
        cond: threading.Condition = job["cond"]
        while True:
            with cond:
                lines = list(job["logs"])
                status = job["status"]
                exit_code = job["exit_code"]
            while sent_idx < len(lines):
                payload = json.dumps({"type": "log", "line": lines[sent_idx]}, ensure_ascii=False)
                yield f"data: {payload}\n\n"
                sent_idx += 1
            if status != "running":
                done_payload = json.dumps({"type": "done", "status": status, "exit_code": exit_code}, ensure_ascii=False)
                yield f"data: {done_payload}\n\n"
                break
            await asyncio.sleep(0.35)

    return StreamingResponse(_event_gen(), media_type="text/event-stream")


@router.post("/api/studio/jobs/{job_id}/stop", dependencies=[Depends(_verify_studio_auth)])
def studio_stop_job(job_id: str) -> Dict[str, Any]:
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    proc: subprocess.Popen = job["proc"]
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        with job["cond"]:
            job["status"] = "stopped"
            job["exit_code"] = proc.returncode
            job["finished_at"] = datetime.datetime.now().isoformat()
            job["cond"].notify_all()
    return {"job_id": job_id, "status": job["status"], "exit_code": job["exit_code"]}


@router.get("/api/studio/episodes/{run_id}/lineage", dependencies=[Depends(_verify_studio_auth)])
def studio_episode_lineage(run_id: str) -> Dict[str, Any]:
    detail = studio_episode_detail(run_id)
    return {
        "run_id": run_id,
        "summary": detail["summary"],
        "human_gates": detail["human_gates"],
        "telegram_sync": detail["telegram_sync"],
        "flow_progress": detail["flow_progress"],
        "lineage": detail["lineage"],
    }


@router.get("/api/studio/episodes/{run_id}/progress/stream", dependencies=[Depends(_verify_studio_auth)])
async def studio_episode_progress_stream(run_id: str) -> StreamingResponse:
    if not _SAFE_RUN_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run_id")
    ep_root = _resolve_episodes_root()
    ep_dir = (ep_root / run_id).resolve()
    if not ep_dir.is_relative_to(ep_root) or not ep_dir.is_dir():
        raise HTTPException(status_code=404, detail="Episode not found")

    async def _gen():
        from app.services.flow_progress_tracker import read_or_reconcile_flow_progress

        last_sig = ""
        for _ in range(180):
            watch_files = [
                ep_dir / "flow_progress.json",
                ep_dir / "run_manifest.json",
                ep_dir / "studio_gates.json",
            ]
            sig = "|".join(str(p.stat().st_mtime_ns) if p.exists() else "0" for p in watch_files)
            if sig != last_sig:
                last_sig = sig
                fp = read_or_reconcile_flow_progress(ep_dir)
                manifest = _safe_read_json(ep_dir / "run_manifest.json") or {}
                gates_doc = _safe_read_json(ep_dir / "studio_gates.json") or {}
                statuses = {st.value: str((manifest.get("stages") or {}).get(st.value, {}).get("status") or "pending") for st in StageID}
                hgs = _evaluate_human_gates(ep_dir, statuses, gates_doc)
                payload = json.dumps({"type": "progress", "flow_progress": fp, "human_gates": hgs, "stages": statuses}, ensure_ascii=False)
                yield f"data: {payload}\n\n"
            await asyncio.sleep(1.5)

    return StreamingResponse(_gen(), media_type="text/event-stream")


@router.post("/api/studio/episodes/{run_id}/gates/{gate_id}", dependencies=[Depends(_verify_studio_auth)])
def studio_decide_gate(run_id: str, gate_id: str, body: GateDecisionRequest) -> Dict[str, Any]:
    from app.services.human_gate_sync import notify_telegram_gate_decision, record_gate_decision

    gate_key = gate_id.strip().upper()
    if gate_key not in ("HG1", "HG2", "HG3", "HG5"):
        raise HTTPException(status_code=400, detail="gate_id must be HG1, HG2, HG3, or HG5")
    if not _SAFE_RUN_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run_id")

    ep_root = _resolve_episodes_root()
    ep_dir = (ep_root / run_id).resolve()
    if not ep_dir.is_relative_to(ep_root) or not ep_dir.is_dir():
        raise HTTPException(status_code=404, detail="Episode not found")

    record_gate_decision(
        ep_dir=ep_dir,
        gate_id=gate_key,
        action=body.action,
        source="web_studio",
        actor="Web Studio Operator",
        note=body.note.strip(),
    )
    tg_msg_id = notify_telegram_gate_decision(
        run_id=run_id,
        gate_id=gate_key,
        action=body.action,
        source="web_studio",
        note=body.note.strip(),
    )

    resumed_job: Optional[Dict[str, Any]] = None
    if body.action == "approve" and body.resume:
        manifest = _safe_read_json(ep_dir / "run_manifest.json") or {}
        preset_name = str(manifest.get("preset") or "papercut_stopmotion")
        market_code = str(manifest.get("market") or "KR")
        if gate_key == "HG1":
            rng_args = ["--from", StageID.S2_RESEARCH.value, "--to", StageID.S4_CRITIC_SCRIPT.value]
        elif gate_key == "HG2":
            start_s = StageID.S9_VOICE_TTS.value if preset_name == "papercut_stopmotion" else StageID.S5_DIRECTOR_PLAN.value
            rng_args = ["--from", start_s, "--to", StageID.S7_IMAGE_GEN.value]
        else:
            rng_args = ["--from", StageID.S8_VIDEO_GEN.value, "--to", StageID.S11_QC.value]

        cmd = [
            sys.executable,
            "-m",
            "orchestrator.run_pipeline",
            "--profile",
            "prod",
            "--run-id",
            run_id,
            "--market",
            market_code,
            "--preset",
            preset_name,
            *rng_args,
        ]
        resumed_job = _launch_pipeline_job(cmd=cmd, run_id=run_id, label=f"Resume {gate_key} -> next", ep_root=ep_root)

    return {"run_id": run_id, "gate_id": gate_key, "action": body.action, "telegram_synced": bool(tg_msg_id), "job": resumed_job}


@router.post("/api/studio/episodes/{run_id}/gates/{gate_id}/notify-telegram", dependencies=[Depends(_verify_studio_auth)])
def studio_push_gate_telegram(run_id: str, gate_id: str) -> Dict[str, Any]:
    from app.services.human_gate_sync import send_gate_card_to_telegram

    gate_key = gate_id.strip().upper()
    if gate_key not in ("HG1", "HG2", "HG3", "HG5"):
        raise HTTPException(status_code=400, detail="gate_id must be HG1, HG2, HG3, or HG5")
    if not _SAFE_RUN_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run_id")
    ep_root = _resolve_episodes_root()
    ep_dir = (ep_root / run_id).resolve()
    if not ep_dir.is_relative_to(ep_root) or not ep_dir.is_dir():
        raise HTTPException(status_code=404, detail="Episode not found")

    msg_id = send_gate_card_to_telegram(ep_dir=ep_dir, run_id=run_id, gate_id=gate_key)
    return {"run_id": run_id, "gate_id": gate_key, "sent": bool(msg_id), "telegram_message_id": msg_id}


@router.post("/api/studio/scans", dependencies=[Depends(_verify_studio_auth)])
def studio_trigger_manual_scan(req: ManualScanRequest) -> Dict[str, Any]:
    """Triggers an on-demand trend scan job (e.g., manual-only VN preview market)."""
    available = set(list_available_presets(REPO_ROOT))
    if req.preset not in available:
        raise HTTPException(status_code=400, detail=f"Unknown preset: {req.preset}")

    mkt = normalize_market_code(req.market)
    ep_root = _resolve_episodes_root()
    cmd = [
        sys.executable,
        "scripts/run_trend_pipeline.py",
        "--market",
        mkt,
        "--force",
        "--preset",
        req.preset,
        "--max-candidates",
        str(req.max_candidates),
    ]
    if req.mode == "discover":
        cmd.append("--no-produce")
    if req.custom_term and req.custom_term.strip():
        cmd.extend(["--term", req.custom_term.strip()])
    if req.dry_run:
        cmd.append("--dry-run")

    scan_run_id = f"SCAN_{mkt}_{req.mode.upper()}"
    return _launch_pipeline_job(
        cmd=cmd,
        run_id=scan_run_id,
        label=f"Manual Scan {mkt} ({req.mode})",
        ep_root=ep_root,
    )


@router.post("/api/studio/scans/telegram-card", dependencies=[Depends(_verify_studio_auth)])
def studio_send_vn_scan_telegram_card() -> Dict[str, Any]:
    """Pushes the interactive On-Demand VN Scan Card to Telegram."""
    from app.services.telegram_buttons import send_vn_scan_card

    msg_id = send_vn_scan_card()
    return {"sent": bool(msg_id), "telegram_message_id": msg_id, "market": "VN", "manual_only": True}


@router.get("/api/studio/reviews", dependencies=[Depends(_verify_studio_auth)])
def studio_list_review_episodes(market: Optional[str] = None) -> Dict[str, Any]:
    """Agent-friendly index of episodes available for inspection and cross-market evaluation."""
    ep_root = _resolve_episodes_root()
    mkt_filter = normalize_market_code(market) if market and market.strip().upper() != "ALL" else None
    reviews: List[Dict[str, Any]] = []
    if ep_root.exists():
        for child in ep_root.iterdir():
            if not child.is_dir() or child.name.startswith((".", "_")):
                continue
            summary = _build_episode_summary(child)
            if summary is None:
                continue
            ep_mkt = normalize_market_code(str(summary.get("market") or ""))
            if mkt_filter and ep_mkt != mkt_filter:
                continue
            run_id = summary["run_id"]
            final_mp4 = child / "10_render" / "final.mp4"
            reviews.append({
                "run_id": run_id,
                "title": summary.get("title"),
                "market": ep_mkt,
                "preset": summary.get("preset"),
                "is_manual_only": is_manual_only_market(ep_mkt),
                "is_preview_only": is_preview_only_market(ep_mkt),
                "episode_dir": str(child.resolve()),
                "review_bundle_url": f"/api/studio/episodes/{run_id}/review-bundle",
                "final_mp4_url": _media_url(run_id, child, final_mp4),
                "has_final_mp4": bool(summary.get("has_final_mp4")),
                "duration_sec": summary.get("duration_sec"),
                "scene_count": summary.get("scene_count"),
                "qc_verdict": summary.get("qc_verdict"),
                "updated_at": summary.get("updated_at"),
            })
    reviews.sort(key=lambda x: str(x.get("updated_at") or ""), reverse=True)
    return {
        "reviews": reviews,
        "count": len(reviews),
        "market_filter": mkt_filter or "ALL",
        "benchmark_targets": list(AUTO_SCHEDULED_MARKETS),
    }


@router.get("/api/studio/episodes/{run_id}/review-bundle", dependencies=[Depends(_verify_studio_auth)])
def studio_episode_review_bundle(run_id: str) -> Dict[str, Any]:
    """Read-only forensic review packet for operators and agents to inspect an episode end-to-end."""
    if not _SAFE_RUN_ID_RE.match(run_id):
        raise HTTPException(status_code=400, detail="Invalid run_id")
    ep_root = _resolve_episodes_root()
    ep_dir = (ep_root / run_id).resolve()
    if not ep_dir.is_relative_to(ep_root) or not ep_dir.is_dir():
        raise HTTPException(status_code=404, detail="Episode not found")

    detail = studio_episode_detail(run_id)
    summary = detail["summary"]
    ep_mkt = normalize_market_code(str(summary.get("market") or ""))

    artifact_specs = [
        ("run_manifest", "run_manifest.json"),
        ("s01_ideation", "s01_ideation/artifact.json"),
        ("s02_research", "s02_research/artifact.json"),
        ("s03_script", "s03_script/artifact.json"),
        ("s04_critic_script", "s04_critic_script/artifact.json"),
        ("papercut_plan", "papercut_plan.json"),
        ("director_plan", "director_plan.json"),
        ("voice_narration", "audio/voice_narration.mp3"),
        ("subtitles_ass", "audio/subtitles.ass"),
        ("transcript_segments", "audio/transcript_segments.json"),
        ("chapters", "10_render/chapters.txt"),
        ("final_mp4", "10_render/final.mp4"),
        ("master_sheet_html", "master_sheets/master_sheet_scenes.html"),
        ("master_sheet_png", "master_sheets/master_sheet_scenes.png"),
        ("s11_qc", "s11_qc/artifact.json"),
    ]
    artifacts: Dict[str, Dict[str, Any]] = {}
    for key, rel in artifact_specs:
        fp = ep_dir / rel
        exists = fp.is_file()
        artifacts[key] = {
            "rel_path": rel,
            "disk_path": str(fp.resolve()) if exists else str(fp),
            "exists": exists,
            "size_bytes": fp.stat().st_size if exists else 0,
            "url": _media_url(run_id, ep_dir, fp) if exists else None,
        }

    return {
        "run_id": run_id,
        "market": ep_mkt,
        "policy": {
            "is_manual_only": is_manual_only_market(ep_mkt),
            "is_preview_only": is_preview_only_market(ep_mkt),
            "auto_youtube_upload": not is_preview_only_market(ep_mkt),
            "cross_channel_promo_enabled": not is_manual_only_market(ep_mkt),
        },
        "episode_dir": str(ep_dir),
        "summary": summary,
        "artifacts": artifacts,
        "script_metrics": {
            "title": detail["script"].get("title"),
            "total_words": detail["script"].get("total_words"),
            "est_duration_s": detail["script"].get("est_duration_s"),
            "beat_count": len(detail["script"].get("beats") or []),
        },
        "subtitles_audit": {
            "font": detail["subtitles"].get("font"),
            "has_karaoke_kf": detail["subtitles"].get("has_karaoke_kf"),
            "cue_count": len(detail["subtitles"].get("cues") or []),
            "audio_duration_sec": detail["subtitles"].get("audio_duration_sec"),
            "timing_source": detail["subtitles"].get("timing_source"),
        },
        "qc": detail["qc"],
        "cross_market_benchmark_targets": list(AUTO_SCHEDULED_MARKETS),
        "evaluation_dimensions": [
            "hook_strength_0_60s",
            "narrative_pacing_and_retention",
            "tts_cadence_and_diacritics_accuracy",
            "subkara_font_and_sync_0ms",
            "visual_style_conformance_and_prop_coupling",
            "audio_loudness_r128_and_sfx_balance",
        ],
    }
