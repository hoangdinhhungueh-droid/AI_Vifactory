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
    finally:
        if prev_dir is None:
            os.environ.pop("VF_EPISODES_DIR", None)
        else:
            os.environ["VF_EPISODES_DIR"] = prev_dir
        if prev_tok is None:
            os.environ.pop("VF_API_TOKEN", None)
        else:
            os.environ["VF_API_TOKEN"] = prev_tok
