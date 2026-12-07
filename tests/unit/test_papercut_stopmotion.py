#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/unit/test_papercut_stopmotion.py — Unit tests for 2.5D papercut stop-motion track (FT-401..404)."""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path
from typing import Any, Dict, List

import pytest


def _sample_whisper_segments(total_sec: float = 90.0) -> List[Dict[str, Any]]:
    """Builds measured sentence segments spanning total_sec without external fixtures."""
    sentences = [
        "Markets trembled as bond yields surged past five percent overnight.",
        "Behind closed doors, central bank officials drafted an emergency liquidity plan.",
        "Retail savers lined up outside regional branches before dawn.",
        "A massive paper reserve quietly shrank beneath rising redemption claims.",
        "Regulators insisted the stabilization fund held ample cash buffers.",
        "Weeks later, an internal audit revealed three hidden leverage ratios.",
        "Bond dealers halted quotes across short-term treasury auctions.",
        "Pension portfolios absorbed sudden mark-to-market losses across Seoul.",
        "Emergency committees convened through the weekend to cap systemic contagion.",
        "Each rescue pledge bought only forty-eight hours of calm.",
        "Smaller regional lenders watched interbank funding dry up completely.",
        "Depositors shifted capital into gold bars and dollar money funds.",
        "Parliament demanded unredacted ledgers from the oversight bureau.",
        "The paper shield cracked under real liquidity pressure.",
        "Policy makers faced a stark choice between inflation and default.",
        "Foreign desks pulled capital out of emerging bond ETFs.",
        "Credit spreads widened to levels unseen since the credit crunch.",
        "Fresh treasury bills required steep yield concessions to clear.",
        "Taxpayers ultimately shouldered the cost of deferred losses.",
        "The silent arithmetic of debt finally surfaced in public.",
    ]
    step = total_sec / len(sentences)
    segments: List[Dict[str, Any]] = []
    for idx, sent in enumerate(sentences):
        t0 = round(idx * step, 3)
        t1 = round((idx + 1) * step, 3)
        raw_words = sent.split()
        w_step = (t1 - t0) / max(1, len(raw_words))
        words = [
            {
                "word": w,
                "start": round(t0 + wi * w_step, 3),
                "end": round(t0 + (wi + 1) * w_step, 3),
            }
            for wi, w in enumerate(raw_words)
        ]
        segments.append({"start": t0, "end": t1, "text": sent, "words": words})
    return segments


def test_papercut_preset_loads_with_valid_schema() -> None:
    """Validates papercut_stopmotion.yaml against canonical Preset pydantic schema."""
    from app.services.preset_loader import load_preset

    preset = load_preset("papercut_stopmotion")
    assert preset.name == "papercut_stopmotion"
    assert round(sum(b.share for b in preset.beats), 6) == 1.0
    assert preset.duration_window_s.min < preset.duration_window_s.target < preset.duration_window_s.max
    assert preset.narration.word_budget.min < preset.narration.word_budget.max


def test_papercut_orchestrator_wiring_and_run_context(tmp_path: Path) -> None:
    """Ensures PAPERCUT_STOPMOTION_STAGES includes S07 -> S08 -> S10 -> S11 and RunContext fields."""
    from core.config import RunContext, load_profile
    from core.contracts.stages import StageID
    from core.paths import RunPaths
    from core.run_manifest import RunManifest
    from orchestrator.run_pipeline import PAPERCUT_STOPMOTION_STAGES

    expected_tail = [
        StageID.S9_VOICE_TTS,
        StageID.S5_DIRECTOR_PLAN,
        StageID.S7_IMAGE_GEN,
        StageID.S8_VIDEO_GEN,
        StageID.S10_RENDER,
        StageID.S11_QC,
    ]
    assert PAPERCUT_STOPMOTION_STAGES[-6:] == expected_tail

    cfg = load_profile("prod")
    paths = RunPaths(tmp_path / "test_papercut_ctx")
    manifest = RunManifest.load_or_create(paths, profile="prod")
    ctx = RunContext(
        run_id="test_papercut_ctx",
        paths=paths,
        manifest=manifest,
        config=cfg,
        max_duration_sec=60.0,
        burn_subtitles=False,
    )
    assert ctx.max_duration_sec == 60.0
    assert ctx.burn_subtitles is False


def test_segment_transcript_into_beats_honors_max_duration() -> None:
    """Segments Whisper transcript into forward-only whole-thought beats and honors --max-duration."""
    from app.services.papercut_director import segment_transcript_into_beats

    segs = _sample_whisper_segments(total_sec=90.0)
    beats = segment_transcript_into_beats(segs, max_duration_sec=60.0)

    assert len(beats) >= 13
    assert beats[0]["start"] == 0.0
    assert beats[-1]["end"] <= 64.0
    for idx, beat in enumerate(beats):
        assert beat["idx"] == idx
        assert beat["scene_id"] == f"SCENE_{idx + 1:02d}"
        assert 0.5 < beat["duration_sec"] <= 6.2
        if idx > 0:
            assert beat["start"] >= beats[idx - 1]["end"] - 0.05


