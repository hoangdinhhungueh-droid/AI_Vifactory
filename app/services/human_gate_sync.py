#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""app/services/human_gate_sync.py — Canonical Human Gate Sync (Web Studio <-> Telegram Bot).

Single source of truth for Human Gates (HG1, HG2, HG3, HG5) persisted atomically at
`<ep_dir>/studio_gates.json`. Synchronizes decisions between AI Video Factory Studio
and Telegram inline keyboards cleanly without violating Rule 118 or Rule 123.
"""

from __future__ import annotations

import datetime
import html
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("app.services.human_gate_sync")

DEFAULT_STUDIO_URL = "https://studio.vifactory.com/studio"
VALID_GATE_IDS = ("HG1", "HG2", "HG3", "HG5")


def _atomic_write_json(path: Path, data: Dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp.{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def load_gate_state(ep_dir: Path) -> Dict[str, Any]:
    """Loads `<ep_dir>/studio_gates.json` safely."""
    gates_path = Path(ep_dir) / "studio_gates.json"
    if not gates_path.is_file():
        return {"run_id": Path(ep_dir).name, "gates": {}, "history": []}
    try:
        doc = json.loads(gates_path.read_text(encoding="utf-8"))
        if isinstance(doc, dict):
            doc.setdefault("run_id", Path(ep_dir).name)
            doc.setdefault("gates", {})
            doc.setdefault("history", [])
            return doc
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("[human_gate_sync] Failed reading %s: %s", gates_path, exc)
    return {"run_id": Path(ep_dir).name, "gates": {}, "history": []}


def record_gate_decision(
    ep_dir: Path,
    gate_id: str,
    action: str,
    source: str,
    note: str = "",
    actor: str = "",
    telegram_message_id: Optional[int] = None,
) -> Dict[str, Any]:
    """Records a Human Gate decision atomically and appends an audit history event."""
    g_key = str(gate_id or "").strip().upper()
    if g_key not in VALID_GATE_IDS:
        raise ValueError(f"Unsupported gate_id '{gate_id}'; expected one of {VALID_GATE_IDS}")
    act = str(action or "").strip().lower()
    if act not in ("approve", "reject"):
        raise ValueError(f"Unsupported gate action '{action}'; expected 'approve' or 'reject'")

    ep_path = Path(ep_dir)
    doc = load_gate_state(ep_path)
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    entry: Dict[str, Any] = {
        "action": act,
        "source": str(source or "web_studio").strip(),
        "actor": str(actor or source or "operator").strip(),
        "note": str(note or "").strip(),
        "telegram_message_id": telegram_message_id,
        "updated_at": now_iso,
    }
    doc.setdefault("gates", {})[g_key] = entry
    hist: List[Dict[str, Any]] = list(doc.get("history") or [])
    hist.append({"gate_id": g_key, **entry})
    doc["history"] = hist[-50:]
    _atomic_write_json(ep_path / "studio_gates.json", doc)
    return doc


def notify_telegram_gate_decision(
    run_id: str,
    gate_id: str,
    action: str,
    source: str,
    note: str = "",
    studio_url: str = DEFAULT_STUDIO_URL,
) -> Optional[int]:
    """Broadcasts a clean sync notification to Telegram when Telegram is configured/enabled."""
    try:
        from app.services import telegram_buttons as tb
    except ImportError:
        return None
    if not tb.is_enabled():
        return None

    icon = "✅" if action == "approve" else "❌"
    verb = "ĐÃ DUYỆT" if action == "approve" else "ĐÃ TỪ CHỐI"
    src_label = "Web Studio" if source == "web_studio" else ("Telegram" if source == "telegram" else source)
    lines = [
        f"{icon} <b>[SYNC {html.escape(gate_id)}] {verb} TRÊN {html.escape(src_label.upper())}</b>",
        f"🆔 <b>Tập:</b> <code>{html.escape(run_id)}</code>",
    ]
    if note:
        lines.append(f"📝 <b>Ghi chú:</b> {html.escape(note)}")
    lines.append(f"🔗 <b>Studio:</b> <a href=\"{html.escape(studio_url)}\">{html.escape(studio_url)}</a>")
    return tb.send_telegram_broadcast("\n".join(lines))


def send_gate_card_to_telegram(
    ep_dir: Path,
    run_id: str,
    gate_id: str,
    studio_url: str = DEFAULT_STUDIO_URL,
) -> Optional[int]:
    """Sends an interactive Human Gate review card to Telegram backed by real disk metrics."""
    try:
        from app.services import telegram_buttons as tb
    except ImportError:
        return None
    if not tb.is_enabled():
        return None

    ep_path = Path(ep_dir)
    g_key = str(gate_id or "").strip().upper()
    s3_file = ep_path / "s03_script" / "artifact.json"
    pc_file = ep_path / "papercut_plan.json"
    title = run_id
    stats_line = ""

    if s3_file.is_file():
        try:
            s3_p = json.loads(s3_file.read_text(encoding="utf-8")).get("payload") or {}
            title = str(s3_p.get("title") or title)
            if s3_p.get("total_words"):
                stats_line = f"{s3_p['total_words']} units · {s3_p.get('est_duration_s', '--')}s"
        except (OSError, json.JSONDecodeError) as exc:
            logger.debug("[human_gate_sync] Ignoring unreadable s03 artifact %s: %s", s3_file, exc)

    if pc_file.is_file():
        try:
            pc = json.loads(pc_file.read_text(encoding="utf-8"))
            title = str(pc.get("title") or title)
            scenes_n = len(pc.get("scenes") or [])
            dur_s = pc.get("duration")
            if scenes_n:
                stats_line = f"{scenes_n} phân cảnh · {dur_s or '--'}s"
        except (OSError, json.JSONDecodeError) as exc:
            logger.debug("[human_gate_sync] Ignoring unreadable papercut_plan %s: %s", pc_file, exc)

    seeds_dir = ep_path / "composite_seeds"
    png_count = len(list(seeds_dir.glob("composite_*.png"))) if seeds_dir.is_dir() else 0

    lines = [
        f"🚦 <b>[HUMAN GATE {html.escape(g_key)}] YÊU CẦU DUYỆT TỪ STUDIO</b>",
        f"🆔 <b>Run ID:</b> <code>{html.escape(run_id)}</code>",
        f"🎬 <b>Tiêu đề:</b> {html.escape(title)}",
    ]
    if stats_line:
        lines.append(f"📊 <b>Quy mô:</b> {html.escape(stats_line)}")
    if png_count:
        lines.append(f"🖼️ <b>Ảnh seed sẵn sàng:</b> {png_count} PNG")

    rows = [
        [
            (f"✅ Duyệt {g_key} & Chạy Tiếp", f"hg_ok:{g_key}:{run_id}"),
            (f"❌ Từ Chối {g_key}", f"hg_no:{g_key}:{run_id}"),
        ],
        [("🌐 Mở Web Studio", None, studio_url)],
    ]
    return tb.send_telegram_with_buttons("\n".join(lines), buttons=rows)
