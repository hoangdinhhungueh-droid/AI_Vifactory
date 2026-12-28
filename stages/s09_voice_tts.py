#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stages/s09_voice_tts.py — Stage S9: Voiceover TTS & Word-Level Karaoke (AVF-STAB-001).

Implements Stage Shape Standard. Generates Edge-TTS speech with real WordBoundary
events, normalizes loudness to EBU R128 broadcast standards, and measures acoustic
word-level timestamps via faster-whisper (Rule 118 & Rule 120).
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import difflib
import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

from core.config import RunContext
from core.contracts.render_props import KaraokeWord
from core.contracts.stages import Provenance, StageArtifact, StageID
from core.gates import emit_artifact
from tools.codemap.runtime import pipeline_stage

STAGE: StageID = StageID.S9_VOICE_TTS


def _to_ass_time(sec: float) -> str:
    """Formats seconds into ASS subtitle timecode H:MM:SS.cc."""
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int(round((sec - int(sec)) * 100))
    if cs >= 100:
        cs = 0
        s += 1
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _resolve_lang(market: str) -> str:
    """Maps canonical market identifier to ISO 639-1 language code."""
    m = market.strip().upper()
    return {"JA": "ja", "JP": "ja", "KO": "ko", "KR": "ko", "VI": "vi", "VN": "vi"}.get(m, "en")


def _resolve_ass_font(market: str) -> str:
    """Selects OS-appropriate CJK, Vietnamese, or Latin broadcast font for libass karaoke burn-in."""
    m = (market or "EN").strip().upper()
    is_windows = os.name == "nt"
    if m in ("KR", "KO"):
        return "Malgun Gothic" if is_windows else "Noto Sans CJK KR"
    if m in ("JA", "JP"):
        return "Yu Gothic" if is_windows else "Noto Sans CJK JP"
    if m in ("VN", "VI"):
        return "Arial" if is_windows else "Noto Sans"
    return "Arial"


def _escape_ass_text(raw: str) -> str:
    return str(raw or "").replace("\\", r"\\").replace("{", "(").replace("}", ")")


def _chunk_words_for_karaoke(
    words: List[Dict[str, Any]],
    market: str,
) -> List[List[Dict[str, Any]]]:
    """Splits a segment's timed words into balanced single-line display chunks."""
    m = (market or "EN").strip().upper()
    max_chars = 24 if m in ("KR", "KO", "JA", "JP") else 44
    max_dur_s = 4.6
    chunks: List[List[Dict[str, Any]]] = []
    cur: List[Dict[str, Any]] = []
    cur_chars = 0
    for w in words:
        tok = str(w.get("word") or "").strip()
        if not tok:
            continue
        sep = 1 if (cur and m not in ("JA", "JP")) else 0
        next_dur = float(w["end"]) - float(cur[0]["start"]) if cur else 0.0
        if cur and (cur_chars + sep + len(tok) > max_chars or next_dur > max_dur_s):
            chunks.append(cur)
            cur = []
            cur_chars = 0
            sep = 0
        cur.append(w)
        cur_chars += sep + len(tok)
    if cur:
        chunks.append(cur)
    return chunks