def test_direct_papercut_plan_dry_run_and_fail_closed_audit(tmp_path: Path) -> None:
    """Verifies v3 8fps story ensembles, continuity motifs, choreography rotation, and fail-closed audit."""
    from app.services.papercut_director import (
        audit_papercut_plan,
        direct_papercut_stopmotion_plan,
        write_papercut_outputs,
    )

    segs = _sample_whisper_segments(total_sec=75.0)
    audio_path = tmp_path / "voice_narration.mp3"
    audio_path.write_bytes(b"ID3" + b"\x00" * 512)

    plan = direct_papercut_stopmotion_plan(
        run_id="KR_EP9999_papercut_test",
        transcript_segments=segs,
        audio_path=audio_path,
        grounding_claims=[{"metric": "5.2%", "claim_text": "Bond yields climbed rapidly"}],
        market="KR",
        title="Bond Shock",
        max_duration_sec=60.0,
        dry_run=True,
    )
    assert plan["schema_version"] == "papercut_stopmotion.v3"
    assert plan["stopmotion_fps"] == 8
    assert plan["enable_stat_stamps"] is False
    assert plan["audit"]["passed"] is True
    assert plan["total_scenes"] == len(plan["scenes"]) >= 12
    choreos = [sc.get("choreography_mode") for sc in plan["scenes"]]
    assert all(choreos) and all(a != b for a, b in zip(choreos, choreos[1:]))
    for sc in plan["scenes"]:
        assert len(sc.get("back_to_front_layers") or []) >= 3
        assert len(sc.get("primary_subjects") or []) >= 2
        assert 1 <= len(sc.get("supporting_objects") or []) <= 5
        assert sc.get("interaction_logic")
        assert sc.get("continuity_motif")
        assert sc.get("depth_motion")

    written = write_papercut_outputs(tmp_path, plan)
    for key in ("papercut_plan", "bulk_image_prompts", "flow_video_manifest", "director_plan"):
        assert written[key].exists() and written[key].stat().st_size > 100

    dp_json = json.loads(written["director_plan"].read_text(encoding="utf-8"))
    assert dp_json["episode_id"] == "KR_EP9999_papercut_test"
    assert len({sc["camera"] for sc in dp_json["scenes"]}) >= 6

    # Fail-closed rejection when outer wooden desk / typography terms appear in image_prompt
    corrupted = json.loads(json.dumps(plan))
    corrupted["scenes"][0]["image_prompt"] = "Wide wooden desk table with glowing subtitle text overlay"
    corrupted_audit = audit_papercut_plan(corrupted)
    assert corrupted_audit["passed"] is False
    assert corrupted_audit["violations"]


def test_papercut_assembler_renders_1080p_ebur128_and_bounded_chapters(tmp_path: Path) -> None:
    """Runs v3 forward-only 8fps assembly with stepped depth reframe, wipes, doc bed, Foley, and R128."""
    from app.services.papercut_assembler import assemble_papercut_stopmotion_video
    from vox.ffmpeg_utils import get_ffmpeg_binary
    from vox.qa.gates import measure_ebur128_loudness, probe_media_file

    ffmpeg_bin = get_ffmpeg_binary()
    clips_dir = tmp_path / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    clip_paths: List[Path] = []
    for i in range(3):
        clip_p = clips_dir / f"clip_scene_{i + 1:02d}.mp4"
        subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=1920x1080:r=30:d=2.2",
                "-c:v",
                "libx264",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                str(clip_p),
            ],
            capture_output=True,
            check=True,
            timeout=30,
        )
        clip_paths.append(clip_p)

    voice_wav = tmp_path / "voice.wav"
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=6.0",
            "-c:a",
            "pcm_s16le",
            str(voice_wav),
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )

    final_mp4 = tmp_path / "final.mp4"
    chapters_txt = tmp_path / "chapters.txt"
    scenes_meta = [
        {"scene_id": "SCENE_01", "start": 0.0, "end": 2.0, "headline": "Opening Vault", "transition_type": "blink_cut", "depth_motion": "step_zoom_in", "stat_callout": None},
        {"scene_id": "SCENE_02", "start": 2.0, "end": 4.0, "headline": "Redacted Ledger", "transition_type": "whip_left", "depth_motion": "step_drift_right", "stat_callout": None},
        {"scene_id": "SCENE_03", "start": 4.0, "end": 6.0, "headline": "Systemic Crack", "transition_type": "paper_flash", "depth_motion": "locked_hero", "stat_callout": None},
    ]

    result = assemble_papercut_stopmotion_video(
        clip_paths=clip_paths,
        scene_durations=[2.0, 2.0, 2.0],
        voice_path=voice_wav,
        final_output=final_mp4,
        chapters_output=chapters_txt,
        scenes_meta=scenes_meta,
        vignette_strength=0.58,
        blink_frames=2,
        burn_subtitles=False,
        seed=42,
        stopmotion_fps=8,
        enable_stat_stamps=False,
    )

    assert final_mp4.exists() and final_mp4.stat().st_size > 10000
    assert result["duration_in_frames"] > 0
    assert result["stopmotion_fps"] == 8
    assert result["foley_cue_count"] >= 4
    assert len(result["chapters"]) >= 1

    probe = probe_media_file(final_mp4)
    v_stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
    a_stream = next(s for s in probe["streams"] if s["codec_type"] == "audio")
    dur = float(probe["format"]["duration"])
    assert int(v_stream["width"]) == 1920
    assert int(v_stream["height"]) == 1080
    assert v_stream["codec_name"] == "h264"
    assert a_stream["codec_name"] == "aac"
    assert abs(dur - 6.0) <= 0.3

    loudness = measure_ebur128_loudness(final_mp4)
    assert -17.5 <= float(loudness["integrated_lufs"]) <= -14.5
    assert float(loudness["true_peak_dbtp"]) <= -2.0

    ch_lines = [ln.strip() for ln in chapters_txt.read_text(encoding="utf-8").splitlines() if ln.strip()]
    assert ch_lines and ch_lines[0].startswith("00:00")
    for ln in ch_lines:
        ts_part = ln.split(" - ")[0].strip()
        mm, ss = map(int, ts_part.split(":"))
        assert (mm * 60 + ss) < dur


