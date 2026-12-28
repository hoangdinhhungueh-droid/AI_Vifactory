#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/unit/test_vn_market_support.py — Comprehensive VN On-Demand Market Support Tests."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

from app.services import (
    competitor_recon_b15,
    daily_market_lock,
    editorial_briefing_generator,
    hhtech_reasoner,
    jurisdiction_router,
    prompt_forge,
    seo_package_forge,
    story_engine_b2,
    telegram_actions,
    telegram_buttons,
    text_metrics,
    trend_engine_b1,
    trend_free_signals,
    trend_gate_ai,
    trend_signals,
    trend_verify,
    virality_score,
)
from app.s1_score import CPM_WEIGHT
from stages import s05_director_plan, s09_voice_tts


def test_b1_and_b15_vn_discovery_configs():
    assert "VN" in trend_engine_b1.MARKET_CONFIG
    vn_cfg = trend_engine_b1.MARKET_CONFIG["VN"]
    assert vn_cfg["geos"] == ["VN"]
    assert vn_cfg["hl"] == "vi"
    assert vn_cfg["gl"] == "VN"
    assert len(vn_cfg["intent_modifiers"]) >= 4

    assert trend_engine_b1._norm_b1_market("vi") == "VN"
    assert trend_engine_b1._norm_b1_market("vietnam") == "VN"
    assert daily_market_lock._validate_market("vi") == "VN"
    assert daily_market_lock._validate_market("Vietnam") == "VN"

    assert competitor_recon_b15.MARKET_LOCALE["vn"]["regionCode"] == "VN"
    assert competitor_recon_b15.MARKET_LOCALE["vn"]["relevanceLanguage"] == "vi"
    assert competitor_recon_b15.market_of("VN_EP0001_test") == "vn"
    assert competitor_recon_b15.market_of("VI_EP0001_test") == "vn"

    assert trend_gate_ai.SERP_GEO["VN"] == "VN"
    assert trend_gate_ai.AC_HL_GL["VN"] == ("vi", "VN")
    assert "VN" in trend_gate_ai.AUTOCOMPLETE_SEEDS_BY_MARKET
    assert "VN" not in trend_gate_ai.DEFAULT_MARKETS  # Never auto-run

    assert virality_score.LOCALE["VN"] == ("vi", "VN")
    assert virality_score.WIKI_LANG["VN"] == "vi"
    assert "VN" in virality_score.SEED_TITLES_LOCAL
    assert trend_signals.GEO_MAP["VN"] == "VN"
    assert trend_verify.GEO["VN"] == "VN"
    assert "VN" in CPM_WEIGHT


def test_story_engine_locale_and_metrics_for_vn():
    assert story_engine_b2.is_valid_market_text("Vụ án gian lận trái phiếu 2026", "VN") is True
    assert story_engine_b2.is_valid_market_text("Tiếng Việt có dấu", "EN") is False
    assert story_engine_b2.is_valid_market_text("Tiếng Việt có dấu", "JP") is False
    assert story_engine_b2.is_valid_market_text("韓国語テスト", "VN") is False

    assert text_metrics.detect_language("Báo cáo kiểm toán 2026", "VN") == "VN"
    assert text_metrics.detect_language("Báo cáo kiểm toán 2026", "VI") == "VN"
    sample_words = " ".join(["từ"] * 375)
    assert text_metrics.estimate_narration_seconds(sample_words, market="VN") == 100.0
    assert text_metrics.get_unit_name("VN", sample_words) == "words"


def test_tts_prompt_jurisdiction_editorial_seo_for_vn():
    assert s09_voice_tts._resolve_lang("VN") == "vi"
    font = s09_voice_tts._resolve_ass_font("VN")
    assert font in ("Arial", "Noto Sans")

    pf = prompt_forge.resolve_market_profile("VN")
    assert pf["market_code"] == "VN"
    assert "Vietnamese" in pf["fg_anchor"]

    redacted = s05_director_plan.resolve_market_redacted_terms("VN")
    assert "MẬT" in redacted

    jur = jurisdiction_router.resolve_jurisdiction("Cảng Cát Lái TP.HCM", market="VN")
    assert jur.market == "VN"
    assert jur.customs_authority and "Hồ Chí Minh" in jur.customs_authority

    assert editorial_briefing_generator.extract_market_from_episode_id("VN_EP0001_demo") == "VN"
    assert editorial_briefing_generator.extract_market_from_episode_id("VI_EP0001_demo") == "VN"
    assert "VN" in editorial_briefing_generator.LOCALIZED_OVERLAY_THEMES
    assert editorial_briefing_generator.get_stamp_measurement_map("VN")["VIOLATION"] == "SAI PHẠM QUY ĐỊNH"

    chapters = seo_package_forge._build_dynamic_chapters(
        title="Vụ án trái phiếu", market="VN", target_keyword="trái phiếu doanh nghiệp", total_duration_s=600.0
    )
    assert len(chapters) == 5
    assert "Ngòi nổ" in chapters[0]
    cleaned = seo_package_forge.sanitize_chapter_label("Khởi tố vụ án sai phạm", market_code="VN")
    assert "thanh tra xác minh" in cleaned.lower()


