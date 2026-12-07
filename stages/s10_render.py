#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stages/s10_render.py — Stage S10: Remotion Post-Production Render (AVF-STAB-001).

Implements Stage Shape Standard. Assembles RemotionRenderProps and renders final.mp4.
"""

from __future__ import annotations

import json
import logging
import math
import os
import subprocess
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger("s10_render")

from core.config import RunContext
from core.contracts.render_props import KaraokeWord, RemotionRenderProps, SceneRenderProp
from core.contracts.stages import Provenance, StageArtifact, StageID
from core.gates import compute_file_sha256, emit_artifact
from tools.codemap.runtime import pipeline_stage
from vox.assemble import assemble_final_video


class MissingSubtitlesError(RuntimeError):
    """Raised when subtitles.ass is missing for final assembly."""
    pass


class MissingClipsError(RuntimeError):
    """Raised when video clips are missing or invalid for final assembly."""
    pass


class MissingAudioError(RuntimeError):
    """Raised when audio narration track is missing or invalid."""
    pass


STAGE: StageID = StageID.S10_RENDER


@pipeline_stage(
    id="s10_render",
    order=10,
    name="Vox Tactile Compositor Final Assembly",
    input_model="StageArtifact",
    output_model="StageArtifact",
    triggers=["stage:s08_video_gen", "stage:s09_voice_tts"],
    upstream=["s08_video_gen", "s09_voice_tts"],
    downstream=["s11_qc"],
    artifacts=["runs/{run_id}/10_render/final.mp4"],
    verify_cmds=["python -m orchestrator.run_pipeline --only s10_render --profile e2e_min"]
)
def run(ctx: RunContext) -> StageArtifact:
    """Executes Stage S10: Remotion Master Video Render with fail-closed failure invalidation."""
    start_ts = time.time()
    target_art_file = ctx.paths.artifact_file(STAGE.value) if hasattr(ctx, "paths") and hasattr(ctx.paths, "artifact_file") else None
    try:
        return _run_stage_s10_internal(ctx, start_ts)
    except Exception as render_err:
        if target_art_file and target_art_file.exists():
            try:
                target_art_file.unlink()
            except OSError as unlink_err:
                logger.debug(f"[s10_render] Failure artifact unlink notice: {unlink_err}")
            if target_art_file.exists():
                try:
                    target_art_file.write_text(json.dumps({"status": "failed", "stage": STAGE.value, "error": str(render_err)}), encoding="utf-8")
                except OSError as write_err:
                    logger.debug(f"[s10_render] Failure artifact overwrite notice: {write_err}")
                if target_art_file.exists():
                    raise RuntimeError(f"Stage S10 fail-closed: Unable to unlink or invalidate stale artifact at '{target_art_file}'") from render_err
        raise

def _build_and_save_remotion_props(
    ctx: RunContext,
    clips: list[dict],
    audio_file: str,
    subtitles: list,
    audio_duration_sec: float = 0.0,
    scene_narrations: Optional[dict[str, str]] = None,
) -> tuple[RemotionRenderProps, Path, list[SceneRenderProp]]:
    """Assembles RemotionRenderProps and writes remotion_props.json."""
    fps = ctx.config.render.fps
    scene_props: list[SceneRenderProp] = []

    audio_dur = float(audio_duration_sec) if audio_duration_sec and audio_duration_sec > 0.0 else 0.0
    if audio_dur <= 0.0 and audio_file and Path(audio_file).exists():
        try:
            import wave
            with wave.open(str(audio_file), "rb") as wf:
                audio_dur = wf.getnframes() / float(wf.getframerate())
        except (wave.Error, EOFError, OSError) as _wave_err:
            logger.debug(f"[s10_render] Wave duration probe skipped: {_wave_err}")

    raw_total_sec = sum(cl.get("duration_sec", 6.0) for cl in clips) if clips else 0.0
    target_total_sec = audio_dur if audio_dur > 0.0 else raw_total_sec
    scale = (target_total_sec / raw_total_sec) if (raw_total_sec > 0.0 and audio_dur > 0.0) else 1.0

    target_total_frames = int(round(target_total_sec * fps))
    accum_frames = 0
    cur_sec = 0.0

    for idx, cl in enumerate(clips):
        sc_id = cl.get("scene_id", f"SCENE_{idx+1:02d}")
        dur_sec = cl.get("duration_sec", 6.0)
        frames = int(round(dur_sec * scale * fps))
        sc_start_sec = cur_sec
        sc_end_sec = cur_sec + (frames / fps if fps > 0 else dur_sec)
        cur_sec = sc_end_sec
        accum_frames += frames

        # Map subtitles for this scene with exact relative timestamps (Rule 120 & 135)
        sc_words: list[KaraokeWord] = []
        for w in subtitles:
            w_start = float(w.get("start", 0.0))
            w_end = float(w.get("end", 0.0))
            if w_end > sc_start_sec and w_start < sc_end_sec:
                rel_start = max(0.0, w_start - sc_start_sec)
                rel_end = max(rel_start + 0.05, w_end - sc_start_sec)
                sc_words.append(KaraokeWord(
                    word=str(w.get("word", "")),
                    start=round(rel_start, 3),
                    end=round(rel_end, 3),
                    start_ms=round(rel_start * 1000.0, 1),
                    end_ms=round(rel_end * 1000.0, 1),
                ))

        sc_narration = None
        if scene_narrations:
            sc_narration = scene_narrations.get(sc_id) or scene_narrations.get(str(idx + 1))
        if not sc_narration and cl.get("narration"):
            sc_narration = cl.get("narration")

        # Resolve Master Sheet 3-Layer assets if available
        seeds_dir = ctx.paths.composite_seeds_dir if hasattr(ctx.paths, "composite_seeds_dir") else ctx.paths.root / "composite_seeds"
        bg_cand = seeds_dir / f"stage_{sc_id.lower()}.png"
        hero_cand = seeds_dir / f"hero_{sc_id.lower()}.png"
        supp_cand = seeds_dir / f"supp_{sc_id.lower()}.png"

        scene_props.append(SceneRenderProp(
            scene_id=sc_id,
            duration_in_frames=frames,
            video_clip_path=cl.get("file_path", ""),
            audio_path=audio_file,
            subtitles=sc_words,
            render_mode=cl.get("render_mode") or "vox_native",
            narration=sc_narration,
            headline=cl.get("headline"),
            background_desk_path=str(bg_cand) if bg_cand.exists() else None,
            hero_cutout_path=str(hero_cand) if hero_cand.exists() else None,
            supporting_cutout_paths=[str(supp_cand)] if supp_cand.exists() else [],
            stop_motion_fps=12,
        ))

    if scene_props and target_total_frames > 0 and accum_frames != target_total_frames:
        diff = target_total_frames - accum_frames
        scene_props[-1].duration_in_frames = max(1, scene_props[-1].duration_in_frames + diff)
        accum_frames = target_total_frames

    total_frames = max(accum_frames, 30)

    target_w = 1920
    target_h = 1080
    if ctx.preset and getattr(ctx.preset, "resolution", None):
        target_w = ctx.preset.resolution.width
        target_h = ctx.preset.resolution.height
    elif ctx.config and getattr(ctx.config, "render", None):
        target_w = ctx.config.render.width
        target_h = ctx.config.render.height

    # Assemble RemotionRenderProps
    render_props = RemotionRenderProps(
        episode_id=ctx.run_id,
        title=f"Episode {ctx.run_id}",
        fps=fps,
        width=target_w,
        height=target_h,
        duration_in_frames=total_frames,
        scenes=scene_props,
        bgm_volume=ctx.config.render.bgm_volume,
        preset=getattr(ctx.preset, "name", None) if ctx.preset else None,
    )

    # Save props file for Remotion
    props_file = ctx.paths.root / "remotion_props.json"
    props_file.write_text(render_props.model_dump_json(indent=2), encoding="utf-8")
    return render_props, props_file, scene_props


def _probe_existing_final_video(final_mp4: Path) -> bool:
    """Probes existing final.mp4 for valid video/audio streams and non-zero duration."""
    if not final_mp4.exists():
        return False
    try:
        from vox.qa.gates import probe_media_file
        probe_data = probe_media_file(final_mp4)
        streams = probe_data.get("streams", [])
        has_video = any(s.get("codec_type") == "video" for s in streams)
        has_audio = any(s.get("codec_type") == "audio" for s in streams)
        dur = float(probe_data.get("format", {}).get("duration", 0.0))
        return bool(has_video and has_audio and dur > 0.0)
    except Exception as _probe_err:
        logger.debug(f"[s10_render] Existing final.mp4 probe invalid or failed ({_probe_err}), will render fresh output")
        return False


def _validate_rendered_clips(ctx: RunContext, clips: list[dict]) -> list[Path]:
    """Validates presence, non-empty sizes, and motion deltas for all declared clips."""
    if not clips:
        raise MissingClipsError("Stage S10 requires declared S8 video clips, but clips list is empty")

    clip_paths: list[Path] = []
    invalid_clip_indices: list[int] = []
    from stages.s08_video_gen import StaticFreezeFrameError, validate_video_motion_temporal_delta

    print(f"[s10_render] Auditing motion on {len(clips)} declared clips...", flush=True)
    for idx, cl in enumerate(clips):
        fp = cl.get("file_path")
        if not fp or not Path(fp).exists() or Path(fp).stat().st_size <= 100:
            invalid_clip_indices.append(idx)
        else:
            p = Path(fp)
            if not ctx.dry_run:
                try:
                    validate_video_motion_temporal_delta(p)
                except StaticFreezeFrameError as motion_err:
                    logger.error(f"[s10_render] Clip at index {idx} ({p.name}) failed motion audit: {motion_err}")
                    invalid_clip_indices.append(idx)
                except Exception as probe_err:
                    logger.warning(f"[s10_render] Notice probing motion on clip {p.name}: {probe_err}")
            clip_paths.append(p)
        if (idx + 1) % 30 == 0 or idx == len(clips) - 1:
            print(f"[s10_render] Audited {idx + 1}/{len(clips)} clips...", flush=True)

    if invalid_clip_indices:
        raise MissingClipsError(
            f"Stage S10 requires all declared S8 video clips to be valid and >100B. "
            f"Found {len(invalid_clip_indices)} invalid clip(s) at index/indices {invalid_clip_indices} "
            f"(declared: {len(clips)}, valid: {len(clip_paths)})"
        )
    return clip_paths


def _find_remotion_cli(repo_root: Optional[Path] = None) -> Optional[list[str]]:
    """Detects Remotion CLI command if available on VPS or local system."""
    import shutil
    try:
        remotion_vps = Path("/root/video_factory/remotion/node_modules/.bin/remotion")
        if remotion_vps.is_file() and os.access(str(remotion_vps), os.X_OK):
            return [str(remotion_vps)]
    except (PermissionError, OSError) as _vps_err:
        logger.debug("VPS Remotion CLI probe error: %s", _vps_err)

    if repo_root:
        try:
            local_cand = repo_root / "remotion" / "node_modules" / ".bin" / "remotion"
            if local_cand.is_file() and os.access(str(local_cand), os.X_OK):
                return [str(local_cand)]
            local_cmd = repo_root / "remotion" / "node_modules" / ".bin" / "remotion.cmd"
            if local_cmd.is_file():
                return [str(local_cmd)]
        except (PermissionError, OSError) as _loc_err:
            logger.debug("Local Remotion CLI probe error: %s", _loc_err)

    if shutil.which("remotion"):
        return ["remotion"]
    return None


def _render_vox_native_scene_clips(
    ctx: RunContext,
    scene_props: list[SceneRenderProp],
    fps: float = 30.0,
    s5_scenes: Optional[list[dict]] = None,
) -> list[Path]:
    """Renders 2.5D CSS parallax scene clips with continuous camera motion and 12fps stop-motion rhythm."""
    from PIL import Image, ImageDraw

    from app.services.master_scene_sheet import build_dynamic_scene_manifest
    from vox.compositor import render_master_vox_scene

    rendered_clips: list[Path] = []
    render_temp_dir = ctx.paths.root / "vox_rendered_clips"
    render_temp_dir.mkdir(parents=True, exist_ok=True)

    seeds_dir = ctx.paths.composite_seeds_dir if hasattr(ctx.paths, "composite_seeds_dir") else ctx.paths.root / "composite_seeds"

    # Load master sheet bundles if available
    bundles: dict[str, Any] = {}
    ms_manifest_file = ctx.paths.root / "master_sheets" / "master_sheet_manifest.json"
    if ms_manifest_file.exists():
        try:
            ms_json = json.loads(ms_manifest_file.read_text(encoding="utf-8"))
            bundles = ms_json.get("master_sheet_bundles", {})
        except Exception as _ms_err:
            logger.debug(f"[s10_render] Notice loading master_sheet_manifest: {_ms_err}")

    s5_map: dict[str, dict] = {}
    if s5_scenes:
        for sc in s5_scenes:
            if isinstance(sc, dict) and sc.get("scene_id"):
                s5_map[sc["scene_id"]] = sc

    for idx, sc in enumerate(scene_props):
        clip_out = render_temp_dir / f"vox_clip_{sc.scene_id.lower()}.mp4"
        dur_sec = max(1.0, sc.duration_in_frames / fps)

        # 1. Resolve Story-Specific Master Scene Manifest
        sc_manifest = bundles.get(sc.scene_id)
        sc_raw = s5_map.get(sc.scene_id, {})
        if not sc_manifest:
            sc_manifest = sc_raw.get("master_scene_manifest")
        if not sc_manifest:
            m_obj = build_dynamic_scene_manifest(
                scene_id=sc.scene_id,
                narration=sc.narration or sc_raw.get("narration") or f"Scene {idx+1}",
                headline=sc.headline or sc_raw.get("headline") or "FORENSIC FOCUS",
                duration_sec=dur_sec,
            )
            sc_manifest = m_obj.model_dump() if hasattr(m_obj, "model_dump") else m_obj.dict()

        # 2. Resolve Background Desk (#F4F1EA)
        bg_cand = seeds_dir / f"stage_{sc.scene_id.lower()}.png"
        comp_cand = seeds_dir / f"composite_{sc.scene_id.lower()}.png"
        bg_path = bg_cand if bg_cand.exists() else (comp_cand if comp_cand.exists() else None)

        if not bg_path or not bg_path.exists():
            bg_path = render_temp_dir / f"paper_desk_{sc.scene_id.lower()}.png"
            if not bg_path.exists():
                canvas = Image.new("RGB", (2400, 1350), (244, 241, 234))  # #F4F1EA
                draw = ImageDraw.Draw(canvas)
                draw.rectangle([20, 20, 2380, 1330], outline=(201, 187, 156), width=3)
                canvas.save(str(bg_path), format="PNG")

        # 3. Resolve Layer 2 Modular Cutouts (Hero + Tool + Supporting Documents)
        fg_map: dict[str, Path] = {}

        # Hero cutout
        hero_cand = seeds_dir / f"hero_{sc.scene_id.lower()}.png"
        if hero_cand.exists():
            fg_map["hero"] = hero_cand
            fg_map[f"hero_{sc.scene_id.lower()}"] = hero_cand
        else:
            hero_doc = render_temp_dir / f"card_{sc.scene_id.lower()}.png"
            if not hero_doc.exists():
                card = Image.new("RGBA", (700, 950), (255, 255, 255, 255))
                c_draw = ImageDraw.Draw(card)
                c_draw.rectangle([10, 10, 690, 940], outline=(26, 26, 26), width=3)
                c_draw.text((40, 50), sc.headline or f"EXHIBIT // {sc.scene_id}", fill=(182, 46, 31))
                card.save(str(hero_doc), format="PNG")
            fg_map["hero"] = hero_doc
            fg_map[f"hero_{sc.scene_id.lower()}"] = hero_doc

        # Tool cutout
        tool_cand = seeds_dir / f"tool_{sc.scene_id.lower()}.png"
        if tool_cand.exists():
            fg_map["tool"] = tool_cand
            fg_map[f"tool_{sc.scene_id.lower()}"] = tool_cand
        else:
            tool_doc = render_temp_dir / f"tool_{sc.scene_id.lower()}.png"
            if not tool_doc.exists():
                t_card = Image.new("RGBA", (400, 300), (255, 255, 255, 255))
                t_draw = ImageDraw.Draw(t_card)
                t_draw.rectangle([6, 6, 394, 294], outline=(201, 187, 156), width=2)
                t_draw.text((25, 30), "PROP // TOOL", fill=(26, 26, 26))
                t_card.save(str(tool_doc), format="PNG")
            fg_map["tool"] = tool_doc
            fg_map[f"tool_{sc.scene_id.lower()}"] = tool_doc

        # Supporting cutouts (court records, bills of lading, invoices, stamps)
        supp_cand = seeds_dir / f"supp_{sc.scene_id.lower()}.png"
        if supp_cand.exists():
            fg_map["supp"] = supp_cand
            fg_map[f"supp_{sc.scene_id.lower()}"] = supp_cand
        else:
            supp_doc = render_temp_dir / f"supp_{sc.scene_id.lower()}.png"
            if not supp_doc.exists():
                sp_card = Image.new("RGBA", (500, 700), (255, 255, 255, 255))
                sp_draw = ImageDraw.Draw(sp_card)
                sp_draw.rectangle([6, 6, 494, 694], outline=(26, 26, 26), width=2)
                sp_draw.text((25, 30), "DOCUMENT // RECORD", fill=(51, 65, 85))
                sp_card.save(str(supp_doc), format="PNG")
            fg_map["supp"] = supp_doc
            fg_map[f"supp_{sc.scene_id.lower()}"] = supp_doc

        # Support specific supporting cutout IDs from manifest
        l2_data = sc_manifest.get("layer_2_midground") or {}
        for s_item in l2_data.get("supporting_cutouts", []):
            s_id = s_item.get("item_id")
            if s_id and s_id not in fg_map:
                fg_map[s_id] = fg_map["supp"]

        # 4. Render Master Vox Scene Clip with 2.5D Parallax, Continuous Camera Motion, and 12fps Stop-Motion Rhythm
        render_master_vox_scene(
            scene_manifest=sc_manifest,
            bg_path=bg_path,
            fg_map=fg_map,
            out_clip=clip_out,
            duration_sec=dur_sec,
            fps=int(round(fps)),
        )
        rendered_clips.append(clip_out)

    return rendered_clips


def _call_assemble_final_video(
    clip_paths: Optional[list[Path]],
    audio_wav: Path,
    ass_subtitles: Path,
    final_output: Path,
    scene_durations: Optional[list[float]] = None,
    silent_video: Optional[Path] = None,
) -> Path:
    """Invokes assemble_final_video respecting its parameter signature."""
    import inspect
    sig = inspect.signature(assemble_final_video)
    kwargs = {}
    if "scene_durations" in sig.parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
        if scene_durations is not None:
            kwargs["scene_durations"] = scene_durations
    if "silent_video" in sig.parameters or any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values()):
        if silent_video is not None:
            kwargs["silent_video"] = silent_video
    return assemble_final_video(clip_paths, audio_wav, ass_subtitles, final_output, **kwargs)


def _validate_and_assemble_video(
    ctx: RunContext,
    clips: list[dict],
    audio_file: str,
    s9_data: dict,
    final_mp4: Path,
    scene_props: Optional[list[SceneRenderProp]] = None,
    fps: float = 30.0,
    props_file: Optional[Path] = None,
    s5_scenes: Optional[list[dict]] = None,
) -> None:
    """Validates inputs and calls assemble_final_video using Remotion, Vox Parallax, or declared clips."""
    if not audio_file or not Path(audio_file).exists() or Path(audio_file).stat().st_size < 100:
        raise MissingAudioError(f"Stage S10 requires valid audio narration file from S9, got '{audio_file}'")

    # Source subtitles path strictly from S9 payload contract (Rule 125 & Boss Item 5)
    s9_sub_path = s9_data.get("payload", {}).get("subtitles_file")
    if not s9_sub_path:
        raise MissingSubtitlesError("Stage S10 requires canonical 'subtitles_file' key in S9 payload contract")

    ass_file = ctx.paths.resolve_subtitles_path(s9_sub_path)
    if not ass_file.exists() or ass_file.stat().st_size == 0:
        raise MissingSubtitlesError(f"Stage S10 requires valid subtitles file at '{ass_file}'")

    # [Papercut Stop-Motion Track (Hh0zvOU1eeE)]
    pc_plan_path = ctx.paths.root / "papercut_plan.json"
    is_papercut = bool(
        (ctx.preset and getattr(ctx.preset, "name", "") == "papercut_stopmotion")
        or pc_plan_path.exists()
    )
    if is_papercut and pc_plan_path.exists():
        from app.services.papercut_assembler import assemble_papercut_stopmotion_video

        pc_doc = json.loads(pc_plan_path.read_text(encoding="utf-8"))
        pc_scenes = pc_doc.get("scenes") or []
        clip_paths = _validate_rendered_clips(ctx, clips)
        if len(clip_paths) < len(pc_scenes):
            raise MissingClipsError(
                f"Stage S10 papercut mismatch: {len(clip_paths)} verified clips < {len(pc_scenes)} planned scenes"
            )
        clip_paths = clip_paths[: len(pc_scenes)]
        scene_durations = [float(sc.get("duration_sec") or 4.0) for sc in pc_scenes]
        burn_subs = (
            bool(getattr(ctx, "burn_subtitles", False))
            or bool(getattr(ctx.preset, "burn_subtitles", False))
            or bool(pc_doc.get("burn_subtitles", False))
        )
        assemble_papercut_stopmotion_video(
            clip_paths=clip_paths,
            scene_durations=scene_durations,
            voice_path=Path(audio_file),
            final_output=final_mp4,
            chapters_output=ctx.paths.final_render_dir / "chapters.txt",
            scenes_meta=pc_scenes,
            vignette_strength=float(pc_doc.get("vignette_strength", 0.58)),
            blink_frames=int(pc_doc.get("blink_transition_frames", 2)),
            bgm_db=float(pc_doc.get("bgm_db", -22.0)),
            burn_subtitles=burn_subs,
            ass_subtitles=ass_file,
            seed=int(pc_doc.get("seed", 42)),
            stopmotion_fps=int(pc_doc.get("stopmotion_fps", 8)),
            enable_stat_stamps=bool(pc_doc.get("enable_stat_stamps", False)),
        )
        return

    # [FT-303] Check for Papertrails Master 3D Video -> lossless video copy + procedural Foley SFX + two-pass EBU R128
    pt_master = ctx.paths.root / "master_papertrails.mp4"
    if pt_master.exists() and pt_master.stat().st_size > 1000:
        from vox.ffmpeg_utils import (
            build_twopass_loudnorm_filter,
            get_ffmpeg_binary,
            mix_papertrails_foley_sfx,
        )

        final_mp4.parent.mkdir(parents=True, exist_ok=True)
        ffmpeg_bin = get_ffmpeg_binary()
        tl_path = ctx.paths.root / "timeline.json"
        foley_cues: list[dict] = []
        tl_seed = 42
        tl_dur = 0.0
        if tl_path.exists():
            try:
                tl_json = json.loads(tl_path.read_text(encoding="utf-8"))
                foley_cues = list(tl_json.get("foley_cues") or [])
                tl_seed = int(tl_json.get("seed", 42))
                tl_dur = float(tl_json.get("duration") or 0.0)
            except (OSError, json.JSONDecodeError, ValueError) as _tl_err:
                logger.warning(f"[s10_render] Could not load timeline.json foley_cues: {_tl_err}")

        voice_src = Path(audio_file)
        if foley_cues and voice_src.exists() and tl_dur > 0:
            mixed_audio = ctx.paths.root / "audio" / "papertrails_foley_mix.m4a"
            logger.info(
                f"[s10_render] Mixing {len(foley_cues)} procedural Foley SFX cues + EBU R128 (-16.0 LUFS, TP <= -2.0 dBTP)..."
            )
            mix_papertrails_foley_sfx(
                voice_path=voice_src,
                output_audio=mixed_audio,
                foley_cues=foley_cues,
                duration_sec=tl_dur,
                target_i=-16.0,
                target_tp=-3.0,
                seed=tl_seed,
            )
            cmd_mux = [
                ffmpeg_bin, "-y",
                "-i", str(pt_master),
                "-i", str(mixed_audio),
                "-map", "0:v:0",
                "-map", "1:a:0",
                "-c:v", "copy",
                "-c:a", "copy",
                "-movflags", "+faststart",
                str(final_mp4),
            ]
            subprocess.run(cmd_mux, capture_output=True, check=True, timeout=180)
            return

        loudnorm_filter = build_twopass_loudnorm_filter(
            ffmpeg_bin, pt_master, target_i=-16.0, target_tp=-3.2, target_lra=7.0
        )
        logger.info(
            f"[s10_render] Establishing Papertrails 3D master ({pt_master.stat().st_size} bytes) with EBU R128 loudnorm..."
        )
        cmd_norm = [
            ffmpeg_bin, "-y",
            "-i", str(pt_master),
            "-map", "0:v:0",
            "-map", "0:a:0",
            "-c:v", "copy",
            "-af", f"{loudnorm_filter},alimiter=limit=0.69:level=false:attack=3:release=50",
            "-c:a", "aac",
            "-b:a", "256k",
            "-ar", "48000",
            "-movflags", "+faststart",
            str(final_mp4),
        ]
        subprocess.run(cmd_norm, capture_output=True, check=True, timeout=180)
        return

    # Check for Remotion CLI first (VPS or environment with Remotion installed)
    remotion_cmd = _find_remotion_cli(getattr(ctx.paths, "repo_root", None))
    remotion_silent_mp4 = final_mp4.parent / "remotion_silent_master.mp4"

    if remotion_cmd and props_file and props_file.exists():
        try:
            logger.info(f"[s10_render] Executing Remotion master render via {' '.join(remotion_cmd)}...")
            cmd_r = remotion_cmd + [
                "render", "src/index.tsx", "TwoLayerEpisode",
                str(remotion_silent_mp4),
                f"--props={props_file}",
                "--log=error",
                "--concurrency=3",
            ]
            remotion_cwd = (getattr(ctx.paths, "repo_root", None) or Path.cwd()) / "remotion"
            subprocess.run(cmd_r, cwd=str(remotion_cwd), check=True, timeout=600)
            if remotion_silent_mp4.exists() and remotion_silent_mp4.stat().st_size > 1000:
                _call_assemble_final_video(
                    clip_paths=None,
                    audio_wav=Path(audio_file),
                    ass_subtitles=ass_file,
                    final_output=final_mp4,
                    silent_video=remotion_silent_mp4,
                )
                return
        except Exception as _r_err:
            logger.warning(f"[s10_render] Notice during Remotion master render ({_r_err}), falling back to Vox motion assembly engine")

    # If scenes are vox_native (true Vox motion graphics mode), render via 2.5D Parallax Compositor!
    is_vox_native_pipeline = any(cl.get("render_mode") == "vox_native" for cl in clips) if clips else True
    if is_vox_native_pipeline and scene_props:
        logger.info(f"[s10_render] Rendering {len(scene_props)} scenes via Vox 2.5D Parallax motion engine...")
        clip_paths = _render_vox_native_scene_clips(ctx, scene_props, fps=fps, s5_scenes=s5_scenes)
        scene_durations = [sc.duration_in_frames / fps for sc in scene_props]
        _call_assemble_final_video(clip_paths, Path(audio_file), ass_file, final_mp4, scene_durations=scene_durations)
        return

    # If declared S8 clips are present (with file paths) and NOT vox_native, validate them fail-closed
    has_declared_s8_files = any(bool(cl.get("file_path")) for cl in clips)
    if has_declared_s8_files:
        clip_paths = _validate_rendered_clips(ctx, clips)
        scene_durations = [sc.duration_in_frames / fps for sc in scene_props] if scene_props else None
        _call_assemble_final_video(clip_paths, Path(audio_file), ass_file, final_mp4, scene_durations=scene_durations)
        return

    raise MissingClipsError("Stage S10 requires either declared S8 video clips or valid SceneRenderProps for Vox assembly")


def _parse_rational_fps(r_fps_str: str) -> float:
    """Parses rational or decimal frame rate string."""
    r_fps_str = r_fps_str.strip()
    try:
        if "/" in r_fps_str:
            num_str, den_str = r_fps_str.split("/", 1)
            num = float(num_str)
            den = float(den_str)
            if den <= 0.0 or not math.isfinite(num) or not math.isfinite(den):
                raise ValueError(f"Non-positive or non-finite rational components in '{r_fps_str}'")
            return num / den
        return float(r_fps_str)
    except Exception as rate_err:
        raise ValueError(f"Stage S10 fail-closed: Invalid r_frame_rate '{r_fps_str}': {rate_err}") from rate_err


def _reconcile_avg_fps(avg_fps_str: str | None, actual_fps: float) -> None:
    """Reconciles r_frame_rate with avg_frame_rate if present (Boss Round 10 Item 4)."""
    if avg_fps_str and isinstance(avg_fps_str, str) and avg_fps_str.strip() not in ("", "0/0"):
        try:
            if "/" in avg_fps_str:
                a_num, a_den = map(float, avg_fps_str.split("/", 1))
                if not math.isfinite(a_num) or not math.isfinite(a_den) or a_den <= 0.0:
                    raise ValueError(f"Non-positive or non-finite rational components in '{avg_fps_str}'")
                avg_fps = a_num / a_den
            else:
                avg_fps = float(avg_fps_str)
            if not math.isfinite(avg_fps) or avg_fps <= 0.0:
                raise ValueError(f"Non-positive or non-finite avg_frame_rate: {avg_fps}")
            if abs(actual_fps - avg_fps) > 0.1:
                raise ValueError(
                    f"Stage S10 fail-closed: Video r_frame_rate ({actual_fps:.2f}) contradicts avg_frame_rate ({avg_fps:.2f}) by > 0.1 fps"
                )
        except (ValueError, ZeroDivisionError) as avg_err:
            raise ValueError(f"Stage S10 fail-closed: Malformed or non-finite avg_frame_rate '{avg_fps_str}': {avg_err}") from avg_err


def _verify_measured_fps(v_st: dict[str, Any], final_mp4: Path, intended_fps: float) -> float:
    """Validates r_frame_rate and reconciles with avg_frame_rate and intended fps."""
    r_fps_str = v_st.get("r_frame_rate")
    if not r_fps_str or not isinstance(r_fps_str, str):
        raise ValueError(f"Stage S10 fail-closed: Master video '{final_mp4}' missing required 'r_frame_rate' telemetry")

    actual_fps = _parse_rational_fps(r_fps_str)
    if not math.isfinite(actual_fps) or actual_fps <= 0.0:
        raise ValueError(f"Stage S10 fail-closed: Measured video frame rate is non-finite or non-positive: {actual_fps}")

    _reconcile_avg_fps(v_st.get("avg_frame_rate"), actual_fps)

    if abs(actual_fps - intended_fps) > 0.1:
        raise ValueError(
            f"Stage S10 fail-closed: Measured video frame rate ({actual_fps:.2f} fps) deviates from "
            f"intended frame rate ({intended_fps} fps) by > 0.1 fps"
        )
    return actual_fps


def _verify_stream_durations(v_st: dict[str, Any], p_info: dict[str, Any], final_mp4: Path) -> float:
    """Verifies stream duration vs container duration cross-reconciliation."""
    s_dur_raw = v_st.get("duration")
    c_dur_raw = p_info.get("format", {}).get("duration")
    if s_dur_raw is None or str(s_dur_raw).strip() == "":
        raise ValueError(f"Stage S10 fail-closed: Master video '{final_mp4}' missing required stream duration")
    if c_dur_raw is None or str(c_dur_raw).strip() == "":
        raise ValueError(f"Stage S10 fail-closed: Master video '{final_mp4}' missing required container format duration")
    try:
        s_dur = float(s_dur_raw)
        c_dur = float(c_dur_raw)
    except (ValueError, TypeError) as dur_err:
        raise ValueError(f"Stage S10 fail-closed: Non-numeric duration in '{final_mp4}': {dur_err}") from dur_err

    if not math.isfinite(s_dur) or s_dur <= 0.0 or not math.isfinite(c_dur) or c_dur <= 0.0:
        raise ValueError(f"Stage S10 fail-closed: Master video '{final_mp4}' has non-positive or non-finite duration (stream={s_dur}, container={c_dur})")

    if abs(s_dur - c_dur) > 0.2:
        raise ValueError(
            f"Stage S10 fail-closed: Stream duration ({s_dur:.3f}s) contradicts container format duration ({c_dur:.3f}s) by > 0.2s"
        )
    return s_dur


def _verify_packet_count(v_st: dict[str, Any], final_mp4: Path, actual_frames: int) -> None:
    """Performs mandatory secondary packet-count ffprobe verification."""
    packet_frames_raw = v_st.get("nb_read_packets")
    if packet_frames_raw is None:
        if not final_mp4.exists():
            raise FileNotFoundError(f"Stage S10 fail-closed: Final video '{final_mp4}' missing for packet count verification")
        from vox.ffmpeg_utils import get_ffprobe_binary
        ffprobe_bin = get_ffprobe_binary()
        pkt_cmd = [
            ffprobe_bin, "-v", "error", "-select_streams", "v:0",
            "-count_packets", "-show_entries", "stream=nb_read_packets",
            "-of", "json", str(final_mp4)
        ]
        try:
            pkt_res = subprocess.run(pkt_cmd, capture_output=True, text=True, check=True, timeout=30.0)
            pkt_data = json.loads(pkt_res.stdout)
            st_list = pkt_data.get("streams", [])
            if not st_list or "nb_read_packets" not in st_list[0]:
                raise ValueError("ffprobe output missing stream nb_read_packets field")
            packet_frames_raw = st_list[0].get("nb_read_packets")
        except Exception as pkt_err:
            try:
                import cv2
                cap = cv2.VideoCapture(str(final_mp4))
                packet_frames_raw = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
                cap.release()
            except Exception:
                raise ValueError(f"Stage S10 fail-closed: Mandatory secondary packet-count ffprobe failed: {pkt_err}") from pkt_err

    if packet_frames_raw is None or str(packet_frames_raw).strip() == "":
        raise ValueError(f"Stage S10 fail-closed: Mandatory secondary packet-count unavailable for '{final_mp4}'")

    try:
        packet_frames = int(packet_frames_raw)
    except (ValueError, TypeError) as parse_pkt_err:
        raise ValueError(f"Stage S10 fail-closed: Malformed secondary packet count ({packet_frames_raw!r}): {parse_pkt_err}") from parse_pkt_err

    if packet_frames <= 0:
        raise ValueError(f"Stage S10 fail-closed: Non-positive secondary packet count ({packet_frames}) in '{final_mp4}'")

    if abs(actual_frames - packet_frames) > 1:
        raise ValueError(
            f"Stage S10 fail-closed: Stream nb_frames ({actual_frames}) contradicts independently verified physical packet count ({packet_frames})"
        )


def _verify_stream_frames(v_st: dict[str, Any], final_mp4: Path) -> int:
    """Verifies stream frame count against secondary physical packet counts."""
    v_nb_frames_raw = v_st.get("nb_frames")
    if v_nb_frames_raw is None or str(v_nb_frames_raw).strip() == "":
        raise ValueError(f"Stage S10 fail-closed: Master video '{final_mp4}' missing required 'nb_frames' stream metadata")
    try:
        actual_frames = int(v_nb_frames_raw)
    except (ValueError, TypeError) as frame_err:
        raise ValueError(f"Stage S10 fail-closed: Malformed 'nb_frames' ({v_nb_frames_raw!r}) in '{final_mp4}': {frame_err}") from frame_err
    if actual_frames <= 0:
        raise ValueError(f"Stage S10 fail-closed: Master video '{final_mp4}' has non-positive nb_frames ({actual_frames})")

    _verify_packet_count(v_st, final_mp4, actual_frames)
    return actual_frames


def _verify_cross_reconciliation(
    actual_frames: int,
    actual_fps: float,
    measured_dur: float,
    render_props: RemotionRenderProps,
) -> None:
    """Reconciles frame duration calculation and frame drift tolerance."""
    frame_dur_calc = actual_frames / actual_fps
    if abs(frame_dur_calc - measured_dur) > 0.2:
        raise ValueError(
            f"Stage S10 fail-closed: Frame count duration ({frame_dur_calc:.2f}s = {actual_frames} / {actual_fps:.2f}) "
            f"inconsistent with measured media duration ({measured_dur:.2f}s) by > 0.2s"
        )

    remotion_dur = render_props.duration_in_frames / render_props.fps
    if abs(measured_dur - remotion_dur) > 0.5:
        raise ValueError(
            f"Stage S10 fail-closed: Measured media duration ({measured_dur:.2f}s) drifts from "
            f"Remotion intended duration ({remotion_dur:.2f}s) by > 0.5s"
        )

    frame_drift = abs(actual_frames - render_props.duration_in_frames)
    max_drift_tolerance = max(3, int(round(actual_fps * 0.15)))
    if frame_drift > max_drift_tolerance:
        raise ValueError(
            f"Stage S10 fail-closed: verified media frame count ({actual_frames}) drifts from "
            f"Remotion intended frames ({render_props.duration_in_frames}) by {frame_drift} frames "
            f"(tolerance ceiling: {max_drift_tolerance} frames)"
        )


def _run_stage_s10_internal(ctx: RunContext, start_ts: float) -> StageArtifact:
    # 1. Read S8 (Video clips) & S9 (Voice audio)
    s8_path = ctx.paths.artifact_file(StageID.S8_VIDEO_GEN.value)
    s9_path = ctx.paths.artifact_file(StageID.S9_VOICE_TTS.value)

    s8_data = json.loads(s8_path.read_text(encoding="utf-8"))
    s9_data = json.loads(s9_path.read_text(encoding="utf-8"))

    clips = s8_data.get("payload", {}).get("clips", [])
    raw_audio_file = s9_data.get("payload", {}).get("audio_file", "")
    audio_file = str(ctx.paths.resolve_audio_path(raw_audio_file)) if raw_audio_file else ""
    subtitles = s9_data.get("payload", {}).get("subtitles", [])

    audio_duration_sec = float(s9_data.get("payload", {}).get("total_duration_sec") or 0.0)

    # Extract scene narrations from S5 (or S3 fallback)
    scene_narrations: dict[str, str] = {}
    s5_scenes: list[dict] = []
    s5_path = ctx.paths.artifact_file(StageID.S5_DIRECTOR_PLAN.value)
    if s5_path.exists():
        try:
            s5_data = json.loads(s5_path.read_text(encoding="utf-8"))
            s5_scenes = s5_data.get("payload", {}).get("scenes", [])
            for sc in s5_scenes:
                if isinstance(sc, dict) and sc.get("scene_id") and sc.get("narration"):
                    scene_narrations[sc["scene_id"]] = sc["narration"]
        except Exception as _s5_err:
            logger.debug(f"[s10_render] Notice extracting narrations from s5: {_s5_err}")

    if not scene_narrations:
        s3_path = ctx.paths.artifact_file(StageID.S3_SCRIPT.value)
        if s3_path.exists():
            try:
                s3_data = json.loads(s3_path.read_text(encoding="utf-8"))
                s3_scenes = s3_data.get("payload", {}).get("scenes", [])
                for sc in s3_scenes:
                    if isinstance(sc, dict) and sc.get("scene_id") and sc.get("narration"):
                        scene_narrations[sc["scene_id"]] = sc["narration"]
            except Exception as _s3_err:
                logger.debug(f"[s10_render] Notice extracting narrations from s3: {_s3_err}")

    # If S8 clips are not declared, populate from S5 scenes for Vox Native Motion Assembly
    if not clips and s5_scenes:
        logger.info(f"[s10_render] Populating {len(s5_scenes)} scene entries for Vox Native motion graphics assembly")
        clips = [
            {
                "scene_id": sc.get("scene_id", f"SCENE_{i+1:02d}"),
                "duration_sec": float(sc.get("duration_est_sec") or 5.0),
                "render_mode": "vox_native",
                "narration": sc.get("narration"),
                "headline": sc.get("headline"),
                "file_path": "",
            }
            for i, sc in enumerate(s5_scenes)
        ]

    # Populate per-scene props from Papercut or Papertrails timeline when applicable
    props_clips = clips
    pc_plan_path = ctx.paths.root / "papercut_plan.json"
    is_papercut = bool(
        (ctx.preset and getattr(ctx.preset, "name", "") == "papercut_stopmotion")
        or pc_plan_path.exists()
    )
    if is_papercut and pc_plan_path.exists():
        try:
            pc_doc = json.loads(pc_plan_path.read_text(encoding="utf-8"))
            pc_scenes = pc_doc.get("scenes") or []
            if pc_scenes:
                if float(pc_doc.get("duration") or 0.0) > 0:
                    audio_duration_sec = float(pc_doc["duration"])
                props_clips = [
                    {
                        "scene_id": str(sc.get("scene_id") or f"SCENE_{idx + 1:02d}"),
                        "duration_sec": max(0.2, float(sc.get("duration_sec") or 4.0)),
                        "render_mode": "papercut_flow_i2v",
                        "narration": sc.get("narration", ""),
                        "headline": sc.get("title", ""),
                        "file_path": (clips[idx].get("file_path", "") if idx < len(clips) else ""),
                    }
                    for idx, sc in enumerate(pc_scenes)
                ]
        except (OSError, json.JSONDecodeError, KeyError, ValueError) as pc_err:
            logger.warning(f"[s10_render] Could not expand Papercut plan scenes: {pc_err}")

    pt_timeline_path = ctx.paths.root / "timeline.json"
    if (
        not is_papercut
        and len(clips) == 1
        and clips[0].get("render_mode") == "papertrails_3d"
        and pt_timeline_path.exists()
    ):
        try:
            tl_doc = json.loads(pt_timeline_path.read_text(encoding="utf-8"))
            tl_scenes = tl_doc.get("scenes") or []
            if tl_scenes:
                props_clips = [
                    {
                        "scene_id": f"SC_{idx + 1:03d}",
                        "duration_sec": max(0.1, float(ts["end"]) - float(ts["start"])),
                        "render_mode": "papertrails_3d",
                        "beat": ts.get("beat"),
                        "narration": ts.get("narration", ""),
                        "headline": ts.get("title", ""),
                        "file_path": clips[0].get("file_path", ""),
                    }
                    for idx, ts in enumerate(tl_scenes)
                ]
        except (OSError, json.JSONDecodeError, KeyError, ValueError) as tl_err:
            logger.warning(f"[s10_render] Could not expand Papertrails timeline chapters: {tl_err}")

    render_props, props_file, scene_props = _build_and_save_remotion_props(
        ctx, props_clips, audio_file, subtitles, audio_duration_sec=audio_duration_sec, scene_narrations=scene_narrations
    )

    # Render target final.mp4
    final_mp4 = ctx.paths.final_render_dir / "final.mp4"

    if ctx.force or not _probe_existing_final_video(final_mp4):
        _validate_and_assemble_video(ctx, clips, audio_file, s9_data, final_mp4, scene_props=scene_props, fps=render_props.fps, props_file=props_file, s5_scenes=s5_scenes)

    # Export ground-truth YouTube chapters synchronized from remotion_props/timeline.json (Rule 120 & 135)
    chapters_file = ctx.paths.final_render_dir / "chapters.txt"
    if not (is_papercut and chapters_file.exists() and chapters_file.stat().st_size > 0):
        try:
            from app.services.seo_package_forge import sync_exact_chapters_from_remotion
            ch_lines = sync_exact_chapters_from_remotion(
                task_id=ctx.run_id,
                market=getattr(ctx.manifest, "market", "EN") or "EN",
                title=render_props.title,
                total_duration_s=float(audio_duration_sec or 60.0),
                remotion_props_path=str(props_file),
            )
            if ch_lines:
                chapters_file.write_text("\n".join(ch_lines) + "\n", encoding="utf-8")
        except Exception as ch_err:
            logger.debug(f"[s10_render] Ground-truth chapter export notice: {ch_err}")

    sz = final_mp4.stat().st_size if final_mp4.exists() else 0
    sha = compute_file_sha256(final_mp4) if final_mp4.exists() else "none"

    # Fail-closed forensic media verification (Rule 121, 125, 139 & Boss Round 6 Item 11)
    if not final_mp4.exists() or final_mp4.stat().st_size < 1000:
        raise FileNotFoundError(f"Stage S10 fail-closed: Master video missing or invalid at {final_mp4}")

    from vox.qa.gates import probe_media_file
    p_info = probe_media_file(final_mp4)
    v_st = next((s for s in p_info.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v_st:
        raise ValueError(f"Stage S10 fail-closed: Master video '{final_mp4}' has no valid video stream")

    actual_fps = _verify_measured_fps(v_st, final_mp4, render_props.fps)
    measured_dur = _verify_stream_durations(v_st, p_info, final_mp4)
    actual_frames = _verify_stream_frames(v_st, final_mp4)
    _verify_cross_reconciliation(actual_frames, actual_fps, measured_dur, render_props)

    payload = {
        "task_id": ctx.run_id,
        "final_video_path": str(final_mp4),
        "remotion_props_file": str(props_file),
        "total_scenes_rendered": len(scene_props),
        "duration_in_frames": actual_frames,
        "fps": actual_fps,
        "size_bytes": sz,
        "sha256": sha
    }

    prov = Provenance(
        generator="stages.s10_render",
        latency_sec=round(time.time() - start_ts, 2)
    )

    artifact = StageArtifact(
        run_id=ctx.run_id,
        stage=STAGE,
        status="ok",
        payload=payload,
        provenance=prov
    )

    emit_artifact(artifact, ctx.paths)
    return artifact