def test_papercut_hg3_thresholds_accept_dramatic_navy_and_reject_dark_cave(tmp_path: Path) -> None:
    """Validates PAPERCUT_HG3_THRESHOLDS passes layered navy+cream contrast and fails dark caves/whiteouts."""
    import numpy as np
    from PIL import Image

    from app.services.hg3_visual_audit import PAPERCUT_HG3_THRESHOLDS, analyze_still_frame

    # 1. High-contrast layered navy cardstock backdrop + bright cream/gold diorama bands (PASS)
    arr = np.full((720, 1280, 3), [30, 51, 74], dtype=np.uint8)
    for y_idx in range(0, 720, 32):
        arr[y_idx:min(720, y_idx + 12), :] = [239, 230, 210]
    arr[180:540, 320:960] = [216, 180, 132]
    arr[250:470, 460:820] = [48, 72, 98]
    arr[310:410, 560:720] = [245, 232, 196]

    diorama_png = tmp_path / "layered_navy.png"
    Image.fromarray(arr, mode="RGB").save(str(diorama_png))
    ok_res = analyze_still_frame(diorama_png, thresholds=PAPERCUT_HG3_THRESHOLDS)
    assert ok_res["passed"] is True, ok_res

    # 1b. Bright studio gallery cardstock with layered paper texture lines & charcoal centerpiece (PASS)
    gallery_arr = np.full((720, 1280, 3), [236, 233, 224], dtype=np.uint8)
    gallery_arr[::16, :] = [150, 142, 128]
    gallery_arr[180:540, 340:940] = [44, 52, 64]
    gallery_arr[240:480, 480:800] = [212, 184, 140]
    gallery_arr[310:410, 580:700] = [196, 52, 48]
    gallery_png = tmp_path / "gallery_cream.png"
    Image.fromarray(gallery_arr, mode="RGB").save(str(gallery_png))
    gallery_res = analyze_still_frame(gallery_png, thresholds=PAPERCUT_HG3_THRESHOLDS)
    assert gallery_res["passed"] is True, gallery_res

    # 2. Pitch-black crushed cave (FAIL)
    dark_png = tmp_path / "dark_cave.png"
    Image.new("RGB", (1280, 720), (10, 10, 12)).save(str(dark_png))
    dark_res = analyze_still_frame(dark_png, thresholds=PAPERCUT_HG3_THRESHOLDS)
    assert dark_res["passed"] is False

    # 3. Blown-out overexposed white canvas (FAIL)
    white_png = tmp_path / "blown_white.png"
    Image.new("RGB", (1280, 720), (252, 252, 252)).save(str(white_png))
    white_res = analyze_still_frame(white_png, thresholds=PAPERCUT_HG3_THRESHOLDS)
    assert white_res["passed"] is False


