#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""app/services/papercut_assembler.py — V2 Nested Stop-Motion Diorama FFmpeg Assembler.

Assembles generated 16:9 Google Flow I2V diorama clips forward-only (zero rewind)
with authentic 12fps on-twos stop-motion cadence, directional torn-paper wipe
cuts, grounded PIL Stat Stamp overlays on peak beats, 58% film vignette,
3-hit procedural paper/mechanical Foley cues, documentary pulse bed, and strict
post-AAC EBU R128 broadcast compliance (-16.0 LUFS, <= -2.0 dBTP).
"""

from __future__ import annotations

import logging
import math
import random
import struct
import subprocess
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("papercut_assembler")


def _probe_clip_duration(ffmpeg_bin: str, clip_path: Path) -> float:
    from vox.qa.gates import probe_media_file

    info = probe_media_file(clip_path)
    dur = float(info.get("format", {}).get("duration") or 0.0)
    if dur > 0.0:
        return dur
    v_st = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    v_dur = float(v_st.get("duration") or 0.0)
    if v_dur > 0.0:
        return v_dur
    raise RuntimeError(f"Could not measure duration for clip '{clip_path}' via ffmpeg={ffmpeg_bin}")


# [PAPERCUT-V3.1] Systemic edge-safety, watermark delogo & exposure constants (cross-EP, cross-market)
_WATERMARK_SAFE_OVERSCAN_RATIO = 0.97
_LUMA_FLOOR_TARGET = 76.0


def _trim_chapter_title(raw_title: str, max_len: int = 48) -> str:
    txt = " ".join(str(raw_title or "").split()).strip(" ,.;:-")
    if len(txt) <= max_len:
        return txt
    cut = txt[:max_len].rsplit(" ", 1)[0].strip(" ,.;:-")
    return cut if len(cut) >= 6 else txt[:max_len].strip(" ,.;:-")


def _estimate_clip_luma(ffmpeg_bin: str, clip_path: Path, sample_sec: float = 0.6) -> Optional[float]:
    """[PAPERCUT-V3.1] Samples mean Y luminance from a settled mid/late clip frame (zero temp files)."""
    try:
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-ss",
                f"{max(0.0, float(sample_sec)):.2f}",
                "-i",
                str(clip_path),
                "-frames:v",
                "1",
                "-vf",
                "scale=160:90",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-",
            ],
            capture_output=True,
            timeout=15,
        )
        raw = proc.stdout or b""
        if proc.returncode == 0 and raw:
            return round(sum(raw) / float(len(raw)), 2)
    except (OSError, subprocess.SubprocessError) as exc:
        logger.debug("[papercut_assembler] Luma probe skipped for '%s': %s", clip_path.name, exc)
    return None


def _detect_corner_watermark_delogo(
    ffmpeg_bin: str,
    clip_path: Path,
    sample_sec: float = 1.6,
) -> Optional[str]:
    """[PAPERCUT-V3.1] Detects compact Flow/AI 4-point star or corner badge at 1080p and returns an exact delogo filter."""
    try:
        import numpy as np

        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-ss",
                f"{max(0.0, float(sample_sec)):.2f}",
                "-i",
                str(clip_path),
                "-frames:v",
                "1",
                "-vf",
                "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "gray",
                "-",
            ],
            capture_output=True,
            timeout=15,
        )
        raw = proc.stdout or b""
        if proc.returncode != 0 or len(raw) != 1280 * 720:
            return None

        arr = np.frombuffer(raw, dtype=np.uint8).reshape((720, 1280)).astype(float)
        # Inspect canonical bottom-right badge band: rel_x in [0.87..0.985], rel_y in [0.79..0.98]
        x0, y0 = 1114, 568
        patch = arr[y0:716, x0:1272]
        rad = 19
        yy, xx = np.mgrid[-rad : rad + 1, -rad : rad + 1]
        astroid = (np.abs(xx) ** 0.55 + np.abs(yy) ** 0.55) <= (rad ** 0.55)
        kern = np.where(astroid, 1.0, -0.35)
        kern = kern - kern.mean()
        kern /= float(np.linalg.norm(kern)) + 1e-8

        sub = np.lib.stride_tricks.sliding_window_view(patch, kern.shape)
        sub_z = sub - sub.mean(axis=(2, 3), keepdims=True)
        norms = np.sqrt((sub_z ** 2).sum(axis=(2, 3))) + 1e-6
        score_map = (sub_z * kern).sum(axis=(2, 3)) / norms

        my, mx = np.unravel_index(np.argmax(score_map), score_map.shape)
        best_corr = float(score_map[my, mx])
        cx720 = x0 + int(mx) + rad
        cy720 = y0 + int(my) + rad

        # Accept strong 4-point star correlation OR bright isolated corner rectangle (test/UI badges)
        box_patch = patch[int(my) : int(my) + 2 * rad + 1, int(mx) : int(mx) + 2 * rad + 1]
        center_contrast = float(box_patch[rad - 5 : rad + 6, rad - 5 : rad + 6].mean() - np.percentile(box_patch, 25))
        if best_corr < 0.43 or center_contrast < 10.0:
            return None

        # Map exact 720p center -> post-0.97-crop 1080p coordinates (`crop` shrinks toward center by 0.97)
        s_scale = 1.5 / _WATERMARK_SAFE_OVERSCAN_RATIO
        cx1080 = int(round(960.0 + (cx720 * 1.5 - 960.0) * (1.0 / _WATERMARK_SAFE_OVERSCAN_RATIO)))
        cy1080 = int(round(540.0 + (cy720 * 1.5 - 540.0) * (1.0 / _WATERMARK_SAFE_OVERSCAN_RATIO)))
        bw = int(round(58 * s_scale))
        bh = int(round(58 * s_scale))
        bx = max(2, min(1920 - bw - 2, cx1080 - bw // 2))
        by = max(2, min(1080 - bh - 2, cy1080 - bh // 2))
        return f"delogo=x={bx}:y={by}:w={bw}:h={bh}"
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        logger.debug("[papercut_assembler] Watermark probe skipped for '%s': %s", clip_path.name, exc)
    return None


def _build_ground_truth_chapters(
    scenes_meta: List[Dict[str, Any]],
    total_dur: float,
) -> List[str]:
    """[PAPERCUT-V3.1] Builds YouTube chapter timestamps strictly bounded within [0, total_dur) using clean whole-word localized labels."""
    if not scenes_meta or total_dur <= 1.0:
        return ["00:00 - Intro"]

    def _pick_label(sc: Dict[str, Any], default_txt: str) -> str:
        raw = str(sc.get("chapter_title") or sc.get("headline") or sc.get("hero_object") or default_txt).strip()
        return _trim_chapter_title(raw, 48) or default_txt

    anchors: List[tuple[float, str]] = [(0.0, _pick_label(scenes_meta[0], "Intro"))]
    last_t = 0.0
    step = max(1, len(scenes_meta) // 4)
    for idx in range(step, len(scenes_meta), step):
        sc = scenes_meta[idx]
        t_s = float(sc.get("start") or 0.0)
        if t_s >= last_t + 10.0 and t_s <= total_dur - 4.0:
            anchors.append((t_s, _pick_label(sc, f"Part {len(anchors) + 1}")))
            last_t = t_s

    if len(anchors) < 3 and len(scenes_meta) >= 3:
        anchors = [(0.0, _pick_label(scenes_meta[0], "Part 1"))]
        for frac in (0.35, 0.70):
            cand_t = round(total_dur * frac, 1)
            sc_idx = min(len(scenes_meta) - 1, int(len(scenes_meta) * frac))
            if cand_t - anchors[-1][0] >= 10.0 and cand_t < total_dur - 3.0:
                anchors.append((cand_t, _pick_label(scenes_meta[sc_idx], f"Section {len(anchors) + 1}")))

    lines: List[str] = []
    for t_s, title in anchors:
        mm = int(t_s // 60)
        ss = int(t_s % 60)
        lines.append(f"{mm:02d}:{ss:02d} - {title}")
    return lines


def _load_bold_font(size: int) -> Any:
    from PIL import ImageFont

    candidates = [
        r"C:\Windows\Fonts\malgunbd.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansKR-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for fp in candidates:
        if Path(fp).exists():
            try:
                return ImageFont.truetype(fp, size=size)
            except OSError as exc:
                logger.debug("[papercut_assembler] Font load skip '%s': %s", fp, exc)
    return ImageFont.load_default()


def _render_torn_wipe_strip_png(out_png: Path, width: int = 380, height: int = 1080, seed: int = 42) -> Path:
    """Renders a vertical torn-edge kraft cardstock strip used for tactile whip-cut transitions."""
    from PIL import Image, ImageDraw

    rng = random.Random(seed)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    poly: List[tuple[int, int]] = []
    steps = 48
    for i in range(steps + 1):
        y = int(round((i / steps) * height))
        x_left = int(28 + rng.randint(-18, 18))
        poly.append((x_left, y))
    for i in range(steps, -1, -1):
        y = int(round((i / steps) * height))
        x_right = int(width - 28 + rng.randint(-18, 18))
        poly.append((x_right, y))

    draw.polygon(poly, fill=(238, 226, 200, 245))
    # Subtle dark torn shadow rim
    draw.line(poly[: steps + 1], fill=(55, 42, 30, 185), width=6)
    draw.line(poly[steps + 1 :], fill=(55, 42, 30, 185), width=6)
    canvas.save(str(out_png), format="PNG")
    return out_png


def _render_stat_stamp_png(stat_text: str, out_png: Path, seed: int = 42) -> Path:
    """Renders a grounded kraft/crimson papercut Stat Stamp badge for peak beats."""
    from PIL import Image, ImageDraw

    rng = random.Random(seed + len(stat_text))
    w, h = 440, 180
    card = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(card)

    # Drop shadow
    draw.rounded_rectangle([(26, 30), (w - 18, h - 18)], radius=10, fill=(14, 16, 22, 135))
    # Warm textured cream/kraft paper badge
    draw.rounded_rectangle([(18, 20), (w - 26, h - 26)], radius=8, fill=(244, 236, 218, 248), outline=(172, 46, 36, 255), width=6)
    draw.rounded_rectangle([(28, 30), (w - 36, h - 36)], radius=4, outline=(172, 46, 36, 175), width=2)

    # Tiny crimson tack circle at top-center
    draw.ellipse([(w // 2 - 12, 10), (w // 2 + 12, 34)], fill=(176, 42, 34, 255), outline=(244, 236, 218, 255), width=2)

    font = _load_bold_font(62 if len(stat_text) <= 6 else 48)
    bbox = draw.textbbox((0, 0), stat_text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = (w - 8 - tw) // 2
    ty = 26 + ((h - 56 - th) // 2) - bbox[1]
    draw.text((tx, ty), stat_text, font=font, fill=(166, 36, 28, 255))

    angle = rng.uniform(-2.6, 2.2)
    rotated = card.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True)
    rotated.save(str(out_png), format="PNG")
    return out_png


def _synthesize_doc_pulse_bed_wav(out_wav: Path, duration_sec: float, seed: int = 42) -> Path:
    """Synthesizes a warm low-pass documentary pulse & tactile paper-tick bed cleanly."""
    sample_rate = 48000
    n_samples = max(1, int(round(duration_sec * sample_rate)))
    rng = random.Random(seed)

    beat_period_s = 0.50  # 120 BPM editorial pulse
    with wave.open(str(out_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)

        chunk_frames = 4096
        for start_i in range(0, n_samples, chunk_frames):
            end_i = min(n_samples, start_i + chunk_frames)
            buf = bytearray()
            for idx in range(start_i, end_i):
                t = idx / float(sample_rate)
                # Warm sub-harmonic documentary drone (A1 + E2 + gentle fifth breathing)
                env_pad = 0.72 + 0.28 * math.sin(2.0 * math.pi * t / 4.0)
                drone = (
                    0.38 * math.sin(2.0 * math.pi * 55.0 * t)
                    + 0.22 * math.sin(2.0 * math.pi * 82.41 * t)
                    + 0.14 * math.sin(2.0 * math.pi * 110.0 * t)
                ) * env_pad

                # Subtle tactile stop-motion tick every 0.5s
                phase_s = t % beat_period_s
                tick = 0.0
                if phase_s < 0.045:
                    decay = math.exp(-phase_s / 0.011)
                    beat_num = int(t / beat_period_s)
                    freq = 135.0 if beat_num % 4 == 0 else 190.0
                    tick = 0.34 * decay * math.sin(2.0 * math.pi * freq * phase_s)
                    tick += 0.08 * decay * rng.uniform(-1.0, 1.0)

                val = max(-0.95, min(0.95, (drone + tick) * 0.45))
                buf.extend(struct.pack("<h", int(val * 32767.0)))
            wf.writeframes(bytes(buf))
    return out_wav


def assemble_papercut_stopmotion_video(
    clip_paths: List[Path],
    scene_durations: List[float],
    voice_path: Path,
    final_output: Path,
    chapters_output: Path,
    scenes_meta: Optional[List[Dict[str, Any]]] = None,
    vignette_strength: float = 0.58,
    blink_frames: int = 2,
    bgm_path: Optional[Path] = None,
    bgm_db: float = -22.0,
    burn_subtitles: bool = False,
    ass_subtitles: Optional[Path] = None,
    seed: int = 42,
    stopmotion_fps: int = 8,
    enable_stat_stamps: bool = False,
) -> Dict[str, Any]:
    """Assembles forward-only 8fps 1080p papercut beats with stepped depth reframe, wipes, and broadcast audio."""
    from vox.ffmpeg_utils import (
        _encode_normalized_aac,
        build_procedural_foley_inputs_and_filter,
        get_ffmpeg_binary,
    )
    from vox.qa.gates import measure_ebur128_loudness

    if not clip_paths or len(clip_paths) != len(scene_durations):
        raise ValueError(
            f"clip_paths ({len(clip_paths)}) and scene_durations ({len(scene_durations)}) must be non-empty and equal length"
        )
    if not Path(voice_path).exists():
        raise FileNotFoundError(f"Voiceover audio missing: {voice_path}")

    ffmpeg_bin = get_ffmpeg_binary()
    final_output = Path(final_output)
    final_output.parent.mkdir(parents=True, exist_ok=True)
    chapters_output = Path(chapters_output)
    chapters_output.parent.mkdir(parents=True, exist_ok=True)

    work_dir = final_output.parent / ".papercut_build"
    work_dir.mkdir(parents=True, exist_ok=True)
    temp_files: List[Path] = []

    fps = 30.0
    sm_fps = max(6, min(24, int(stopmotion_fps)))
    blink_sec = round(max(1, blink_frames) / fps, 4)
    vig_clamped = max(0.0, min(1.0, float(vignette_strength)))
    vig_filter = f"vignette=angle=PI/{(5.4 - 1.3 * vig_clamped):.2f}:eval=init" if vig_clamped > 0.05 else ""

    wipe_strip_png = _render_torn_wipe_strip_png(work_dir / "wipe_strip.png", seed=seed)
    temp_files.append(wipe_strip_png)

    normalized_clips: List[Path] = []
    cum_start = 0.0
    foley_cues: List[Dict[str, Any]] = []
    luma_corrected: List[Dict[str, Any]] = []
    delogo_cleaned_scenes: List[int] = []

    try:
        for idx, (clip, raw_dur) in enumerate(zip(clip_paths, scene_durations)):
            target_sec = max(0.5, float(raw_dur))
            clip_dur = _probe_clip_duration(ffmpeg_bin, Path(clip))
            probe_t = min(max(0.4, clip_dur * 0.65), max(0.4, clip_dur - 0.35))
            mean_luma = _estimate_clip_luma(ffmpeg_bin, Path(clip), sample_sec=probe_t)
            delogo_filter = _detect_corner_watermark_delogo(ffmpeg_bin, Path(clip), sample_sec=probe_t)
            seg_mp4 = work_dir / f"beat_{idx:03d}.mp4"
            temp_files.append(seg_mp4)

            sc_meta = (scenes_meta[idx] if scenes_meta and idx < len(scenes_meta) else {}) or {}
            trans_type = str(sc_meta.get("transition_type") or ("whip_left" if idx % 3 == 1 else ("paper_flash" if idx % 3 == 2 else "blink_cut")))
            depth_motion = str(sc_meta.get("depth_motion") or ("step_zoom_in" if idx % 3 == 0 else ("step_drift_right" if idx % 3 == 1 else "locked_hero")))
            stat_callout = str(sc_meta.get("stat_callout") or "").strip() if enable_stat_stamps else ""

            # Strictly forward-only snappy pacing (faster punch when source >= target, ZERO 1.38x slowmo, ZERO rewind)
            pts_scale = 1.0
            if clip_dur >= target_sec * 1.10 and clip_dur > 0.4:
                pts_scale = max(0.84, target_sec / clip_dur)
            elif clip_dur < target_sec - 0.03 and clip_dur > 0.2:
                pts_scale = min(1.06, target_sec / clip_dur)

            n_steps = max(4, int(round(target_sec * sm_fps)))
            # [PAPERCUT-V3.1] Light 0.97 border cleanup + surgical corner watermark delogo BEFORE depth reframe
            src_steps: List[str] = [
                f"crop=w=trunc(iw*{_WATERMARK_SAFE_OVERSCAN_RATIO}/2)*2:h=trunc(ih*{_WATERMARK_SAFE_OVERSCAN_RATIO}/2)*2:x=(iw-ow)/2:y=(ih-oh)/2",
                "scale=1920:1080:force_original_aspect_ratio=increase",
                "crop=1920:1080",
            ]
            if delogo_filter:
                src_steps.append(delogo_filter)
                delogo_cleaned_scenes.append(idx)
            src_steps.append("unsharp=3:3:0.40:3:3:0.0")
            if abs(pts_scale - 1.0) > 0.01:
                src_steps.append(f"setpts={pts_scale:.4f}*PTS")

            effective_dur = clip_dur * pts_scale
            tail_dur = f"{target_sec:.3f}"
            if depth_motion in ("step_zoom_in", "step_zoom_out"):
                z_expr = (
                    f"1+0.045*min(1,on/{n_steps})"
                    if depth_motion == "step_zoom_in"
                    else f"1.045-0.045*min(1,on/{n_steps})"
                )
                reframe_chain = (
                    f"zoompan=z='{z_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s=1920x1080:fps={sm_fps}"
                )
            elif depth_motion in ("step_drift_right", "step_drift_left"):
                x_dir = (
                    f"96*min(1,(floor(t*{sm_fps})/{sm_fps})/{tail_dur})"
                    if depth_motion == "step_drift_right"
                    else f"96*(1-min(1,(floor(t*{sm_fps})/{sm_fps})/{tail_dur}))"
                )
                reframe_chain = (
                    f"scale=2016:1134:force_original_aspect_ratio=increase,crop=2016:1134,"
                    f"crop=w=1920:h=1080:x='{x_dir}':y='(ih-oh)/2'"
                )
            else:
                reframe_chain = "setsar=1"

            if effective_dur < target_sec - 0.03:
                repeats = max(2, min(6, int(math.ceil(target_sec / max(0.5, effective_dur)))))
                split_tags = "".join(f"[fw{k}]" for k in range(repeats))
                prep_chain = (
                    f"[0:v]{','.join(src_steps)},fps={sm_fps},{reframe_chain},setpts=PTS-STARTPTS,split={repeats}{split_tags};"
                    f"{split_tags}concat=n={repeats}:v=1:a=0,fps=30,tpad=stop_mode=clone:stop_duration=0.25,trim=duration={target_sec:.3f},setpts=PTS-STARTPTS[base]"
                )
            else:
                src_steps.extend([
                    f"fps={sm_fps}",
                    reframe_chain,
                    "fps=30",
                    "tpad=stop_mode=clone:stop_duration=0.25",
                    f"trim=duration={target_sec:.3f}",
                    "setpts=PTS-STARTPTS",
                ])
                prep_chain = f"[0:v]{','.join(src_steps)}[base]"

            post_steps: List[str] = []
            # [PAPERCUT-V3.1] Adaptive Luma Exposure Guard lifts under-lit dark dioramas without clipping highlights
            if mean_luma is not None and mean_luma < _LUMA_FLOOR_TARGET:
                lift_b = round(min(0.065, max(0.025, (_LUMA_FLOOR_TARGET - mean_luma) / 420.0)), 3)
                post_steps.append(f"eq=gamma=1.18:brightness={lift_b:.3f}:contrast=1.04")
                luma_corrected.append({"scene_idx": idx, "raw_luma": mean_luma, "brightness_lift": lift_b})
            if vig_filter:
                post_steps.append(vig_filter)
            # Stepped studio lamp micro-breath synced to stopmotion_fps + subtle cardstock tooth
            post_steps.append(f"eq=brightness='0.014*sin(2*PI*(floor(t*{sm_fps})/{sm_fps})/0.75)':eval=frame")
            post_steps.append("noise=alls=3:allf=t+u")

            if idx > 0 and target_sec > 0.8:
                if trans_type == "paper_flash":
                    post_steps.append("eq=brightness='if(lt(t,0.067),0.22,0)':eval=frame")
                elif trans_type == "blink_cut":
                    post_steps.append(f"fade=t=in:st=0:d={blink_sec:.4f}")

            cmd_inputs = ["-i", str(clip)]
            cur_label = "[base]"
            extra_chains: List[str] = []

            if post_steps:
                extra_chains.append(f"{cur_label}{','.join(post_steps)}[graded]")
                cur_label = "[graded]"

            # Directional torn-kraft wipe strip stepped on 8fps ticks across cut (zero duration drift!)
            next_in_idx = 1
            if idx > 0 and trans_type in ("whip_left", "whip_right") and target_sec > 0.6:
                wipe_idx = next_in_idx
                next_in_idx += 1
                cmd_inputs.extend(["-loop", "1", "-t", f"{target_sec:.3f}", "-i", str(wipe_strip_png)])
                qt_wipe = f"(floor(t*{sm_fps})/{sm_fps})"
                if trans_type == "whip_left":
                    x_expr = f"if(lt(t,0.18),-380+(2300*({qt_wipe}/0.18)),2020)"
                else:
                    x_expr = f"if(lt(t,0.18),1920-(2300*({qt_wipe}/0.18)),-480)"
                extra_chains.append(f"{cur_label}[{wipe_idx}:v]overlay=x='{x_expr}':y=0:shortest=1[wiped]")
                cur_label = "[wiped]"

            # Grounded Stat Stamp badge on peak beats (~20-30% of scenes)
            if stat_callout and target_sec >= 1.2:
                stamp_png = _render_stat_stamp_png(stat_callout, work_dir / f"stamp_{idx:03d}.png", seed=seed + idx)
                temp_files.append(stamp_png)
                st_idx = next_in_idx
                next_in_idx += 1
                cmd_inputs.extend(["-loop", "1", "-t", f"{target_sec:.3f}", "-i", str(stamp_png)])
                st_enter = min(0.55, target_sec * 0.25)
                st_exit = max(st_enter + 0.5, target_sec - 0.08)
                x_pos = "W-w-88" if idx % 2 == 0 else "88"
                extra_chains.append(
                    f"{cur_label}[{st_idx}:v]overlay=x={x_pos}:y=84:enable='between(t,{st_enter:.3f},{st_exit:.3f})':shortest=1[stamped]"
                )
                cur_label = "[stamped]"

            extra_chains.append(f"{cur_label}format=yuv420p[vout]")
            full_fc = prep_chain + ";" + ";".join(extra_chains)

            cmd_seg = [
                ffmpeg_bin, "-y",
                *cmd_inputs,
                "-filter_complex", full_fc,
                "-map", "[vout]",
                "-t", f"{target_sec:.3f}",
                "-an",
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "19",
                "-g", "30",
                "-keyint_min", "30",
                "-video_track_timescale", "30000",
                "-r", "30",
                str(seg_mp4),
            ]
            subprocess.run(cmd_seg, capture_output=True, check=True, timeout=240)
            normalized_clips.append(seg_mp4)

            # 3-hit tactile Foley schedule per beat (entry whoosh/paper + mid dissection snap + optional stamp thud)
            foley_cues.append({
                "scene_id": f"SCENE_{idx + 1:02d}",
                "cue_idx": len(foley_cues),
                "prop": "paper",
                "sfx_kind": "loupe_whoosh" if trans_type in ("whip_left", "whip_right") else "paper_fold",
                "time_sec": round(cum_start + 0.03, 3),
            })
            if target_sec >= 1.6:
                foley_cues.append({
                    "scene_id": f"SCENE_{idx + 1:02d}",
                    "cue_idx": len(foley_cues),
                    "prop": "caliper",
                    "sfx_kind": "caliper_click" if idx % 2 == 0 else "paper_fold",
                    "time_sec": round(cum_start + min(1.25, target_sec * 0.44), 3),
                })
            if stat_callout and target_sec >= 1.2:
                foley_cues.append({
                    "scene_id": f"SCENE_{idx + 1:02d}",
                    "cue_idx": len(foley_cues),
                    "prop": "stamp",
                    "sfx_kind": "stamp_thud",
                    "time_sec": round(cum_start + min(0.55, target_sec * 0.25), 3),
                })

            cum_start += target_sec

        total_dur = round(sum(max(0.5, float(d)) for d in scene_durations), 3)
        concat_list = work_dir / "concat.txt"
        concat_vid = work_dir / "concat_silent.mp4"
        temp_files.extend([concat_list, concat_vid])
        concat_list.write_text(
            "\n".join(f"file '{p.resolve().as_posix()}'" for p in normalized_clips) + "\n",
            encoding="utf-8",
        )
        subprocess.run(
            [
                ffmpeg_bin, "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "19",
                "-g", "30",
                "-r", "30",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                str(concat_vid),
            ],
            capture_output=True, check=True, timeout=240,
        )

        # Optional subtitle burn ONLY when explicitly enabled (disabled by default per Hh0zvOU1eeE clean aesthetic)
        master_vid = concat_vid
        if burn_subtitles and ass_subtitles and Path(ass_subtitles).exists():
            sub_vid = work_dir / "concat_subbed.mp4"
            temp_files.append(sub_vid)
            ass_posix = Path(ass_subtitles).resolve().as_posix().replace(":", r"\:")
            subprocess.run(
                [
                    ffmpeg_bin, "-y",
                    "-i", str(concat_vid),
                    "-vf", f"ass='{ass_posix}'",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
                    "-pix_fmt", "yuv420p", "-an",
                    str(sub_vid),
                ],
                capture_output=True, check=True, timeout=300,
            )
            master_vid = sub_vid

        # Build trimmed voiceover + procedural BGM pulse bed + multi-hit paper Foley cues -> normalized AAC
        voice_trim = work_dir / "voice_trim.wav"
        mix_wav = work_dir / "mix_raw.wav"
        norm_m4a = work_dir / "audio_master.m4a"
        temp_files.extend([voice_trim, mix_wav, norm_m4a])

        fade_st = max(0.0, total_dur - 0.14)
        subprocess.run(
            [
                ffmpeg_bin, "-y",
                "-i", str(voice_path),
                "-t", f"{total_dur:.3f}",
                "-af", f"afade=t=out:st={fade_st:.3f}:d=0.14",
                "-ar", "48000", "-ac", "1", "-c:a", "pcm_s16le",
                str(voice_trim),
            ],
            capture_output=True, check=True, timeout=120,
        )

        effective_bgm = Path(bgm_path) if (bgm_path and Path(bgm_path).exists()) else None
        if effective_bgm is None:
            synth_bed = _synthesize_doc_pulse_bed_wav(work_dir / "doc_pulse_bed.wav", total_dur + 0.5, seed=seed)
            temp_files.append(synth_bed)
            effective_bgm = synth_bed

        ff_inputs, foley_graph = build_procedural_foley_inputs_and_filter(
            foley_cues=foley_cues,
            duration_sec=total_dur,
            seed=seed,
            voice_input_idx=0,
        )
        bgm_gain = round(10.0 ** (float(bgm_db) / 20.0), 4)
        bgm_idx = 1 + (len(ff_inputs) // 4)
        full_inputs = ["-i", str(voice_trim), *ff_inputs, "-stream_loop", "-1", "-i", str(effective_bgm)]
        if foley_graph:
            base_graph = foley_graph.replace("[aout]", "[vfx]")
            full_graph = (
                f"{base_graph};[{bgm_idx}:a]aresample=48000,aformat=channel_layouts=mono,"
                f"volume={bgm_gain},atrim=0:{total_dur:.3f}[bgm];"
                f"[vfx][bgm]amix=inputs=2:normalize=0:duration=first[aout]"
            )
        else:
            full_graph = (
                f"[0:a]aresample=48000[v0];[{bgm_idx}:a]aresample=48000,"
                f"volume={bgm_gain},atrim=0:{total_dur:.3f}[bgm];"
                f"[v0][bgm]amix=inputs=2:normalize=0:duration=first[aout]"
            )

        subprocess.run(
            [
                ffmpeg_bin, "-y",
                *full_inputs,
                "-filter_complex", full_graph,
                "-map", "[aout]",
                "-ar", "48000", "-c:a", "pcm_s16le",
                str(mix_wav),
            ],
            capture_output=True, check=True, timeout=180,
        )

        _encode_normalized_aac(ffmpeg_bin, mix_wav, norm_m4a, target_i=-16.0, target_tp=-3.0, limiter_db=-3.0)
        measured = measure_ebur128_loudness(norm_m4a)
        if measured["true_peak_dbtp"] > -2.1:
            overshoot = measured["true_peak_dbtp"] - (-2.6)
            backoff_lim = max(-6.5, min(-3.2, -3.0 - overshoot))
            _encode_normalized_aac(ffmpeg_bin, mix_wav, norm_m4a, target_i=-16.0, target_tp=-3.8, limiter_db=backoff_lim)
            measured = measure_ebur128_loudness(norm_m4a)

        subprocess.run(
            [
                ffmpeg_bin, "-y",
                "-i", str(master_vid),
                "-i", str(norm_m4a),
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-c:v", "copy",
                "-c:a", "copy",
                "-movflags", "+faststart",
                str(final_output),
            ],
            capture_output=True, check=True, timeout=180,
        )

        chapters = _build_ground_truth_chapters(scenes_meta or [], total_dur)
        chapters_output.write_text("\n".join(chapters) + "\n", encoding="utf-8")

        return {
            "final_video_path": str(final_output),
            "duration_sec": total_dur,
            "duration_in_frames": int(round(total_dur * fps)),
            "fps": fps,
            "stopmotion_fps": sm_fps,
            "watermark_overscan_ratio": _WATERMARK_SAFE_OVERSCAN_RATIO,
            "delogo_cleaned_scenes": delogo_cleaned_scenes,
            "luma_corrected_scenes": luma_corrected,
            "foley_cue_count": len(foley_cues),
            "size_bytes": final_output.stat().st_size,
            "loudness": measured,
            "chapters": chapters,
        }
    finally:
        for tp in temp_files:
            if tp.exists():
                tp.unlink(missing_ok=True)
        if work_dir.exists() and not any(work_dir.iterdir()):
            work_dir.rmdir()