def build_karaoke_ass_content(
    segments: List[Dict[str, Any]],
    market: str = "EN",
) -> str:
    """Builds ASS subtitle script with genuine word-by-word {\\kf} karaoke timing sweeps."""
    font_name = _resolve_ass_font(market)
    m = (market or "EN").strip().upper()
    join_sep = "" if m in ("JA", "JP") else " "
    font_size = 62 if m in ("KR", "KO", "JA", "JP") else 58

    ass_events: List[str] = []
    for seg in segments:
        seg_words = [w for w in (seg.get("words") or []) if str(w.get("word") or "").strip()]
        if not seg_words:
            seg_text = _escape_ass_text(str(seg.get("text") or "").strip())
            if seg_text:
                ass_events.append(
                    f"Dialogue: 0,{_to_ass_time(seg['start'])},{_to_ass_time(seg['end'])},Default,,0,0,0,,{seg_text}"
                )
            continue

        for chunk in _chunk_words_for_karaoke(seg_words, m):
            c_start = float(chunk[0]["start"])
            c_end = max(c_start + 0.1, float(chunk[-1]["end"]))
            parts: List[str] = []
            cursor_t = c_start
            for w_idx, w in enumerate(chunk):
                w_s = max(cursor_t, float(w["start"]))
                w_e = max(w_s + 0.04, float(w["end"]))
                if w_s - cursor_t >= 0.04:
                    gap_cs = max(1, int(round((w_s - cursor_t) * 100.0)))
                    parts.append(f"{{\\k{gap_cs}}}")
                dur_cs = max(5, int(round((w_e - w_s) * 100.0)))
                prefix = join_sep if w_idx > 0 else ""
                tok_esc = _escape_ass_text(str(w["word"]).strip())
                parts.append(f"{{\\kf{dur_cs}}}{prefix}{tok_esc}")
                cursor_t = w_e
            line_text = "".join(parts).strip()
            if line_text:
                ass_events.append(
                    f"Dialogue: 0,{_to_ass_time(c_start)},{_to_ass_time(c_end)},Default,,0,0,0,,{line_text}"
                )

    if not ass_events:
        ass_events.append("Dialogue: 0,0:00:00.00,0:00:05.00,Default,,0,0,0,,AI Video Factory")

    # High-contrast broadcast palette: SecondaryColour = Archival Cream (#F4F1EA), PrimaryColour = Amber Sweep (#FFD946 in BGR)
    ass_lines = [
        "[Script Info]",
        "Title: Vox Tactile Subkara",
        "ScriptType: v4.00+",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "YCbCr Matrix: TV.709",
        "PlayResX: 1920",
        "PlayResY: 1080",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{font_name},{font_size},&H0046D9FF,&H00EAF1F4,&H00121418,&H960C0E12,-1,0,0,0,100,100,0,0,1,4,2,2,80,80,72,1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    ass_lines.extend(ass_events)
    return "\n".join(ass_lines) + "\n"


async def _synthesize_edge_tts_stream(
    text: str,
    voice: str,
    rate: str,
    audio_file: Path,
) -> List[Dict[str, Any]]:
    """Synthesizes Edge-TTS MP3 while recording real WordBoundary events."""
    import edge_tts

    audio_file.parent.mkdir(parents=True, exist_ok=True)
    communicate = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    boundaries: List[Dict[str, Any]] = []
    with open(audio_file, "wb") as out_f:
        async for chunk in communicate.stream():
            ctype = chunk.get("type")
            if ctype == "audio":
                data = chunk.get("data")
                if data:
                    out_f.write(data)
            elif ctype == "WordBoundary":
                start_s = float(chunk.get("offset", 0)) / 10_000_000.0
                dur_s = float(chunk.get("duration", 0)) / 10_000_000.0
                tok = str(chunk.get("text") or "").strip()
                if tok:
                    boundaries.append({
                        "word": tok,
                        "start": round(start_s, 3),
                        "end": round(max(start_s + 0.02, start_s + dur_s), 3),
                    })
    return boundaries


def _run_local_faster_whisper(
    audio_file: Path,
    model_name: str,
    lang: str,
    initial_prompt: str,
) -> List[Dict[str, Any]]:
    """Executes faster-whisper locally via FFmpeg float32 PCM decoding (bypasses PyAV open bug)."""
    import numpy as np
    from faster_whisper import WhisperModel
    from vox.ffmpeg_utils import get_ffmpeg_binary

    pcm_cmd = [
        get_ffmpeg_binary(), "-v", "error",
        "-i", str(audio_file),
        "-ac", "1", "-ar", "16000", "-f", "f32le", "-",
    ]
    pcm_res = subprocess.run(pcm_cmd, capture_output=True, check=True, timeout=120)
    audio_np = np.frombuffer(pcm_res.stdout, dtype=np.float32)
    if audio_np.size == 0:
        raise RuntimeError(f"Decoded 0 PCM samples from '{audio_file}' for local faster-whisper")

    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    prompt_hint = (initial_prompt or "").strip()[:400] or None
    raw_segments, _ = model.transcribe(
        audio_np,
        language=lang,
        word_timestamps=True,
        vad_filter=True,
        beam_size=1,
        condition_on_previous_text=False,
        initial_prompt=prompt_hint,
    )
    out: List[Dict[str, Any]] = []
    for seg in raw_segments:
        text = (seg.text or "").strip()
        if not text:
            continue
        words = []
        for w in (seg.words or []):
            tok = (w.word or "").strip()
            if tok and w.end >= w.start:
                words.append({
                    "word": tok,
                    "start": round(float(w.start), 3),
                    "end": round(max(float(w.start) + 0.01, float(w.end)), 3),
                })
        out.append({
            "start": round(float(seg.start), 3),
            "end": round(float(seg.end), 3),
            "text": text,
            "words": words,
        })
    return out


def _measure_words_with_faster_whisper(
    audio_file: Path,
    run_id: str,
    market: str,
    initial_prompt: str,
) -> Optional[List[Dict[str, Any]]]:
    """Extracts acoustic word-level segments via faster-whisper locally or on Hetzner VPS."""
    lang = _resolve_lang(market)
    model_name = "small" if lang != "en" else "small"

    try:
        return _run_local_faster_whisper(audio_file, model_name, lang, initial_prompt)
    except ImportError:
        logger.info("[s09_voice_tts] faster-whisper not local; dispatching ASR measurement to VPS...")
    except Exception as local_err:
        logger.warning("[s09_voice_tts] Local faster-whisper notice (%s); trying VPS...", local_err)

    remote_audio = f"/tmp/s09_asr_{run_id}.mp3"
    remote_json = f"/tmp/s09_asr_{run_id}.json"
    remote_py = f"/tmp/s09_asr_{run_id}.py"
    remote_log = f"/tmp/s09_asr_{run_id}.log"
    remote_done = f"/tmp/s09_asr_{run_id}.done"
    local_json = audio_file.with_name(".asr_vps_result.json")
    try:
        from scripts.download_vps_asset import download_file_chunked
        from scripts.upload_vps_asset import upload_file
        from scripts.vps_runner import run_vps_cmd

        if not upload_file(str(audio_file), remote_audio):
            logger.warning("[s09_voice_tts] Failed uploading audio to VPS for Whisper alignment")
            return None

        prompt_hint = (initial_prompt or "").strip()[:400] or None
        py_code = (
            "import json\n"
            "from faster_whisper import WhisperModel\n"
            f"m = WhisperModel({model_name!r}, device='cpu', compute_type='int8')\n"
            f"segs, _ = m.transcribe({remote_audio!r}, language={lang!r}, word_timestamps=True, vad_filter=True, beam_size=1, condition_on_previous_text=False, initial_prompt={prompt_hint!r})\n"
            "out = [{'start': round(s.start, 3), 'end': round(s.end, 3), 'text': s.text.strip(), "
            "'words': [{'word': w.word.strip(), 'start': round(w.start, 3), 'end': round(max(w.start + 0.01, w.end), 3)} "
            "for w in (s.words or []) if w.word.strip()]} for s in segs if s.text.strip()]\n"
            f"open({remote_json!r}, 'w', encoding='utf-8').write(json.dumps(out, ensure_ascii=False))\n"
        )
        vps_python = "/root/video_factory/venv/bin/python3"
        launch_cmd = (
            f"rm -f '{remote_done}' '{remote_log}' '{remote_json}'; "
            f"python3 -c \"open('{remote_py}','w',encoding='utf-8').write(bytes.fromhex('{py_code.encode('utf-8').hex()}').decode('utf-8'))\" && "
            f"nohup bash -c \"{vps_python} '{remote_py}' > '{remote_log}' 2>&1; echo \\$? > '{remote_done}'\" >/dev/null 2>&1 & echo $!"
        )
        launch_res = run_vps_cmd(launch_cmd, timeout=30)
        if launch_res.get("exit_code", 1) != 0:
            logger.warning("[s09_voice_tts] VPS faster-whisper launch error: %s", launch_res.get("stderr") or launch_res)
            return None

        deadline = time.time() + 360.0
        asr_exit: Optional[str] = None
        while time.time() < deadline:
            poll_res = run_vps_cmd(f"if [ -f '{remote_done}' ]; then cat '{remote_done}'; fi", timeout=30)
            out_txt = (poll_res.get("stdout") or "").strip()
            if out_txt:
                asr_exit = out_txt.splitlines()[-1].strip()
                break
            time.sleep(5.0)

        if asr_exit != "0":
            err_tail = run_vps_cmd(f"tail -n 30 '{remote_log}' 2>/dev/null || true", timeout=20).get("stdout", "")
            logger.warning("[s09_voice_tts] VPS faster-whisper did not finish cleanly (exit=%s): %s", asr_exit, err_tail)
            return None

        if not download_file_chunked(remote_json, str(local_json)):
            logger.warning("[s09_voice_tts] Failed downloading VPS Whisper JSON")
            return None

        data = json.loads(local_json.read_text(encoding="utf-8"))
        return data if isinstance(data, list) and data else None
    except Exception as vps_err:
        logger.warning("[s09_voice_tts] VPS faster-whisper alignment notice: %s", vps_err)
        return None
    finally:
        try:
            from scripts.vps_runner import run_vps_cmd
            run_vps_cmd(
                f"rm -f '{remote_audio}' '{remote_json}' '{remote_py}' '{remote_log}' '{remote_done}'",
                timeout=15,
            )
        except Exception as cleanup_err:
            logger.debug("[s09_voice_tts] VPS tmp cleanup notice: %s", cleanup_err)
        if local_json.exists():
            local_json.unlink(missing_ok=True)


def _norm_tok(token: str) -> str:
    return re.sub(r"[^\w]+", "", token.lower())


def _resolve_tts_voice(market: str, ctx: RunContext) -> str:
    """Resolves canonical Edge-TTS voice matching market; prevents EN presets overriding KR/JA/VN."""
    m_up = str(market or "EN").strip().upper()
    voice_cfg = getattr(getattr(ctx, "config", None), "voice", None)
    if m_up in ("JA", "JP"):
        default_voice = getattr(voice_cfg, "voice_jp", None) or "ja-JP-KeitaNeural"
        req_prefix = "ja-"
    elif m_up in ("KO", "KR"):
        default_voice = getattr(voice_cfg, "voice_kr", None) or "ko-KR-InJoonNeural"
        req_prefix = "ko-"
    elif m_up in ("VI", "VN"):
        default_voice = getattr(voice_cfg, "voice_vn", None) or "vi-VN-NamMinhNeural"
        req_prefix = "vi-"
    else:
        default_voice = getattr(voice_cfg, "voice_en", None) or "en-US-ChristopherNeural"
        req_prefix = "en-"

    preset_tts = getattr(getattr(ctx, "preset", None), "tts", None)
    preset_voice = str(getattr(preset_tts, "voice", "") or "").strip()
    if preset_voice and preset_voice.lower().startswith(req_prefix):
        return preset_voice
    return default_voice


def _group_word_boundaries_into_segments(
    boundaries: List[Dict[str, Any]],
    total_dur: float,
) -> List[Dict[str, Any]]:
    """Groups standalone WordBoundary tokens into pause/length-bounded segments."""
    if not boundaries:
        return []
    segments: List[Dict[str, Any]] = []
    cur: List[Dict[str, Any]] = []
    for idx, tok in enumerate(boundaries):
        if cur:
            gap = tok["start"] - cur[-1]["end"]
            if gap > 0.35 or len(cur) >= 12:
                segments.append({
                    "start": cur[0]["start"],
                    "end": cur[-1]["end"],
                    "text": " ".join(w["word"] for w in cur),
                    "words": list(cur),
                })
                cur = []
        w_copy = dict(tok)
        if idx == len(boundaries) - 1 and total_dur > w_copy["end"]:
            w_copy["end"] = round(min(total_dur, max(w_copy["end"], total_dur)), 3)
        cur.append(w_copy)
    if cur:
        segments.append({
            "start": cur[0]["start"],
            "end": round(max(cur[-1]["end"], total_dur), 3),
            "text": " ".join(w["word"] for w in cur),
            "words": list(cur),
        })
    return segments


def _merge_delete_insert_opcodes(opcodes: List[tuple]) -> List[tuple]:
    """Merges adjacent delete+insert opcodes from SequenceMatcher into clean replace spans."""
    merged: List[tuple] = []
    for tag, i1, i2, j1, j2 in opcodes:
        if merged and {merged[-1][0], tag} == {"delete", "insert"}:
            _, pi1, pi2, pj1, pj2 = merged[-1]
            merged[-1] = ("replace", min(pi1, i1), max(pi2, i2), min(pj1, j1), max(pj2, j2))
        else:
            merged.append((tag, i1, i2, j1, j2))
    return merged


def _reconcile_script_casing_onto_whisper(
    whisper_segments: List[Dict[str, Any]],
    script_text: str,
) -> List[Dict[str, Any]]:
    """Aligns verified script spelling/proper nouns onto Whisper acoustic timings (1:1 & many-to-one)."""
    script_tokens = [t for t in script_text.split() if t.strip()]
    flat_whisper: List[Dict[str, Any]] = []
    seg_bounds: List[tuple] = []
    for seg in whisper_segments:
        seg_words = seg.get("words") or []
        if not seg_words:
            continue
        seg_bounds.append((float(seg.get("start", seg_words[0]["start"])), float(seg.get("end", seg_words[-1]["end"]))))
        for w in seg_words:
            flat_whisper.append(w)
    if not script_tokens or not flat_whisper:
        return whisper_segments

    w_norm = [_norm_tok(w["word"]) for w in flat_whisper]
    s_norm = [_norm_tok(t) for t in script_tokens]
    matcher = difflib.SequenceMatcher(None, w_norm, s_norm, autojunk=False)

    reconciled: List[Dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in _merge_delete_insert_opcodes(matcher.get_opcodes()):
        if tag in ("equal", "replace") and (i2 - i1) == (j2 - j1):
            for offset in range(i2 - i1):
                w_item = dict(flat_whisper[i1 + offset])
                w_item["word"] = script_tokens[j1 + offset]
                reconciled.append(w_item)
        elif tag == "replace":
            span_s = float(flat_whisper[i1]["start"])
            span_e = max(span_s + 0.02 * (j2 - j1), float(flat_whisper[i2 - 1]["end"]))
            sub_toks = script_tokens[j1:j2]
            weights = [max(1, len(_norm_tok(tok)) or len(tok)) for tok in sub_toks]
            tot_w = float(sum(weights))
            span_dur = span_e - span_s
            cur_t = span_s
            for idx_s, stok in enumerate(sub_toks):
                nxt_t = span_e if idx_s == len(sub_toks) - 1 else round(cur_t + span_dur * (weights[idx_s] / tot_w), 3)
                nxt_t = max(round(cur_t + 0.01, 3), nxt_t)
                reconciled.append({
                    "word": stok,
                    "start": round(cur_t, 3),
                    "end": round(nxt_t, 3),
                })
                cur_t = nxt_t
        elif tag == "insert":
            prev_e = float(reconciled[-1]["end"]) if reconciled else 0.0
            next_s = float(flat_whisper[i1]["start"]) if i1 < len(flat_whisper) else (prev_e + 0.04 * (j2 - j1))
            avail = max(0.02 * (j2 - j1), next_s - prev_e)
            step = round(avail / max(1, (j2 - j1)), 3)
            cur_t = prev_e
            for offset in range(j2 - j1):
                nxt_t = round(cur_t + max(0.02, step), 3)
                reconciled.append({
                    "word": script_tokens[j1 + offset],
                    "start": round(cur_t, 3),
                    "end": nxt_t,
                })
                cur_t = nxt_t
        # "delete" drops spurious phantom ASR tokens not present in verified script

    if not reconciled:
        return whisper_segments

    # Enforce strict monotonic timestamps after boundary insertions
    prev_end = 0.0
    for w_item in reconciled:
        w_item["start"] = round(max(prev_end, float(w_item["start"])), 3)
        w_item["end"] = round(max(w_item["start"] + 0.01, float(w_item["end"])), 3)
        prev_end = w_item["end"]

    # Map reconciled words back into original acoustic segment windows
    buckets: List[List[Dict[str, Any]]] = [[] for _ in seg_bounds]
    for w_item in reconciled:
        mid = 0.5 * (float(w_item["start"]) + float(w_item["end"]))
        best_idx = min(
            range(len(seg_bounds)),
            key=lambda idx: 0.0 if seg_bounds[idx][0] <= mid <= seg_bounds[idx][1] else min(
                abs(mid - seg_bounds[idx][0]), abs(mid - seg_bounds[idx][1])
            ),
        )
        buckets[best_idx].append(w_item)

    rebuilt: List[Dict[str, Any]] = []
    for words in buckets:
        if not words:
            continue
        rebuilt.append({
            "start": round(float(words[0]["start"]), 3),
            "end": round(float(words[-1]["end"]), 3),
            "text": " ".join(w["word"] for w in words).strip(),
            "words": words,
        })
    return rebuilt or whisper_segments


@pipeline_stage(
    id="s09_voice_tts",
    order=9,
    name="Edge-TTS Hollywood Voiceover & Karaoke",
    input_model="StageArtifact",
    output_model="StageArtifact",
    triggers=["stage:s03_script"],
    upstream=["s03_script"],
    downstream=["s05_director_plan", "s10_render"],
    artifacts=[
        "runs/{run_id}/audio/voice_narration.mp3",
        "runs/{run_id}/audio/word_timestamps.json",
        "runs/{run_id}/audio/transcript_segments.json",
    ],
    verify_cmds=["python -m orchestrator.run_pipeline --only s09_voice_tts --profile e2e_min"],
)
def run(ctx: RunContext) -> StageArtifact:
    """Executes Stage S9: Voice Narration TTS, EBU R128 Loudnorm & ASR Word Timestamps."""
    start_ts = time.time()

    s3_path = ctx.paths.artifact_file(StageID.S3_SCRIPT.value)
    s3_data = json.loads(s3_path.read_text(encoding="utf-8"))
    s3_payload = s3_data.get("payload", {}) or {}
    scenes = s3_payload.get("scenes", []) or []

    audio_file = ctx.paths.audio_dir / "voice_narration.mp3"
    subtitles_file = ctx.paths.audio_dir / "word_timestamps.json"
    segments_file = ctx.paths.audio_dir / "transcript_segments.json"
    audio_file.parent.mkdir(parents=True, exist_ok=True)

    full_text = " ".join(str(s.get("narration", "")).strip() for s in scenes if isinstance(s, dict)).strip()
    if not full_text:
        full_text = str(s3_payload.get("script_text") or "").strip()
    if not full_text and s3_payload.get("beats"):
        full_text = " ".join(
            str(ln.get("text", "")).strip()
            for b in (s3_payload.get("beats") or [])
            if isinstance(b, dict)
            for ln in (b.get("lines") or [])
            if isinstance(ln, dict) and str(ln.get("text", "")).strip()
        ).strip()
    if not full_text and (ctx.paths.root / "spoken_script.txt").is_file():
        full_text = (ctx.paths.root / "spoken_script.txt").read_text(encoding="utf-8").strip()
    words = full_text.split()
    is_min_profile = bool((ctx.config.name == "e2e_min" and ctx.config.limits.max_scenes == 1) or ctx.dry_run)

    from core.market_resolver import resolve_canonical_market

    try:
        market = resolve_canonical_market(ctx=ctx)
    except ValueError:
        market = "EN"
        s1_path = ctx.paths.artifact_file(StageID.S1_IDEATION.value)
        if s1_path.exists():
            try:
                s1_data = json.loads(s1_path.read_text(encoding="utf-8"))
                market = s1_data.get("payload", {}).get("market", "EN")
            except (OSError, json.JSONDecodeError) as _m_err:
                logger.debug("[s09_voice_tts] S1 read notice, using default EN: %s", _m_err)

    edge_boundaries: List[Dict[str, Any]] = []
    synthesized_fresh = False

    if not audio_file.exists() or ctx.force:
        legacy_audio = ctx.paths.root / "narration.mp3"
        if legacy_audio.exists() and legacy_audio.stat().st_size > 1000 and not ctx.force:
            shutil.copy2(str(legacy_audio), str(audio_file))
        else:
            voice = _resolve_tts_voice(market, ctx)

            text_to_speak = full_text if full_text else "AI Video Factory master video narration."
            rate_opt = "+0%"
            if ctx.preset and getattr(ctx.preset, "tts", None) and getattr(ctx.preset.tts, "rate", None):
                rate_opt = ctx.preset.tts.rate
            logger.info("[s09_voice_tts] Synthesizing market=%s voice=%s rate=%s", market, voice, rate_opt)

            tts_success = False
            try:
                def _run_tts():
                    return asyncio.run(_synthesize_edge_tts_stream(text_to_speak, voice, rate_opt, audio_file))

                with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    edge_boundaries = pool.submit(_run_tts).result(timeout=180)
                if audio_file.exists() and audio_file.stat().st_size > 1000:
                    tts_success = True
                    synthesized_fresh = True
            except Exception as _tts_err:
                logger.warning("[s09_voice_tts] Edge-TTS synthesis error: %s", _tts_err)
                if not is_min_profile:
                    raise RuntimeError(f"[s09_voice_tts] Edge-TTS failed in live prod mode: {_tts_err}") from _tts_err

            if not tts_success:
                from vox.ffmpeg_utils import get_ffmpeg_binary
                ffmpeg_bin = get_ffmpeg_binary()
                est_dur = max(len(words) * 0.35, 5.0)
                try:
                    subprocess.run(
                        [ffmpeg_bin, "-y", "-f", "lavfi", "-i", f"sine=frequency=440:duration={est_dur}",
                         "-c:a", "libmp3lame", "-b:a", "128k", str(audio_file)],
                        capture_output=True, check=True,
                    )
                except subprocess.CalledProcessError as _ff_err:
                    logger.warning("[s09_voice_tts] FFmpeg fixture audio notice: %s", _ff_err)
                    audio_file.write_bytes(b"\xff\xfb\x90\x44" + b"\x00" * 8192)

    from vox.ffmpeg_utils import get_ffmpeg_binary, normalize_audio_ebur128
    from vox.qa.gates import probe_media_file

    real_audio_dur = 0.0
    if audio_file.exists() and audio_file.stat().st_size > 100:
        try:
            a_info = probe_media_file(audio_file)
            real_audio_dur = float(a_info.get("format", {}).get("duration", "0"))
        except Exception as _p_err:
            logger.debug("[s09_voice_tts] initial audio probe notice: %s", _p_err)

    # Dynamic duration conformer for preset window compliance BEFORE ASR timing
    conformed_factor = 1.0
    if not is_min_profile and ctx.preset and getattr(ctx.preset, "duration_window_s", None) and real_audio_dur > 0:
        d_min = ctx.preset.duration_window_s.min
        d_max = ctx.preset.duration_window_s.max
        speed_factor = None
        if real_audio_dur > d_max and (real_audio_dur / d_max) <= 1.35:
            target_dur = max(d_min + 5.0, min(d_max - 2.0, getattr(ctx.preset.duration_window_s, "target", (d_min + d_max) / 2.0)))
            speed_factor = round(real_audio_dur / target_dur, 3)
        elif real_audio_dur < d_min and (real_audio_dur / d_min) >= 0.65:
            target_dur = min(d_max - 5.0, max(d_min + 3.0, getattr(ctx.preset.duration_window_s, "target", (d_min + d_max) / 2.0)))
            speed_factor = round(real_audio_dur / target_dur, 3)

        if speed_factor and 0.5 <= speed_factor <= 2.0:
            ffmpeg_bin = get_ffmpeg_binary()
            conformed_audio = audio_file.with_name("voice_narration_conformed.mp3")
            subprocess.run(
                [ffmpeg_bin, "-y", "-i", str(audio_file), "-filter:a", f"atempo={speed_factor}", str(conformed_audio)],
                capture_output=True, check=True,
            )
            if conformed_audio.exists() and conformed_audio.stat().st_size > 100:
                conformed_audio.replace(audio_file)
                conformed_factor = speed_factor
                a_info = probe_media_file(audio_file)
                real_audio_dur = float(a_info.get("format", {}).get("duration", "0"))
                logger.info(f"[s09_voice_tts] Conformed audio duration to {real_audio_dur:.2f}s (speed {speed_factor})")

    # Two-pass EBU R128 broadcast loudness normalization in live prod BEFORE measuring final ASR alignment
    if not is_min_profile and audio_file.exists() and audio_file.stat().st_size > 1000:
        normalize_audio_ebur128(audio_file, target_i=-15.5, target_tp=-2.5, target_lra=11.0)
        a_info = probe_media_file(audio_file)
        real_audio_dur = float(a_info.get("format", {}).get("duration", "0"))
        logger.info("[s09_voice_tts] Normalized voice audio to EBU R128 (-15.5 LUFS, -2.5 dBTP)")

    actual_total_dur = real_audio_dur if real_audio_dur > 0.0 else max(len(words) * 0.35, 5.0)
    if edge_boundaries and conformed_factor != 1.0:
        for b in edge_boundaries:
            b["start"] = round(b["start"] / conformed_factor, 3)
            b["end"] = round(b["end"] / conformed_factor, 3)

    # Measure acoustic word timestamps via faster-whisper + Edge-TTS WordBoundary
    segments: List[Dict[str, Any]] = []
    timing_source = "test-fixture-proportional"

    if not is_min_profile:
        whisper_segments = _measure_words_with_faster_whisper(
            audio_file=audio_file,
            run_id=ctx.run_id,
            market=market,
            initial_prompt=full_text,
        )
        whisper_ok = bool(whisper_segments)
        if whisper_segments and edge_boundaries:
            w_first = float(whisper_segments[0].get("start", 0.0))
            w_count = sum(len(s.get("words") or []) for s in whisper_segments)
            if w_first > 2.5 or w_count < int(0.65 * len(edge_boundaries)):
                logger.warning(
                    "[s09_voice_tts] faster-whisper incomplete coverage (first=%.2fs, words=%d vs edge=%d); falling back to WordBoundary",
                    w_first, w_count, len(edge_boundaries),
                )
                whisper_ok = False
        if whisper_ok and whisper_segments:
            segments = _reconcile_script_casing_onto_whisper(whisper_segments, full_text)
            timing_source = "faster-whisper+edge-boundary" if (synthesized_fresh and edge_boundaries) else "faster-whisper-measured"
        elif edge_boundaries:
            segments = _group_word_boundaries_into_segments(edge_boundaries, actual_total_dur)
            timing_source = "edge-tts-word-boundary"
        else:
            raise RuntimeError(
                "[s09_voice_tts] Fail-closed (Rule 118/120): Neither faster-whisper ASR nor Edge-TTS "
                "WordBoundary returned measured timestamps; refusing proportional word fabrication in prod mode."
            )
    else:
        # Hermetic e2e_min / dry_run fixture fallback only
        curr_t = 0.0
        step = actual_total_dur / max(1, len(words))
        seg_words = []
        for w in words:
            w_item = {"word": w, "start": round(curr_t, 3), "end": round(curr_t + step, 3)}
            seg_words.append(w_item)
            curr_t += step
        if seg_words:
            segments = [{"start": 0.0, "end": round(actual_total_dur, 3), "text": full_text, "words": seg_words}]

    # Flatten KaraokeWord list + generate ASS Subkara strictly from measured segments
    subtitles: List[Dict[str, Any]] = []
    for seg in segments:
        for w in seg.get("words") or []:
            w_s = float(w["start"])
            w_e = float(w["end"])
            subtitles.append(KaraokeWord(
                word=str(w["word"]),
                start=round(w_s, 3),
                end=round(w_e, 3),
                start_ms=round(w_s * 1000.0, 1),
                end_ms=round(w_e * 1000.0, 1),
            ).model_dump())

    subtitles_file.write_text(json.dumps(subtitles, indent=2, ensure_ascii=False), encoding="utf-8")
    segments_file.write_text(
        json.dumps(
            {"timing_source": timing_source, "duration": round(actual_total_dur, 3), "segments": segments},
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    ass_file = ctx.paths.audio_dir / "subtitles.ass"
    ass_file.write_text(build_karaoke_ass_content(segments, market=market), encoding="utf-8")

    measured_duration_s = round(actual_total_dur, 3)
    if not is_min_profile and ctx.preset and getattr(ctx.preset, "duration_window_s", None):
        d_min = ctx.preset.duration_window_s.min
        d_max = ctx.preset.duration_window_s.max
        if not (d_min <= measured_duration_s <= d_max):
            raise ValueError(
                f"[s09_voice_tts] Measured audio duration {measured_duration_s}s is outside preset window [{d_min}s, {d_max}s]."
            )

    if ctx.preset and getattr(ctx.preset, "narration", None) and measured_duration_s > 0:
        total_w = len(subtitles) or len(words)
        calculated_wpm = round((total_w / (measured_duration_s / 60.0)), 1)
        try:
            ctx.preset.narration.wpm_estimate = calculated_wpm
        except (AttributeError, TypeError) as _wpm_err:
            logger.debug(f"[s09_voice_tts] Could not update preset wpm_estimate: {_wpm_err}")

    payload = {
        "task_id": ctx.run_id,
        "audio_file": str(audio_file),
        "timing_source": timing_source,
        "total_words": len(subtitles),
        "total_duration_sec": measured_duration_s,
        "measured_duration_s": measured_duration_s,
        "subtitles_file": str(ass_file),
        "word_timestamps_file": str(subtitles_file),
        "transcript_segments_file": str(segments_file),
        "segments": segments,
        "subtitles": subtitles,
    }

    prov = Provenance(
        generator="stages.s09_voice_tts",
        latency_sec=round(time.time() - start_ts, 2),
    )

    artifact = StageArtifact(
        run_id=ctx.run_id,
        stage=STAGE,
        status="ok",
        payload=payload,
        provenance=prov,
    )

    emit_artifact(artifact, ctx.paths)
    return artifact