def test_papercut_assembler_pingpong_avoids_freeze_on_short_clips(tmp_path: Path) -> None:
    """Extends a 4.0s clip whose final 1.8s is static to a 5.6s beat and passes Rule 140 motion."""
    from app.services.forensic_visual_inspector import ForensicVisualInspector
    from app.services.papercut_assembler import assemble_papercut_stopmotion_video
    from vox.ffmpeg_utils import get_ffmpeg_binary

    ffmpeg_bin = get_ffmpeg_binary()
    static_tail_clip = tmp_path / "active_then_static_4000ms.mp4"
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=s=1280x720:r=24:d=2.2",
            "-f",
            "lavfi",
            "-i",
            "color=c=0x1e334a:s=1280x720:r=24:d=1.8",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0,format=yuv420p[vout]",
            "-map",
            "[vout]",
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            str(static_tail_clip),
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )

    voice_wav = tmp_path / "voice_5600ms.wav"
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=5.6",
            "-c:a",
            "pcm_s16le",
            str(voice_wav),
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )

    final_mp4 = tmp_path / "final_pingpong.mp4"
    chapters_txt = tmp_path / "chapters.txt"
    assemble_papercut_stopmotion_video(
        clip_paths=[static_tail_clip],
        scene_durations=[5.6],
        voice_path=voice_wav,
        final_output=final_mp4,
        chapters_output=chapters_txt,
        scenes_meta=[{"scene_id": "SCENE_01", "start": 0.0, "end": 5.6, "headline": "Active Pingpong Test"}],
        vignette_strength=0.60,
        blink_frames=2,
        burn_subtitles=False,
        seed=7,
    )

    # Verify Rule 140 kinematic vitality (PASS with zero >1.2s freeze) AND fast seeking near tail (5.3s)
    motion_report = ForensicVisualInspector.audit_video_motion_energy(final_mp4)
    assert motion_report.verdict == "PASS", motion_report.diagnosis
    tail_frame = tmp_path / "tail_5_3s.jpg"
    subprocess.run(
        [ffmpeg_bin, "-y", "-ss", "5.3", "-i", str(final_mp4), "-vframes", "1", str(tail_frame)],
        capture_output=True,
        check=True,
        timeout=15,
    )
    assert tail_frame.exists() and tail_frame.stat().st_size > 1000


def test_papercut_v31_domain_agnostic_chapters_and_multimarket_stats(tmp_path: Path) -> None:
    """[PAPERCUT-V3.1] Verifies domain-neutral fallbacks on non-finance topics, whole-word chapters, and multi-market stats."""
    from app.services.papercut_director import (
        _extract_grounded_stat_callout,
        _truncate_whole_words,
        direct_papercut_stopmotion_plan,
    )

    tech_segs = [
        {"start": 0.0, "end": 3.0, "text": "Semiconductor fabs raced to build two nanometer extreme ultraviolet lithography lines."},
        {"start": 3.0, "end": 6.2, "text": "Press reports warned that cooling water supply bottlenecks threatened fabrication output."},
        {"start": 6.2, "end": 9.4, "text": "An internal audit uncovered hidden thermal drift inside three cleanroom chambers."},
    ]
    audio_path = tmp_path / "tech_voice.mp3"
    audio_path.write_bytes(b"ID3" + b"\x00" * 256)

    plan = direct_papercut_stopmotion_plan(
        run_id="EN_EP0099_chip_water",
        transcript_segments=tech_segs,
        audio_path=audio_path,
        market="EN",
        title="Lithography Bottleneck",
        dry_run=True,
    )
    assert plan["engine_version"] == "3.1"
    assert plan["fallback_scenes"] == len(plan["scenes"])
    for sc in plan["scenes"]:
        assert sc["generation_source"] == "deterministic_fallback"
        # No banking/gold bullion finance bias in fallback diorama props
        joined = f"{sc['hero_object']} {sc['image_prompt']}".lower()
        assert "bullion" not in joined
        assert "bank building" not in joined
        # Whole-word chapter title (never ending with mid-word trailing hyphen)
        assert sc["chapter_title"] and not sc["chapter_title"].endswith("-")

    assert _truncate_whole_words("Cardstock counting-vault disgorging a ten-trillion ingot", 44) == "Cardstock counting-vault disgorging a"
    assert _extract_grounded_stat_callout("Ngân sách tăng 15 tỷ đồng", []) == "15tỷ"
    assert _extract_grounded_stat_callout("売上高は30億円に達した", []) == "30億円"
    assert _extract_grounded_stat_callout("Capital outflow hit $4.5B last quarter", []) == "$4.5B"
    assert _extract_grounded_stat_callout("약 10조원 규모", []) == "10조원"


