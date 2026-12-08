#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""app/services/flow_progress_tracker.py — Live Playwright 5-Acc x1 Rotation Telemetry.

Tracks real execution state for S07 (Nano Banana 2.1 x1) and S08 (Omni 1.2 Flash x1)
in `<ep_dir>/flow_progress.json`, and reconciles authentic disk artifacts cleanly
(Rule 118, Rule 125).
"""

from __future__ import annotations

import datetime
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import CANONICAL_DISABLED_FLOW_ACCOUNTS, CANONICAL_FLOW_PRIORITY_ORDER

logger = logging.getLogger("app.services.flow_progress_tracker")


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _load_doc(ep_dir: Path) -> Dict[str, Any]:
    fp = Path(ep_dir) / "flow_progress.json"
    if fp.is_file():
        try:
            doc = json.loads(fp.read_text(encoding="utf-8"))
            if isinstance(doc, dict):
                doc.setdefault("run_id", Path(ep_dir).name)
                doc.setdefault("stages", {})
                return doc
        except (OSError, json.JSONDecodeError) as exc:
            logger.debug("[flow_progress_tracker] Ignoring unreadable progress file %s: %s", fp, exc)
    return {"run_id": Path(ep_dir).name, "stages": {}}


def init_flow_stage_progress(
    ep_dir: Path,
    stage: str,
    engine: str,
    fleet_order: List[str],
    total_items: int,
) -> Dict[str, Any]:
    """Initializes or resets live Playwright fleet rotation progress for S07 or S08."""
    ep_path = Path(ep_dir)
    doc = _load_doc(ep_path)
    accounts: Dict[str, Any] = {}
    for acc in fleet_order:
        accounts[acc] = {
            "account_id": acc,
            "status": "queued",
            "x1_verified": False,
            "completed_count": 0,
            "current_scene_id": None,
            "last_event": "Queued in rotation",
            "updated_at": _now_iso(),
        }

    doc["stages"][stage] = {
        "stage": stage,
        "engine": engine,
        "output_quota": "x1",
        "status": "running",
        "total_items": int(total_items),
        "completed_items": 0,
        "active_account": fleet_order[0] if fleet_order else None,
        "current_scene_id": None,
        "fleet_order": list(fleet_order),
        "disabled_accounts": dict(CANONICAL_DISABLED_FLOW_ACCOUNTS),
        "accounts": accounts,
        "recent_events": [
            {
                "ts": _now_iso(),
                "account_id": fleet_order[0] if fleet_order else None,
                "event": "stage_started",
                "detail": f"Khởi động vòng xoay {len(fleet_order)} tài khoản ({engine}, x1) cho {total_items} mục.",
            }
        ],
        "started_at": _now_iso(),
        "updated_at": _now_iso(),
        "finished_at": None,
    }
    _atomic_write_json(ep_path / "flow_progress.json", doc)
    return doc["stages"][stage]


def update_flow_account_event(
    ep_dir: Path,
    stage: str,
    account_id: str,
    event_type: str,
    scene_id: Optional[str] = None,
    x1_verified: Optional[bool] = None,
    detail: str = "",
    completed_delta: int = 0,
    completed_items: Optional[int] = None,
) -> None:
    """Appends an incremental account or item event during Playwright execution."""
    ep_path = Path(ep_dir)
    doc = _load_doc(ep_path)
    st = doc.get("stages", {}).get(stage)
    if not isinstance(st, dict):
        return

    now = _now_iso()
    accs = st.setdefault("accounts", {})
    acc_entry = accs.setdefault(
        account_id,
        {
            "account_id": account_id,
            "status": "active",
            "x1_verified": False,
            "completed_count": 0,
            "current_scene_id": None,
            "last_event": "",
            "updated_at": now,
        },
    )

    if event_type in ("account_started", "x1_verified", "item_generating", "item_saved"):
        st["active_account"] = account_id
        acc_entry["status"] = "active"
    elif event_type == "quota_exhausted":
        acc_entry["status"] = "quota_exhausted"
    elif event_type in ("not_logged_in", "offline"):
        acc_entry["status"] = "offline"
    elif event_type == "consecutive_failures":
        acc_entry["status"] = "failed_limit"
    elif event_type == "account_done":
        acc_entry["status"] = "done"

    if x1_verified is not None:
        acc_entry["x1_verified"] = bool(x1_verified)
    if scene_id:
        acc_entry["current_scene_id"] = scene_id
        st["current_scene_id"] = scene_id
    if completed_delta:
        acc_entry["completed_count"] = int(acc_entry.get("completed_count") or 0) + int(completed_delta)
        st["completed_items"] = int(st.get("completed_items") or 0) + int(completed_delta)
    if completed_items is not None:
        st["completed_items"] = int(completed_items)
    if detail:
        acc_entry["last_event"] = detail
    acc_entry["updated_at"] = now
    st["updated_at"] = now

    events: List[Dict[str, Any]] = list(st.get("recent_events") or [])
    events.append({
        "ts": now,
        "account_id": account_id,
        "scene_id": scene_id,
        "event": event_type,
        "detail": detail or event_type,
    })
    st["recent_events"] = events[-25:]
    _atomic_write_json(ep_path / "flow_progress.json", doc)


def finish_flow_stage_progress(
    ep_dir: Path,
    stage: str,
    status: str,
    completed_count: int,
    total_count: int,
    detail: str = "",
) -> None:
    """Marks S07 or S08 rotation finished on disk."""
    ep_path = Path(ep_dir)
    doc = _load_doc(ep_path)
    st = doc.get("stages", {}).get(stage)
    if not isinstance(st, dict):
        return
    now = _now_iso()
    st["status"] = status
    st["completed_items"] = int(completed_count)
    st["total_items"] = int(total_count)
    st["finished_at"] = now
    st["updated_at"] = now
    for acc in (st.get("accounts") or {}).values():
        if acc.get("status") == "active":
            acc["status"] = "done"
    if detail:
        events: List[Dict[str, Any]] = list(st.get("recent_events") or [])
        events.append({"ts": now, "account_id": st.get("active_account"), "event": f"stage_{status}", "detail": detail})
        st["recent_events"] = events[-25:]
    _atomic_write_json(ep_path / "flow_progress.json", doc)


def read_or_reconcile_flow_progress(ep_dir: Path) -> Dict[str, Any]:
    """Returns real Flow Playwright progress combining `flow_progress.json` & verified files on disk."""
    ep_path = Path(ep_dir)
    doc = _load_doc(ep_path)
    stages = doc.setdefault("stages", {})

    plan_file = ep_path / "papercut_plan.json"
    if not plan_file.is_file():
        plan_file = ep_path / "director_plan.json"
    planned_total = 0
    if plan_file.is_file():
        try:
            planned_total = len((json.loads(plan_file.read_text(encoding="utf-8"))).get("scenes") or [])
        except (OSError, json.JSONDecodeError):
            planned_total = 0

    seeds_dir = ep_path / "composite_seeds"
    pngs = sorted(p for p in seeds_dir.glob("composite_scene_*.png") if p.is_file() and p.stat().st_size > 20480) if seeds_dir.is_dir() else []
    clips_dir = ep_path / "video_clips"
    mp4s = sorted(p for p in clips_dir.glob("clip_scene_*.mp4") if p.is_file() and p.stat().st_size > 200000) if clips_dir.is_dir() else []

    debug_dir = ep_path / "debug_flow"
    verified_x1_accs: set[str] = set()
    if debug_dir.is_dir():
        for vp in debug_dir.glob("settings_drawer_verified_*.png"):
            acc_tag = vp.stem.replace("settings_drawer_verified_", "")
            if acc_tag:
                verified_x1_accs.add(acc_tag)

    fleet = list(CANONICAL_FLOW_PRIORITY_ORDER)

    if "s07_image_gen" not in stages:
        total_s7 = planned_total or len(pngs)
        done_s7 = len(pngs)
        status_s7 = "done" if (total_s7 > 0 and done_s7 >= total_s7) else ("partial" if done_s7 > 0 else "pending")
        accounts_s7 = {
            acc: {
                "account_id": acc,
                "status": "done" if status_s7 == "done" and acc == fleet[0] else ("idle" if status_s7 == "done" else "queued"),
                "x1_verified": acc in verified_x1_accs,
                "completed_count": done_s7 if (acc == fleet[0] and status_s7 != "pending") else 0,
                "current_scene_id": None,
                "last_event": f"{done_s7} PNG xác thực trên đĩa" if (acc == fleet[0] and done_s7 > 0) else "Sẵn sàng xoay vòng",
            }
            for acc in fleet
        }
        stages["s07_image_gen"] = {
            "stage": "s07_image_gen",
            "engine": "Nano Banana 2.1 (Google Flow)",
            "output_quota": "x1",
            "status": status_s7,
            "total_items": total_s7,
            "completed_items": done_s7,
            "active_account": fleet[0] if status_s7 == "done" else None,
            "fleet_order": fleet,
            "disabled_accounts": dict(CANONICAL_DISABLED_FLOW_ACCOUNTS),
            "accounts": accounts_s7,
            "recent_events": [],
        }
    else:
        st7 = stages["s07_image_gen"]
        if len(pngs) > int(st7.get("completed_items") or 0):
            st7["completed_items"] = len(pngs)

    if "s08_video_gen" not in stages:
        manifest_path = ep_path / "flow_video_manifest.json"
        slot_counts: Dict[str, int] = {acc: 0 for acc in fleet}
        total_s8 = planned_total or len(mp4s)
        if manifest_path.is_file():
            try:
                m_doc = json.loads(manifest_path.read_text(encoding="utf-8"))
                clips = m_doc.get("clips") or []
                total_s8 = len(clips) or total_s8
                existing_names = {p.name for p in mp4s}
                for cl in clips:
                    out_n = cl.get("output_filename") or f"clip_{str(cl.get('scene_id', '')).lower()}.mp4"
                    slot = cl.get("account_slot") or cl.get("flow_slot")
                    if out_n in existing_names and slot in slot_counts:
                        slot_counts[slot] += 1
            except (OSError, json.JSONDecodeError) as exc:
                logger.debug("[flow_progress_tracker] Ignoring unreadable manifest %s: %s", manifest_path, exc)
        done_s8 = len(mp4s)
        status_s8 = "done" if (total_s8 > 0 and done_s8 >= total_s8) else ("partial" if done_s8 > 0 else "pending")
        accounts_s8 = {
            acc: {
                "account_id": acc,
                "status": "done" if slot_counts.get(acc, 0) > 0 else "queued",
                "x1_verified": acc in verified_x1_accs or (status_s8 == "done" and slot_counts.get(acc, 0) > 0),
                "completed_count": slot_counts.get(acc, 0),
                "current_scene_id": None,
                "last_event": f"Đã xử lý {slot_counts.get(acc, 0)} clip theo manifest" if slot_counts.get(acc, 0) else "Sẵn sàng xoay vòng",
            }
            for acc in fleet
        }
        stages["s08_video_gen"] = {
            "stage": "s08_video_gen",
            "engine": "Omni 1.2 Flash (Google Flow I2V)",
            "output_quota": "x1",
            "status": status_s8,
            "total_items": total_s8,
            "completed_items": done_s8,
            "active_account": fleet[0] if status_s8 == "done" else None,
            "fleet_order": fleet,
            "disabled_accounts": dict(CANONICAL_DISABLED_FLOW_ACCOUNTS),
            "accounts": accounts_s8,
            "recent_events": [],
        }
    else:
        st8 = stages["s08_video_gen"]
        if len(mp4s) > int(st8.get("completed_items") or 0):
            st8["completed_items"] = len(mp4s)

    return doc
