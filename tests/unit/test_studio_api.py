#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/unit/test_studio_api.py — FastAPI Studio Workbench Integration Tests (Zero-Mock)."""

from __future__ import annotations

import json
import os
from pathlib import Path

from fastapi.testclient import TestClient

from app.main import app


def _seed_real_episode_dir(root: Path, run_id: str = "KR_EP9001_studio_probe") -> Path:
    ep_dir = root / run_id
    (ep_dir / "s03_script").mkdir(parents=True, exist_ok=True)
    (ep_dir / "s11_qc").mkdir(parents=True, exist_ok=True)
    (ep_dir / "audio").mkdir(parents=True, exist_ok=True)
    (ep_dir / "composite_seeds").mkdir(parents=True, exist_ok=True)
    (ep_dir / "10_render").mkdir(parents=True, exist_ok=True)

    (ep_dir / "run_manifest.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "market": "KR",
                "preset": "papercut_stopmotion",
                "updated_at": "2026-12-08T01:00:00",
                "stages": {
                    "s01_ideation": {"status": "done"},
                    "s03_script": {"status": "done"},
                    "s10_render": {"status": "done"},
                    "s11_qc": {"status": "done"},
                },
            }
        ),
        encoding="utf-8",
    )
    (ep_dir / "s03_script" / "artifact.json").write_text(
        json.dumps(
            {
                "stage": "s03_script",
                "status": "ok",
                "payload": {
                    "title": "Test Studio Title",
                    "total_words": 950,
                    "est_duration_s": 495.0,
                    "beats": [{"beat_id": "B1_hook", "lines": [{"text": "테스트 첫 문장입니다."}]}],
                },
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (ep_dir / "papercut_plan.json").write_text(
        json.dumps(
            {
                "run_id": run_id,
                "market": "KR",
                "title": "Test Studio Title",
                "duration": 495.0,
                "scenes": [
                    {
                        "idx": 0,
                        "scene_id": "SCENE_01",
                        "beat": 1,
                        "start": 0.0,
                        "end": 4.8,
                        "duration_sec": 4.8,
                        "narration": "테스트 첫 문장입니다.",
                        "hero_object": "paper press",
                        "choreography_mode": "layered_reveal_cascade",
                    }
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (ep_dir / "audio" / "subtitles.ass").write_text(
        "[Script Info]\nTitle: Test\n\n[V4+ Styles]\n"
        "Style: Default,Noto Sans CJK KR,62,&H0046D9FF,&H00EAF1F4,&H00121418,&H960C0E12,-1,0,0,0,100,100,0,0,1,4,2,2,80,80,72,1\n\n"
        "[Events]\nDialogue: 0,0:00:00.00,0:00:02.40,Default,,0,0,0,,{\\kf60}테스트 {\\kf80}문장\n",
        encoding="utf-8",
    )
    (ep_dir / "composite_seeds" / "composite_scene_01.png").write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 64)
    (ep_dir / "10_render" / "final.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 2048)
    (ep_dir / "10_render" / "chapters.txt").write_text("00:00 - Intro\n00:15 - Mechanism\n", encoding="utf-8")
    (ep_dir / "s11_qc" / "artifact.json").write_text(
        json.dumps({"stage": "s11_qc", "status": "ok", "payload": {"verdict": "PASS", "mean_motion": 4.8}}),
        encoding="utf-8",
    )
    return ep_dir


def test_studio_ui_and_real_episode_endpoints(tmp_path: Path) -> None:
    """Verifies /studio HTML, overview presets/fleet, episode detail, media & traversal defense."""
    _seed_real_episode_dir(tmp_path)
    prev_dir = os.environ.get("VF_EPISODES_DIR")
    prev_tok = os.environ.get("VF_API_TOKEN")
    os.environ["VF_EPISODES_DIR"] = str(tmp_path)
    os.environ["VF_API_TOKEN"] = "studio_secret_probe_token"
    os.environ["VF_ALLOW_UNAUTH_LOOPBACK"] = "1"
    try:
        client = TestClient(app)

        r_html = client.get("/studio")
        assert r_html.status_code == 200
        assert "AI Video Factory Studio" in r_html.text

        r_css = client.get("/studio/assets/studio.css")
        assert r_css.status_code == 200

        # Remote requests carrying X-Forwarded-For must fail closed without token
        r_remote_unauth = client.get(
            "/api/studio/overview",
            headers={"X-Forwarded-For": "203.0.113.9"},
        )
        assert r_remote_unauth.status_code == 401

        r_remote_auth = client.get(
            "/api/studio/overview",
            headers={
                "X-Forwarded-For": "203.0.113.9",
                "Authorization": "Bearer studio_secret_probe_token",
            },
        )
        assert r_remote_auth.status_code == 200
        ov = r_remote_auth.json()
        assert ov["flow_fleet"]["output_mode"] == "x1"
        assert ov["flow_fleet"]["active_count"] == 5

        r_eps = client.get("/api/studio/episodes")
        assert r_eps.status_code == 200
        eps = r_eps.json()["episodes"]
        assert len(eps) == 1
        assert eps[0]["run_id"] == "KR_EP9001_studio_probe"
        assert eps[0]["has_final_mp4"] is True

        r_det = client.get("/api/studio/episodes/KR_EP9001_studio_probe")
        assert r_det.status_code == 200
        det = r_det.json()
        assert len(det["scenes"]) == 1
        assert det["scenes"][0]["image_url"].endswith("composite_scene_01.png")
        assert det["subtitles"]["has_karaoke_kf"] is True
        assert det["render"]["chapters"][1]["title"] == "Mechanism"
        assert det["qc"]["verdict"] == "PASS"

        r_media = client.get("/api/studio/episodes/KR_EP9001_studio_probe/media/10_render/chapters.txt")
        assert r_media.status_code == 200
        assert "Mechanism" in r_media.text

        # Block path traversal and disallowed extension
        r_trav = client.get("/api/studio/episodes/KR_EP9001_studio_probe/media/..%2Frun_manifest.json")
        assert r_trav.status_code in (403, 404)

        r_gate = client.post(
            "/api/studio/episodes/KR_EP9001_studio_probe/gates/HG3",
            json={"action": "approve", "note": "Looks great", "resume": False},
        )
        assert r_gate.status_code == 200
        assert (tmp_path / "KR_EP9001_studio_probe" / "studio_gates.json").is_file()

        r_lin = client.get("/api/studio/episodes/KR_EP9001_studio_probe/lineage")
        assert r_lin.status_code == 200
        lin = r_lin.json()
        assert len(lin["lineage"]) >= 10
        s07_node = next(n for n in lin["lineage"] if n["stage"] == "s07_image_gen")
        assert s07_node["outputs"][0]["count"] == 1
        assert lin["human_gates"][2]["source"] == "web_studio"
    finally:
        if prev_dir is None:
            os.environ.pop("VF_EPISODES_DIR", None)
        else:
            os.environ["VF_EPISODES_DIR"] = prev_dir
        if prev_tok is None:
            os.environ.pop("VF_API_TOKEN", None)
        else:
            os.environ["VF_API_TOKEN"] = prev_tok


def test_telegram_hg_sync_and_flow_rotation_tracker(tmp_path: Path) -> None:
    """Verifies Telegram hg_ok/hg_no callback syncs to studio_gates.json & Playwright rotation logs cleanly."""
    from app.services.flow_progress_tracker import (
        finish_flow_stage_progress,
        init_flow_stage_progress,
        read_or_reconcile_flow_progress,
        update_flow_account_event,
    )
    from app.services.human_gate_sync import load_gate_state
    from app.services.telegram_actions import dispatch

    ep_dir = _seed_real_episode_dir(tmp_path, run_id="KR_EP9002_sync_probe")
    prev_dir = os.environ.get("VF_EPISODES_DIR")
    os.environ["VF_EPISODES_DIR"] = str(tmp_path)
    try:
        reply, is_err = dispatch("hg_ok", "HG2:KR_EP9002_sync_probe")
        assert is_err is False
        assert "HG2" in reply
        state = load_gate_state(ep_dir)
        assert state["gates"]["HG2"]["action"] == "approve"
        assert state["gates"]["HG2"]["source"] == "telegram"

        init_flow_stage_progress(
            ep_dir,
            stage="s08_video_gen",
            engine="Omni 1.2 Flash",
            fleet_order=["acc_08", "acc_04"],
            total_items=3,
        )
        update_flow_account_event(
            ep_dir, "s08_video_gen", "acc_08", "item_saved",
            scene_id="SCENE_01", x1_verified=True, completed_delta=1, detail="Saved clip_scene_01.mp4",
        )
        update_flow_account_event(
            ep_dir, "s08_video_gen", "acc_08", "quota_exhausted",
            scene_id="SCENE_02", detail="Rotating to acc_04",
        )
        update_flow_account_event(
            ep_dir, "s08_video_gen", "acc_04", "item_saved",
            scene_id="SCENE_02", x1_verified=True, completed_delta=1, detail="Saved clip_scene_02.mp4",
        )
        finish_flow_stage_progress(ep_dir, stage="s08_video_gen", status="done", completed_count=3, total_count=3)

        fp = read_or_reconcile_flow_progress(ep_dir)["stages"]["s08_video_gen"]
        assert fp["status"] == "done"
        assert fp["accounts"]["acc_08"]["status"] == "quota_exhausted"
        assert fp["accounts"]["acc_04"]["completed_count"] == 1
        assert fp["accounts"]["acc_04"]["x1_verified"] is True
    finally:
        if prev_dir is None:
            os.environ.pop("VF_EPISODES_DIR", None)
        else:
            os.environ["VF_EPISODES_DIR"] = prev_dir


def test_studio_vn_manual_scan_and_agent_review_bundle(tmp_path: Path) -> None:
    """Verifies market_policies, ?market=VN filtering, review-bundle, and POST /api/studio/scans auth."""
    from unittest.mock import patch

    _seed_real_episode_dir(tmp_path, run_id="KR_EP9010_main_probe")
    vn_dir = _seed_real_episode_dir(tmp_path, run_id="VN_EP9011_vn_preview_probe")
    manifest = json.loads((vn_dir / "run_manifest.json").read_text(encoding="utf-8"))
    manifest["market"] = "VN"
    (vn_dir / "run_manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    pc = json.loads((vn_dir / "papercut_plan.json").read_text(encoding="utf-8"))
    pc["market"] = "VN"
    (vn_dir / "papercut_plan.json").write_text(json.dumps(pc, ensure_ascii=False), encoding="utf-8")

    prev_dir = os.environ.get("VF_EPISODES_DIR")
    prev_tok = os.environ.get("VF_API_TOKEN")
    os.environ["VF_EPISODES_DIR"] = str(tmp_path)
    os.environ["VF_API_TOKEN"] = "studio_secret_probe_token"
    os.environ["VF_ALLOW_UNAUTH_LOOPBACK"] = "1"
    try:
        client = TestClient(app)

        ov = client.get("/api/studio/overview").json()
        assert ov["market_policies"]["manual_only"] == ["VN"]
        assert ov["market_policies"]["preview_only_no_upload"] == ["VN"]
        assert set(ov["market_policies"]["auto_scheduled"]) == {"EN", "KR", "JP"}

        eps_vn = client.get("/api/studio/episodes?market=VN").json()
        assert eps_vn["count"] == 1
        assert eps_vn["episodes"][0]["run_id"] == "VN_EP9011_vn_preview_probe"
        assert eps_vn["episodes"][0]["is_manual_only"] is True
        assert eps_vn["episodes"][0]["is_preview_only"] is True

        revs = client.get("/api/studio/reviews?market=VN").json()
        assert revs["count"] == 1
        assert revs["reviews"][0]["review_bundle_url"] == "/api/studio/episodes/VN_EP9011_vn_preview_probe/review-bundle"

        bundle = client.get("/api/studio/episodes/VN_EP9011_vn_preview_probe/review-bundle").json()
        assert bundle["market"] == "VN"
        assert bundle["policy"]["is_preview_only"] is True
        assert bundle["policy"]["auto_youtube_upload"] is False
        assert bundle["policy"]["cross_channel_promo_enabled"] is False
        assert bundle["artifacts"]["final_mp4"]["exists"] is True
        assert bundle["cross_market_benchmark_targets"] == ["EN", "KR", "JP"]

        # Remote unauthenticated POST /api/studio/scans must fail closed
        r_unauth = client.post(
            "/api/studio/scans",
            headers={"X-Forwarded-For": "203.0.113.9"},
            json={"market": "VN", "mode": "discover"},
        )
        assert r_unauth.status_code == 401

        with patch("app.routes.studio._launch_pipeline_job") as mock_launch:
            mock_launch.return_value = {"job_id": "job_vn_probe", "run_id": "SCAN_VN_DISCOVER", "status": "running"}
            r_scan = client.post(
                "/api/studio/scans",
                json={"market": "VN", "mode": "discover", "preset": "papercut_stopmotion", "dry_run": True},
            )
            assert r_scan.status_code == 200
            cmd = mock_launch.call_args.kwargs["cmd"]
            assert "--market" in cmd and "VN" in cmd
            assert "--no-produce" in cmd
            assert "--dry-run" in cmd
    finally:
        if prev_dir is None:
            os.environ.pop("VF_EPISODES_DIR", None)
        else:
            os.environ["VF_EPISODES_DIR"] = prev_dir
        if prev_tok is None:
            os.environ.pop("VF_API_TOKEN", None)
        else:
            os.environ["VF_API_TOKEN"] = prev_tok