def test_papercut_v31_watermark_crop_and_luma_exposure_guard(tmp_path: Path) -> None:
    """[PAPERCUT-V3.1] Proves surgical 4-point star delogo scrubs Flow/AI marks without cropping scene framing and lifts dark clips."""
    import numpy as np
    from PIL import Image, ImageDraw

    from app.services.papercut_assembler import assemble_papercut_stopmotion_video
    from vox.ffmpeg_utils import get_ffmpeg_binary

    ffmpeg_bin = get_ffmpeg_binary()
    src_png = tmp_path / "dark_with_star.png"
    im = Image.new("RGB", (1920, 1080), (24, 32, 44))
    draw = ImageDraw.Draw(im)
    # Draw realistic concave 4-point AI star at canonical Flow coordinate (1740, 900)
    cx, cy, r_out, r_in = 1740, 900, 32, 9
    star_pts = [
        (cx, cy - r_out), (cx + r_in, cy - r_in),
        (cx + r_out, cy), (cx + r_in, cy + r_in),
        (cx, cy + r_out), (cx - r_in, cy + r_in),
        (cx - r_out, cy), (cx - r_in, cy - r_in),
    ]
    draw.polygon(star_pts, fill=(215, 215, 215))
    im.save(str(src_png))

    dark_star_clip = tmp_path / "dark_with_corner_star.mp4"
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-loop",
            "1",
            "-t",
            "2.2",
            "-i",
            str(src_png),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-r",
            "24",
            "-pix_fmt",
            "yuv420p",
            str(dark_star_clip),
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )

    voice_wav = tmp_path / "voice_2s.wav"
    subprocess.run(
        [
            ffmpeg_bin,
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=2.0",
            "-c:a",
            "pcm_s16le",
            str(voice_wav),
        ],
        capture_output=True,
        check=True,
        timeout=30,
    )

    out_mp4 = tmp_path / "clean_lifted.mp4"
    chapters_txt = tmp_path / "chapters.txt"
    res = assemble_papercut_stopmotion_video(
        clip_paths=[dark_star_clip],
        scene_durations=[2.0],
        voice_path=voice_wav,
        final_output=out_mp4,
        chapters_output=chapters_txt,
        scenes_meta=[{"scene_id": "SCENE_01", "start": 0.0, "end": 2.0, "chapter_title": "Bắt đầu kiểm tra", "depth_motion": "locked_hero"}],
        vignette_strength=0.35,
        seed=42,
    )
    assert res["watermark_overscan_ratio"] == 0.97
    assert res["delogo_cleaned_scenes"] == [0]
    assert len(res["luma_corrected_scenes"]) == 1
    assert chapters_txt.read_text(encoding="utf-8").strip().startswith("00:00 - Bắt đầu kiểm tra")

    check_jpg = tmp_path / "frame_mid.jpg"
    subprocess.run([ffmpeg_bin, "-y", "-ss", "1.0", "-i", str(out_mp4), "-vframes", "1", str(check_jpg)], capture_output=True, check=True, timeout=15)
    arr = np.asarray(Image.open(check_jpg).convert("RGB"))
    # Star at (1740, 900) scaled by 1/0.97 sits near (1764, 911); delogo scrubs it cleanly (< 105 vs 215 original)
    star_region_max = float(arr[850:975, 1695:1835].max())
    center_luma = float(arr[300:780, 500:1420].mean())
    assert star_region_max < 105.0, f"Corner star leaked after delogo: star_region_max={star_region_max}"
    assert center_luma > 46.0, f"Dark scene was not lifted enough: center_luma={center_luma}"


def test_papercut_stage_list_preserves_voice_first_order_on_only_s07() -> None:
    """Regression guard: --only s07_image_gen on papercut_stopmotion must keep S09 upstream of S07."""
    from core.contracts.stages import StageID
    from orchestrator.run_pipeline import PAPERCUT_STOPMOTION_STAGES, resolve_stage_list

    routed_s07 = resolve_stage_list(
        config_name="prod",
        dry_run=False,
        preset_name="papercut_stopmotion",
        only_stage="s07_image_gen",
    )
    assert routed_s07 == list(PAPERCUT_STOPMOTION_STAGES)
    assert routed_s07.index(StageID.S9_VOICE_TTS) < routed_s07.index(StageID.S7_IMAGE_GEN)

    routed_s06 = resolve_stage_list(
        config_name="prod",
        dry_run=False,
        preset_name="papercut_stopmotion",
        only_stage="s06_critic_visual",
    )
    assert routed_s06 == list(StageID)


def test_segment_transcript_into_beats_zero_cross_sentence_merges_and_no_outlet_stubs() -> None:
    """Verifies sentence-boundary preservation, semantic split priority, and 0.0s timeline continuity."""
    from app.services.papercut_director import segment_transcript_into_beats

    def _timed(tokens: List[tuple[str, float, float]]) -> List[Dict[str, Any]]:
        return [{"word": w, "start": s, "end": e} for w, s, e in tokens]

    segs = [
        {
            "start": 0.0,
            "end": 3.4,
            "text": "First short verdict.",
            "words": _timed([
                ("First", 0.0, 0.9),
                ("short", 0.9, 1.9),
                ("verdict.", 1.9, 3.4),
            ]),
        },
        {
            "start": 3.4,
            "end": 12.2,
            "text": "파이낸셜뉴스 보도입니다, 밤사이 긴급 소환이 내려졌으며, 감사팀은 모든 장부를 회수했습니다.",
            "words": _timed([
                ("파이낸셜뉴스", 3.4, 4.1),
                ("보도입니다,", 4.1, 4.7),
                ("밤사이", 4.7, 5.8),
                ("긴급", 5.8, 6.9),
                ("소환이", 6.9, 8.0),
                ("내려졌으며,", 8.0, 9.1),
                ("감사팀은", 9.2, 10.1),
                ("모든", 10.1, 10.8),
                ("장부를", 10.8, 11.5),
                ("회수했습니다.", 11.5, 12.2),
            ]),
        },
        {
            "start": 12.2,
            "end": 15.0,
            "text": "Second short line.",
            "words": _timed([
                ("Second", 12.2, 13.1),
                ("short", 13.1, 14.0),
                ("line.", 14.0, 15.0),
            ]),
        },
    ]

    beats = segment_transcript_into_beats(segs, min_beat_s=2.4, max_beat_s=5.8)
    assert len(beats) == 4
    assert beats[0]["start"] == 0.0
    assert beats[-1]["end"] == 15.0

    for idx, beat in enumerate(beats):
        assert not re.search(r"(?<![A-Z0-9])[.!?。？！][\"'’”)]*\s+\S", beat["narration"])
        assert beat["narration"].strip() != "파이낸셜뉴스 보도입니다,"
        assert beat["duration_sec"] >= 1.8
        assert len(beat["words"]) >= 2
        if idx > 0:
            assert beat["start"] == beats[idx - 1]["end"]


