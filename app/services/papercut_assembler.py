#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""app/services/papercut_assembler.py — Hh0zvOU1eeE Stop-Motion Diorama FFmpeg Assembler.

Assembles generated 16:9 Google Flow I2V diorama clips trimmed crisply to measured
sentence/beat boundaries with selective Blink transitions, 60% film Vignette,
ducked warm documentary ambient/BGM bed, subtle paper ASMR rustle cues, and
strict post-AAC EBU R128 broadcast compliance (-16.0 LUFS, <= -2.0 dBTP).
"""

from __future__ import annotations

import logging
import subprocess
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


def _build_ground_truth_chapters(
    scenes_meta: List[Dict[str, Any]],
    total_dur: float,
) -> List[str]:
    """Builds YouTube chapter timestamps strictly bounded within [0, total_dur)."""
    if not scenes_meta or total_dur <= 1.0:
        return ["00:00 - Intro"]

    # Sample up to 5 evenly spaced chapter anchors respecting >= 10s spacing
    anchors: List[tuple[float, str]] = [(0.0, str(scenes_meta[0].get("headline") or scenes_meta[0].get("hero_object") or "Intro"))]
    last_t = 0.0
    step = max(1, len(scenes_meta) // 4)
    for idx in range(step, len(scenes_meta), step):
        sc = scenes_meta[idx]
        t_s = float(sc.get("start") or 0.0)
        if t_s >= last_t + 10.0 and t_s <= total_dur - 4.0:
            label = str(sc.get("headline") or sc.get("hero_object") or f"Part {len(anchors) + 1}").strip()
            anchors.append((t_s, label[:48]))
            last_t = t_s

    if len(anchors) < 3 and len(scenes_meta) >= 3:
        anchors = [(0.0, str(scenes_meta[0].get("headline") or "Part 1")[:48])]
        for frac in (0.35, 0.70):
            cand_t = round(total_dur * frac, 1)
            sc_idx = min(len(scenes_meta) - 1, int(len(scenes_meta) * frac))
            if cand_t - anchors[-1][0] >= 10.0 and cand_t < total_dur - 3.0:
                anchors.append((cand_t, str(scenes_meta[sc_idx].get("headline") or f"Section {len(anchors) + 1}")[:48]))

    lines: List[str] = []
    for t_s, title in anchors:
        mm = int(t_s // 60)
        ss = int(t_s % 60)
        lines.append(f"{mm:02d}:{ss:02d} - {title}")
    return lines


def assemble_papercut_stopmotion_video(
    clip_paths: List[Path],
    scene_durations: List[float],
    voice_path: Path,
    final_output: Path,
    chapters_output: Path,
    scenes_meta: Optional[List[Dict[str, Any]]] = None,
    vignette_strength: float = 0.60,
    blink_frames: int = 2,
    bgm_path: Optional[Path] = None,
    bgm_db: float = -22.0,
    burn_subtitles: bool = False,
    ass_subtitles: Optional[Path] = None,
    seed: int = 42,
) -> Dict[str, Any]:
    """Assembles trimmed 1080p papercut clips with Blink cuts, 60% vignette, and broadcast audio."""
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
    blink_sec = round(max(0, blink_frames) / fps, 4)
    # Vignette angle tuned for ~60% edge shading while preserving bright subject center
    vig_clamped = max(0.0, min(1.0, float(vignette_strength)))
    vig_filter = f"vignette=angle=PI/{(5.4 - 1.3 * vig_clamped):.2f}:eval=init" if vig_clamped > 0.05 else ""

    normalized_clips: List[Path] = []
    cum_start = 0.0
    foley_cues: List[Dict[str, Any]] = []

    try:
        for idx, (clip, raw_dur) in enumerate(zip(clip_paths, scene_durations)):
            target_sec = max(0.5, float(raw_dur))
            clip_dur = _probe_clip_duration(ffmpeg_bin, Path(clip))
            seg_mp4 = work_dir / f"beat_{idx:03d}.mp4"
            temp_files.append(seg_mp4)

            post_vf = [
                f"trim=duration={target_sec:.3f}",
                "setpts=PTS-STARTPTS",
            ]
            if vig_filter:
                post_vf.append(vig_filter)

            # Selective Blink transition at beat switches (~every 2nd scene) mimicking stop-motion frame snap
            if blink_sec > 0.0 and target_sec > 0.8:
                if idx > 0 and idx % 2 == 1:
                    post_vf.append(f"fade=t=in:st=0:d={blink_sec:.4f}")
                if idx < len(clip_paths) - 1 and idx % 2 == 0:
                    st_out = max(0.0, target_sec - blink_sec)
                    post_vf.append(f"fade=t=out:st={st_out:.4f}:d={blink_sec:.4f}")

            # Studio stop-motion lamp micro-breathing + subtle cardstock grain preserves living-paper vitality
            post_vf.extend(["eq=brightness='0.012*sin(2*PI*t/0.55)':eval=frame", "noise=alls=3:allf=t+u", "format=yuv420p"])
            post_chain = ",".join(post_vf)

            if clip_dur < target_sec - 0.05 and clip_dur > 0.2:
                import math

                active_dur = max(1.0, round(clip_dur * 0.72, 3))
                repeats = max(2, min(10, int(math.ceil(target_sec / active_dur))))
                n_fwd = (repeats + 1) // 2
                n_rev = repeats // 2
                fwd_tags = "".join(f"[f{i}]" for i in range(n_fwd))
                rev_tags = "".join(f"[r{i}]" for i in range(n_rev))
                fwd_split = "[base]setpts=PTS-STARTPTS[f0]" if n_fwd == 1 else f"[base]split={n_fwd}{fwd_tags}"
                if n_rev == 1:
                    rev_split = "[revbase]reverse,setpts=PTS-STARTPTS[r0];"
                else:
                    rev_split = f"[revbase]reverse,setpts=PTS-STARTPTS,split={n_rev}{rev_tags};"
                seq_tags = "".join(f"[f{i // 2}]" if i % 2 == 0 else f"[r{i // 2}]" for i in range(repeats))
                filter_complex = (
                    "[0:v]scale=1920:1080:force_original_aspect_ratio=increase,"
                    f"crop=1920:1080,fps=30,trim=duration={active_dur:.3f},setpts=PTS-STARTPTS,split[base][revbase];"
                    f"{fwd_split};{rev_split}"
                    f"{seq_tags}concat=n={repeats}:v=1:a=0,{post_chain}[vout]"
                )
                cmd_seg = [
                    ffmpeg_bin, "-y",
                    "-i", str(clip),
                    "-filter_complex", filter_complex,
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
            else:
                vf_str = (
                    "scale=1920:1080:force_original_aspect_ratio=increase,"
                    f"crop=1920:1080,fps=30,{post_chain}"
                )
                cmd_seg = [
                    ffmpeg_bin, "-y",
                    "-i", str(clip),
                    "-vf", vf_str,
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

            if idx > 0:
                foley_cues.append({
                    "scene_id": f"SCENE_{idx + 1:02d}",
                    "cue_idx": idx,
                    "prop": "ledger",
                    "sfx_kind": "loupe_whoosh" if idx % 2 == 0 else "caliper_click",
                    "time_sec": round(cum_start, 3),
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

        # Build trimmed voiceover + optional BGM/roomtone + subtle ASMR paper rustle cues -> normalized AAC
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

        ff_inputs, foley_graph = build_procedural_foley_inputs_and_filter(
            foley_cues=foley_cues,
            duration_sec=total_dur,
            seed=seed,
            voice_input_idx=0,
        )
        if bgm_path and Path(bgm_path).exists():
            bgm_gain = round(10.0 ** (float(bgm_db) / 20.0), 4)
            bgm_idx = 1 + (len(ff_inputs) // 4)
            full_inputs = ["-i", str(voice_trim), *ff_inputs, "-stream_loop", "-1", "-i", str(bgm_path)]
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
        else:
            full_inputs = ["-i", str(voice_trim), *ff_inputs]
            if foley_graph:
                full_graph = foley_graph
            else:
                full_graph = "[0:a]aresample=48000[aout]"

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