def test_vn_blocks_auto_youtube_upload(tmp_path: Path):
    import importlib
    import pytest

    pytest.importorskip("googleapiclient", reason="googleapiclient installed on VPS runtime")
    youtube_upload = importlib.import_module("app.services.youtube_upload")
    youtube_upload_market_ext = importlib.import_module("app.services.youtube_upload_market_ext")

    ep_dir = tmp_path / "VN_EP0001_preview_test"
    ep_dir.mkdir(parents=True)
    (ep_dir / "youtube_upload_payload.json").write_text(
        json.dumps({"title": "Preview VN", "market": "VN", "export": {"target_file": "final.mp4"}}),
        encoding="utf-8",
    )
    (ep_dir / "final.mp4").write_bytes(b"\x00" * 64)

    prev = os.environ.pop("VF_ALLOW_VN_YOUTUBE_UPLOAD", None)
    try:
        res1 = youtube_upload.upload_from_payload(str(ep_dir))
        assert res1["upload_blocked"] is True
        assert res1["reason"] == "vn_preview_only_no_auto_upload"

        res2 = youtube_upload_market_ext.upload_from_payload_market("VN", str(ep_dir))
        assert res2["upload_blocked"] is True
        assert res2["reason"] == "vn_preview_only_no_auto_upload"
    finally:
        if prev is not None:
            os.environ["VF_ALLOW_VN_YOUTUBE_UPLOAD"] = prev


def test_telegram_vn_scan_card_and_list_dispatch(tmp_path: Path):
    captured = {}

    def _fake_broadcast(text, buttons=None, **kwargs):
        captured["text"] = text
        captured["buttons"] = buttons
        return 777

    with patch.object(telegram_buttons, "send_telegram_broadcast", side_effect=_fake_broadcast):
        msg_id = telegram_buttons.send_vn_scan_card()
    assert msg_id == 777
    assert "QUÉT THỦ CÔNG THỊ TRƯỜNG VN" in captured["text"]
    cb_data = [b[1] for row in captured["buttons"] for b in row if len(b) >= 2 and b[1]]
    assert "scan_vn:discover" in cb_data
    assert "scan_vn:produce" in cb_data
    assert "scan_vn:list" in cb_data

    # Test real disk summary for scan_vn:list
    vn_ep = tmp_path / "VN_EP0007_bank_probe"
    (vn_ep / "10_render").mkdir(parents=True)
    (vn_ep / "run_manifest.json").write_text(
        json.dumps({"run_id": "VN_EP0007_bank_probe", "market": "VN", "stages": {"s01_ideation": {"status": "done"}}}),
        encoding="utf-8",
    )
    (vn_ep / "10_render" / "final.mp4").write_bytes(b"\x00" * 128)
    prev_dir = os.environ.get("VF_EPISODES_DIR")
    os.environ["VF_EPISODES_DIR"] = str(tmp_path)
    try:
        reply, is_err = telegram_actions.dispatch("scan_vn", "list")
        assert is_err is False
        assert "VN_EP0007_bank_probe" in reply
        assert "MP4 OK" in reply
    finally:
        if prev_dir is None:
            os.environ.pop("VF_EPISODES_DIR", None)
        else:
            os.environ["VF_EPISODES_DIR"] = prev_dir


def test_hhtech_reasoner_wiki_lang_and_free_signals_vn():
    assert trend_free_signals.gtrends_discover_trending_searches is not None
    # Verify market normalization inside helper without hitting network
    with patch("app.services.hhtech_reasoner.urllib.request.urlopen") as mock_open:
        mock_open.side_effect = RuntimeError("offline_check")
        assert hhtech_reasoner._fetch_native_wiki_extract("Ngân hàng", "VN") == ""
        req_arg = mock_open.call_args[0][0]
        assert "https://vi.wikipedia.org/api/rest_v1/page/summary/" in req_arg.full_url