def test_audit_papercut_plan_rejects_fragments_sentence_merges_and_bad_beats(tmp_path: Path) -> None:
    """Verifies fail-closed audit blocks <1.0s fragments, cross-sentence merges, bad beats, and long video prompts."""
    from app.services.papercut_director import audit_papercut_plan, direct_papercut_stopmotion_plan

    segs = _sample_whisper_segments(total_sec=36.0)
    audio_path = tmp_path / "voice_narration.mp3"
    audio_path.write_bytes(b"ID3" + b"\x00" * 256)

    clean_plan = direct_papercut_stopmotion_plan(
        run_id="KR_EP9998_audit_guard",
        transcript_segments=segs,
        audio_path=audio_path,
        market="KR",
        title="Audit Guard",
        dry_run=True,
    )
    assert clean_plan["audit"]["passed"] is True
    for sc in clean_plan["scenes"]:
        assert 1 <= sc["beat"] <= 5
        assert sc["depth_motion"] == "locked_hero"
        assert len(sc["video_prompt"]) <= 1400

    # 1. Cross-sentence merge
    bad_merge = json.loads(json.dumps(clean_plan))
    bad_merge["scenes"][0]["narration"] = "Sentence one closed. Sentence two merged."
    res_merge = audit_papercut_plan(bad_merge)
    assert res_merge["passed"] is False
    assert any("merges multiple sentences" in v for v in res_merge["violations"])

    # 2. Bad beat out of 1..5
    bad_beat = json.loads(json.dumps(clean_plan))
    bad_beat["scenes"][0]["beat"] = 25
    res_beat = audit_papercut_plan(bad_beat)
    assert res_beat["passed"] is False
    assert any("1..5" in v for v in res_beat["violations"])

    # 3. Ultra-short <1.0s fragment when total scenes > 1
    bad_frag = json.loads(json.dumps(clean_plan))
    bad_frag["scenes"][0]["start"] = 0.0
    bad_frag["scenes"][0]["end"] = 0.32
    bad_frag["scenes"][1]["start"] = 0.32
    res_frag = audit_papercut_plan(bad_frag)
    assert res_frag["passed"] is False
    assert any("< 1.0s" in v for v in res_frag["violations"])

    # 4. Oversized video_prompt > 1400 chars
    bad_prompt = json.loads(json.dumps(clean_plan))
    bad_prompt["scenes"][0]["video_prompt"] = (
        "Strictly locked static camera back-to-front cardstock layer movement " + ("cardstock fold " * 110)
    )
    res_prompt = audit_papercut_plan(bad_prompt)
    assert res_prompt["passed"] is False
    assert any("1400 chars" in v for v in res_prompt["violations"])


def test_s08_papercut_dispatcher_failure_raises_gate_error_with_timeout(tmp_path: Path) -> None:
    """Verifies S08 raises GateError (never RuntimeError) and passes timeout=7200 on Flow failure or hang."""
    from core.config import RunContext, load_profile
    from core.gates import GateError
    from core.paths import RunPaths
    from core.run_manifest import RunManifest
    from stages.s08_video_gen import _run_papercut_flow_video_stage

    cfg = load_profile("prod")
    ep_root = tmp_path / "KR_EP9997_s08_guard"
    paths = RunPaths(ep_root)
    paths.ensure_dirs()
    manifest = RunManifest.load_or_create(paths, profile="prod")
    ctx = RunContext(run_id="KR_EP9997_s08_guard", paths=paths, manifest=manifest, config=cfg)

    (ep_root / "papercut_plan.json").write_text(
        json.dumps({"scenes": [{"scene_id": "SCENE_01", "duration_sec": 3.5}]}),
        encoding="utf-8",
    )
    (ep_root / "flow_video_manifest.json").write_text(
        json.dumps({"clips": [{"scene_id": "SCENE_01", "prompt": "locked back-to-front"}]}),
        encoding="utf-8",
    )
    (paths.composite_seeds_dir / "composite_scene_01.png").write_bytes(b"\x89PNG" + b"\x00" * 1200)

    seen_timeouts: List[Any] = []

    def _fail_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_timeouts.append(kwargs.get("timeout"))
        return subprocess.CompletedProcess(args=args[0] if args else [], returncode=1)

    def _timeout_run(*args: Any, **kwargs: Any) -> subprocess.CompletedProcess[str]:
        seen_timeouts.append(kwargs.get("timeout"))
        raise subprocess.TimeoutExpired(cmd="flow_video_dispatcher.py", timeout=7200)

    orig_run = subprocess.run
    try:
        subprocess.run = _fail_run  # type: ignore[assignment]
        with pytest.raises(GateError):
            _run_papercut_flow_video_stage(ctx, start_ts=0.0)
        assert seen_timeouts == [7200]

        subprocess.run = _timeout_run  # type: ignore[assignment]
        with pytest.raises(GateError):
            _run_papercut_flow_video_stage(ctx, start_ts=0.0)
        assert seen_timeouts == [7200, 7200]
    finally:
        subprocess.run = orig_run


def test_canonical_flow_account_ssot_parity(tmp_path: Path) -> None:
    """Verifies all pipeline modules consume CANONICAL_FLOW_ACCOUNTS from core.config with zero drift."""
    from app.services.papercut_director import direct_papercut_stopmotion_plan, write_papercut_outputs
    from app.services.unified_vox_director import FLOW_ACCOUNTS as UNIFIED_ACCOUNTS
    from app.services.vox_continuous_director_engine import FLOW_ACCOUNTS as CONTINUOUS_ACCOUNTS
    from core.config import CANONICAL_DISABLED_FLOW_ACCOUNTS, CANONICAL_FLOW_ACCOUNTS, VideoGenConfig
    from scripts.flow_video_dispatcher import DISABLED_ACCOUNTS as DISPATCHER_DISABLED
    from stages.s05_director_plan import FLOW_ACCOUNTS as S05_ACCOUNTS

    canonical_list = list(CANONICAL_FLOW_ACCOUNTS)
    assert VideoGenConfig().account_pool == canonical_list
    assert S05_ACCOUNTS == canonical_list
    assert UNIFIED_ACCOUNTS == canonical_list
    assert CONTINUOUS_ACCOUNTS == canonical_list
    assert set(DISPATCHER_DISABLED.keys()) == set(CANONICAL_DISABLED_FLOW_ACCOUNTS.keys())
    for disabled_acc in CANONICAL_DISABLED_FLOW_ACCOUNTS:
        assert disabled_acc not in CANONICAL_FLOW_ACCOUNTS

    audio_path = tmp_path / "voice_narration.mp3"
    audio_path.write_bytes(b"ID3" + b"\x00" * 256)
    plan = direct_papercut_stopmotion_plan(
        run_id="KR_EP9996_ssot_test",
        transcript_segments=_sample_whisper_segments(total_sec=24.0),
        audio_path=audio_path,
        market="KR",
        title="SSOT Parity",
        dry_run=True,
    )
    out_paths = write_papercut_outputs(tmp_path, plan)
    flow_manifest = json.loads(out_paths["flow_video_manifest"].read_text(encoding="utf-8"))
    assert flow_manifest["accounts_used"] == canonical_list
    for clip in flow_manifest["clips"]:
        assert clip["account_slot"] in canonical_list
        assert clip["flow_slot"] == clip["account_slot"]


def test_run_paths_resolve_audio_path_cross_os_fallback(tmp_path: Path) -> None:
    """Verifies RunPaths maps foreign VPS POSIX audio & subtitles paths to local workspace audio_dir."""
    from core.paths import RunPaths

    paths = RunPaths(tmp_path / "KR_EP9999_cross_os")
    paths.ensure_dirs()
    local_mp3 = paths.audio_dir / "voice_narration.mp3"
    local_mp3.write_bytes(b"ID3" + b"\x00" * 128)
    local_ass = paths.audio_dir / "subtitles.ass"
    local_ass.write_text("[Script Info]\nTitle: Test\n", encoding="utf-8")

    resolved = paths.resolve_audio_path("/var/vf/episodes/KR_EP9999_cross_os/audio/voice_narration.mp3")
    assert resolved == local_mp3
    assert resolved.exists()

    resolved_sub = paths.resolve_subtitles_path("/var/vf/episodes/KR_EP9999_cross_os/audio/subtitles.ass")
    assert resolved_sub == local_ass
    assert resolved_sub.exists()


def test_option_a_longform_preset_and_pacing_budgeter_scaling() -> None:
    """Verifies papercut_stopmotion Option A (8-9m) preset bounds & dynamic spoken-unit scaling."""
    from app.services.preset_loader import load_preset
    from core.pacing_budgeter import compute_ledger_adaptive_duration_target, get_market_unit_bounds

    pc = load_preset("papercut_stopmotion")
    assert pc.duration_window_s.min == 480
    assert pc.duration_window_s.target == 510
    assert pc.duration_window_s.max == 660
    assert pc.beat_duration_min_s == 4.0
    assert pc.beat_duration_max_s == 6.5
    assert pc.burn_subtitles is True

    kr_min, kr_max = get_market_unit_bounds("KR", preset_obj=pc)
    assert kr_min >= 2000
    assert kr_max > kr_min
    en_min, en_max = get_market_unit_bounds("EN", preset_obj=pc)
    assert en_min >= 900
    assert en_max >= 1400

    # Standard 3-5m preset retains exact canonical bounds
    sf = load_preset("story_forensic")
    assert get_market_unit_bounds("KR", preset_obj=sf) == (750, 1550)

    target_long = compute_ledger_adaptive_duration_target(
        total_claims=14,
        verified_primary_ratio=0.35,
        preset_target=pc.duration_window_s.target,
        preset_min=pc.duration_window_s.min,
        preset_max=pc.duration_window_s.max,
    )
    assert 480.0 <= target_long <= 660.0


def test_build_karaoke_ass_content_emits_kf_tags_and_cjk_fonts() -> None:
    """Verifies s09_voice_tts emits genuine word-level {\\kf} karaoke sweeps and CJK/Latin fonts."""
    from stages.s09_voice_tts import build_karaoke_ass_content

    segs = [
        {
            "start": 0.0,
            "end": 2.4,
            "text": "자정에 직원 400명을 소집했습니다.",
            "words": [
                {"word": "자정에", "start": 0.0, "end": 0.55},
                {"word": "직원", "start": 0.60, "end": 1.05},
                {"word": "400명을", "start": 1.10, "end": 1.75},
                {"word": "소집했습니다.", "start": 1.80, "end": 2.40},
            ],
        }
    ]
    ass_kr = build_karaoke_ass_content(segs, market="KR")
    assert "ScriptType: v4.00+" in ass_kr
    assert ("Malgun Gothic" in ass_kr) or ("Noto Sans CJK KR" in ass_kr)
    assert r"{\kf" in ass_kr
    assert "자정에" in ass_kr and "소집했습니다." in ass_kr

    ass_ja = build_karaoke_ass_content(segs, market="JA")
    assert ("Yu Gothic" in ass_ja) or ("Noto Sans CJK JP" in ass_ja)


def test_papercut_stereo_audio_and_burn_subtitles(tmp_path: Path) -> None:
    """Verifies assembled MP4 outputs 2-channel Stereo AAC and burns ASS subkara cleanly."""
    from app.services.papercut_assembler import assemble_papercut_stopmotion_video
    from stages.s09_voice_tts import build_karaoke_ass_content
    from vox.ffmpeg_utils import get_ffmpeg_binary
    from vox.qa.gates import probe_media_file

    ffmpeg_bin = get_ffmpeg_binary()
    clip = tmp_path / "clip_scene_01.mp4"
    voice = tmp_path / "voice.wav"
    ass_file = tmp_path / "subtitles.ass"
    final_mp4 = tmp_path / "final_subbed.mp4"
    chapters = tmp_path / "chapters.txt"

    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "color=c=#2C333E:s=1280x720:d=2.2:r=24",
            "-pix_fmt", "yuv420p", "-c:v", "libx264", str(clip),
        ],
        capture_output=True, check=True, timeout=60,
    )
    subprocess.run(
        [
            ffmpeg_bin, "-y",
            "-f", "lavfi", "-i", "sine=frequency=220:duration=2.2",
            "-ar", "48000", "-ac", "1", str(voice),
        ],
        capture_output=True, check=True, timeout=60,
    )
    ass_text = build_karaoke_ass_content(
        [
            {
                "start": 0.0,
                "end": 2.1,
                "text": "Stereo subkara check",
                "words": [
                    {"word": "Stereo", "start": 0.0, "end": 0.7},
                    {"word": "subkara", "start": 0.72, "end": 1.4},
                    {"word": "check", "start": 1.42, "end": 2.1},
                ],
            }
        ],
        market="EN",
    )
    ass_file.write_text(ass_text, encoding="utf-8")

    res = assemble_papercut_stopmotion_video(
        clip_paths=[clip],
        scene_durations=[2.0],
        voice_path=voice,
        final_output=final_mp4,
        chapters_output=chapters,
        scenes_meta=[{"scene_id": "SCENE_01", "start": 0.0, "end": 2.0, "chapter_title": "Stereo Subkara"}],
        burn_subtitles=True,
        ass_subtitles=ass_file,
    )
    assert final_mp4.exists() and res["size_bytes"] > 10000
    info = probe_media_file(final_mp4)
    a_stream = next(s for s in info["streams"] if s.get("codec_type") == "audio")
    assert int(a_stream["channels"]) == 2


def test_flow_dispatchers_x1_summary_verification() -> None:
    """Verifies Omni Image & Video dispatcher x1 summary detection matches Google Flow UI text."""
    from scripts.flow_image_dispatcher import evaluate_x1_summary_text
    from scripts.flow_video_dispatcher import evaluate_video_x1_summary_text

    assert evaluate_x1_summary_text("Chế độ mặc định cho hình ảnh\nNano Banana 2.1, 16:9, 1 kết quả") is True
    assert evaluate_x1_summary_text("Image defaults\nNano Banana 2.1, 16:9, x1") is True
    assert evaluate_x1_summary_text("Chế độ mặc định cho hình ảnh\nNano Banana 2.1, 16:9, 2 kết quả") is False

    assert evaluate_video_x1_summary_text("Chế độ mặc định cho video\nOmni 1.2 Flash, 16:9, 1 kết quả") is True
    assert evaluate_video_x1_summary_text("Video defaults\nOmni 1.2 Flash, 16:9, 2 outputs") is False



