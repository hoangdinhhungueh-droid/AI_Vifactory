#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""app/services/papercut_director.py — Hh0zvOU1eeE 2.5D Layered Papercut Stop-Motion Director.

Segments real word-timed transcripts into crisp 1-sentence visual beats (2.8s-5.5s),
generates bespoke 16:9 2.5D cardstock diorama image prompts + locked-camera
back-to-front assembly video prompts, audits against desk/text anti-patterns,
and exports canonical papercut_plan.json, bulk_image_prompts.txt,
flow_video_manifest.json, and director_plan.json.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger("papercut_director")

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
IMAGE_PROMPT_SPEC_PATH = ROOT_DIR / "config" / "prompts" / "papercut_stopmotion_image.md"
VIDEO_PROMPT_SPEC_PATH = ROOT_DIR / "config" / "prompts" / "papercut_stopmotion_video.md"
MANDATORY_IMAGE_SUFFIX = "premium handcrafted stop-motion paper aesthetic, ultra-detailed, 8K, no text, no logos, no watermark"

_CAMERA_METADATA_CYCLE: tuple[str, ...] = (
    "push_in",
    "pull_out",
    "pan_left",
    "pan_right",
    "tilt_down",
    "parallax_left",
    "ken_burns_tl_br",
    "ken_burns_br_tl",
)

# [PAPERCUT-V3.1] Domain-agnostic storytelling choreography archetypes across any EP topic
_STORY_CHOREOGRAPHY_MODES: tuple[tuple[str, str], ...] = (
    ("layered_reveal_cascade", "recessed cardstock horizon tiers pop up while foreground paper housings hinge open to expose inner story mechanisms"),
    ("weight_shift_tipping", "opposing thick cardstock balance structures tilt under uneven payload weight as stacked paper tokens slide across planes"),
    ("crowd_and_structure_surge", "miniature cutout citizen or operator silhouettes advance in stepped ranks across a midground bridge while tall civic monoliths tower ahead"),
    ("horizon_wave_encroach", "folded crimson and deep navy cardstock pressure waves swell step-by-step between midground skyline and foreground hero structures"),
    ("architectural_fracture_split", "monolithic institutional cardstock facade splits along torn paper seams revealing recessed interior archival layers"),
    ("conveyor_flow_transfer", "folded cardstock resource tokens and red paper ribbons transfer in snappy stop-motion hops along a creased pathway from source to destination"),
)

_DEPTH_MOTION_CYCLE: tuple[str, ...] = (
    "step_zoom_in",
    "step_drift_right",
    "locked_hero",
    "step_zoom_out",
    "step_drift_left",
)

_TRANSITION_CYCLE: tuple[str, ...] = (
    "whip_left",
    "paper_flash",
    "whip_right",
    "blink_cut",
)

_BANNED_VISUAL_TERMS: tuple[str, ...] = (
    "cutting mat",
    "wooden desk",
    "billboard frame",
    "note card",
    "powerpoint",
    "slideshow",
    "grid lines on desk",
)

_FORBIDDEN_QC_TERMS: tuple[str, ...] = (
    "bold typography",
    "typography",
    "text on screen",
    "letters",
    "written words",
)


def _flatten_words(transcript_segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    words: List[Dict[str, Any]] = []
    for seg in transcript_segments or []:
        if not isinstance(seg, dict):
            continue
        raw_words = seg.get("words") or []
        if raw_words:
            for w in raw_words:
                tok = str(w.get("word") or w.get("text") or "").strip()
                if not tok:
                    continue
                ws = float(w.get("start", 0.0))
                we = max(ws + 0.02, float(w.get("end", ws + 0.25)))
                words.append({"word": tok, "start": ws, "end": we})
        else:
            txt = str(seg.get("text") or "").strip()
            toks = [t for t in txt.split() if t]
            if toks:
                st = float(seg.get("start", 0.0))
                en = max(st + 0.3, float(seg.get("end", st + len(toks) * 0.4)))
                step = (en - st) / len(toks)
                for idx, tok in enumerate(toks):
                    words.append({"word": tok, "start": st + idx * step, "end": st + (idx + 1) * step})
    words.sort(key=lambda item: (item["start"], item["end"]))
    return words


def _is_sentence_end(word: str) -> bool:
    return bool(re.search(r"[.!?。？！][\"'’”)]*$", word.strip()))


def _is_clause_end(word: str) -> bool:
    return bool(re.search(r"[,;:，；：.!?。？！][\"'’”)]*$", word.strip()))


_OUTLET_STUB_RE = re.compile(
    r"(?:단독\s*보도|보도(?:입니다|했다)?|에\s*따르면|전했습니다|밝혔습니다|reports?|reported|according\s+to|said|announced)[:,.!?\"'’”)]*$",
    re.IGNORECASE,
)


def _is_outlet_prefix_stub(left_words: List[Dict[str, Any]], beat_start: float) -> bool:
    """Detects short news-outlet / attribution prefixes that should never form orphan visual cuts."""
    if not left_words:
        return True
    dur = float(left_words[-1]["end"]) - float(beat_start)
    txt = " ".join(str(w.get("word") or "") for w in left_words).strip()
    if len(left_words) < 2 or dur < 1.8:
        return True
    return len(left_words) <= 4 and bool(_OUTLET_STUB_RE.search(txt))


def _choose_sentence_split_index(
    chunk: List[Dict[str, Any]],
    chunk_start: float,
    chunk_end: float,
    min_fragment_s: float = 1.8,
) -> int:
    """Picks highest-priority semantic/acoustic split boundary without stranding short stubs."""
    n = len(chunk)
    mid_t = (chunk_start + chunk_end) * 0.5
    best_key: Optional[tuple[int, int, float]] = None
    best_idx = n // 2

    for k in range(2, n - 1):
        left = chunk[:k]
        right = chunk[k:]
        split_t = float(left[-1]["end"])
        left_dur = split_t - chunk_start
        right_dur = chunk_end - split_t
        if left_dur < min_fragment_s or right_dur < min_fragment_s:
            continue

        stub_pen = 1 if _is_outlet_prefix_stub(left, chunk_start) else 0
        pause_gap = float(right[0]["start"]) - split_t
        if _is_clause_end(left[-1]["word"]) and stub_pen == 0:
            tier = 0
        elif pause_gap >= 0.15 and stub_pen == 0:
            tier = 1
        elif stub_pen == 0:
            tier = 2
        else:
            tier = 3

        key = (stub_pen, tier, abs(split_t - mid_t))
        if best_key is None or key < best_key:
            best_key = key
            best_idx = k

    if best_key is not None:
        return best_idx

    # Fallback when sentence is too short for >=1.8s halves: still keep >=2 words on each side
    for k in range(2, n - 1):
        split_t = float(chunk[k - 1]["end"])
        left_dur = split_t - chunk_start
        right_dur = chunk_end - split_t
        if left_dur >= 1.0 and right_dur >= 1.0:
            stub_pen = 1 if _is_outlet_prefix_stub(chunk[:k], chunk_start) else 0
            key = (stub_pen, 0 if _is_clause_end(chunk[k - 1]["word"]) else 1, abs(split_t - mid_t))
            if best_key is None or key < best_key:
                best_key = key
                best_idx = k

    return best_idx


def _split_long_sentence(
    sent_words: List[Dict[str, Any]],
    sent_start: float,
    sent_end: float,
    max_beat_s: float,
) -> List[Dict[str, Any]]:
    """Recursively splits one oversized sentence at semantic/pause boundaries with 0.0s drift."""
    chunks: List[tuple[float, float, List[Dict[str, Any]]]] = [(sent_start, sent_end, sent_words)]
    while any((ce - cs) > max_beat_s and len(ch) >= 4 for cs, ce, ch in chunks):
        next_chunks: List[tuple[float, float, List[Dict[str, Any]]]] = []
        changed = False
        for cs, ce, ch in chunks:
            if (ce - cs) > max_beat_s and len(ch) >= 4:
                split_k = _choose_sentence_split_index(ch, cs, ce)
                split_t = round(float(ch[split_k - 1]["end"]), 3)
                if cs + 0.4 < split_t < ce - 0.4:
                    next_chunks.append((cs, split_t, ch[:split_k]))
                    next_chunks.append((split_t, ce, ch[split_k:]))
                    changed = True
                    continue
            next_chunks.append((cs, ce, ch))
        chunks = next_chunks
        if not changed:
            break

    return [
        {
            "start": round(cs, 3),
            "end": round(ce, 3),
            "duration_sec": round(ce - cs, 3),
            "narration": " ".join(x["word"] for x in ch).strip(),
            "words": list(ch),
        }
        for cs, ce, ch in chunks
    ]


def segment_transcript_into_beats(
    transcript_segments: List[Dict[str, Any]],
    max_duration_sec: Optional[float] = None,
    min_beat_s: float = 2.4,
    max_beat_s: float = 5.8,
) -> List[Dict[str, Any]]:
    """Partitions Whisper words into whole-sentence diorama beats with zero cross-sentence merges."""
    words = _flatten_words(transcript_segments)
    if not words:
        raise ValueError("[papercut_director] transcript_segments must contain timed words")

    if max_duration_sec is not None and float(max_duration_sec) > 0.0:
        cap_s = float(max_duration_sec)
        # Prefer ending on a complete sentence inside [cap_s - 6.0, cap_s + 4.5]
        cut_idx: Optional[int] = None
        best_dist = 1e9
        for i, w in enumerate(words):
            if w["end"] > cap_s + 4.5:
                break
            if w["end"] >= max(min_beat_s, cap_s - 6.0) and _is_sentence_end(w["word"]):
                dist = abs(w["end"] - cap_s)
                if dist < best_dist:
                    best_dist = dist
                    cut_idx = i
        if cut_idx is None:
            for i, w in enumerate(words):
                if w["end"] <= cap_s + 1.5:
                    cut_idx = i
        if cut_idx is not None:
            words = words[: cut_idx + 1]

    if not words:
        raise ValueError("[papercut_director] No words remain after applying max_duration_sec cap")

    total_dur = round(float(words[-1]["end"]), 3)
    sentence_groups: List[List[Dict[str, Any]]] = []
    cur_sent: List[Dict[str, Any]] = []
    for idx, w in enumerate(words):
        cur_sent.append(w)
        if idx == len(words) - 1 or _is_sentence_end(w["word"]):
            sentence_groups.append(cur_sent)
            cur_sent = []

    raw_beats: List[Dict[str, Any]] = []
    cur_start = 0.0
    for s_idx, sent in enumerate(sentence_groups):
        is_last = s_idx == len(sentence_groups) - 1
        sent_end = total_dur if is_last else round(float(sent[-1]["end"]), 3)
        if (sent_end - cur_start) > max_beat_s and len(sent) >= 4:
            raw_beats.extend(_split_long_sentence(sent, cur_start, sent_end, max_beat_s=max_beat_s))
        else:
            raw_beats.append({
                "start": round(cur_start, 3),
                "end": round(sent_end, 3),
                "duration_sec": round(sent_end - cur_start, 3),
                "narration": " ".join(x["word"] for x in sent).strip(),
                "words": list(sent),
            })
        cur_start = round(sent_end, 3)

    normalized_beats: List[Dict[str, Any]] = []
    for idx, b in enumerate(raw_beats):
        normalized_beats.append({
            "idx": idx,
            "scene_id": f"SCENE_{idx + 1:02d}",
            "start": b["start"],
            "end": b["end"],
            "duration_sec": b["duration_sec"],
            "narration": b["narration"],
            "words": b["words"],
        })
    return normalized_beats


def _clean_prompt_text(text: str) -> str:
    out = re.sub(r"\s+", " ", str(text or "")).strip()
    for term in _FORBIDDEN_QC_TERMS:
        out = re.sub(rf"\b{re.escape(term)}\b", "symbols", out, flags=re.IGNORECASE)
    for bad in _BANNED_VISUAL_TERMS:
        out = re.sub(re.escape(bad), "layered paper", out, flags=re.IGNORECASE)
    if "no text, no logos, no watermark" not in out.lower():
        out = out.rstrip(" .,;") + f", {MANDATORY_IMAGE_SUFFIX}"
    return out


def _render_video_prompt(
    layers: List[str],
    video_template: str,
    story_action: Optional[str] = None,
    mechanism_desc: Optional[str] = None,
) -> str:
    clean_layers = [re.sub(r"\s+", " ", str(x or "")).strip() for x in (layers or []) if str(x or "").strip()]
    if not clean_layers:
        clean_layers = [
            "distant multi-plane layered cardstock sky, horizon ridges, and paper clouds",
            "midground architectural skyline and terrain silhouettes separated by deep shadow gaps",
            "foreground interlocking primary cardstock subjects transferring golden paper bullion",
            "extreme-foreground dark cardstock framing edge for stage depth",
        ]
    layers_desc = "; then ".join(clean_layers[:4])
    action_text = (
        re.sub(r"\s+", " ", str(story_action or mechanism_desc or "")).strip()
        or "opposing cardstock structures shift weight while foreground figures and golden paper ingots move step-by-step across connected depth planes"
    )
    body_lines = [
        ln.strip()
        for ln in video_template.splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    joined = " ".join(body_lines)
    rendered = (
        joined.replace("{layers_desc}", layers_desc)
        .replace("{story_action}", action_text)
        .replace("{mechanism_desc}", action_text)
    )
    if len(rendered) > 1350:
        rendered = _truncate_whole_words(rendered, 1300) + ", zero morphing, zero added text"
    return rendered


def _truncate_whole_words(text: str, max_len: int = 44) -> str:
    """[PAPERCUT-V3.1] Truncates text cleanly on word boundaries (never chopping words mid-hyphen)."""
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip(" ,.;:-")
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned[:max_len].rsplit(" ", 1)[0].strip(" ,.;:-")
    return cut if len(cut) >= 6 else cleaned[:max_len].strip(" ,.;:-")


def _extract_grounded_stat_callout(narration: str, claims_summary: List[Dict[str, Any]]) -> Optional[str]:
    """[PAPERCUT-V3.1] Extracts an exact grounded numeric metric across KR/EN/VN/JP markets without hallucinating."""
    patterns = (
        r"(\d+(?:\.\d+)?\s*(?:조원|조|억원|억|만명|%|배))",
        r"(\d+(?:\.\d+)?\s*(?:tỷ|triệu|nghìn|lần|%))",
        r"(\d+(?:\.\d+)?\s*(?:兆円|億円|万人|倍|%))",
        r"([$£€]\d+(?:\.\d+)?[BMKT]?|\d+(?:\.\d+)?\s*(?:billion|million|trillion|%))",
    )
    for pat in patterns:
        m = re.search(pat, narration or "", flags=re.IGNORECASE)
        if m:
            cand = re.sub(r"\s+", "", m.group(1))
            return cand[:14] if len(cand) <= 14 else None
    for cl in claims_summary:
        metric = str(cl.get("metric") or "").strip()
        if metric and len(metric) <= 14 and any(ch.isdigit() for ch in metric):
            return metric
    return None


def _extract_scenes_json(raw_reply: str) -> List[Dict[str, Any]]:
    text = (raw_reply or "").strip()
    if "```" in text:
        blocks = re.findall(r"```(?:json)?\s*([\s\S]*?)```", text)
        if blocks:
            text = blocks[0].strip()
    cleaned = re.sub(r",\s*([}\]])", r"\1", text)
    s_i = cleaned.find("{")
    e_i = cleaned.rfind("}")
    if s_i != -1 and e_i > s_i:
        try:
            obj = json.loads(cleaned[s_i : e_i + 1])
            if isinstance(obj, dict) and isinstance(obj.get("scenes"), list):
                return obj["scenes"]
        except json.JSONDecodeError as exc:
            logger.debug("[papercut_director] Scene JSON object parse notice: %s", exc)
    a_i = cleaned.find("[")
    b_i = cleaned.rfind("]")
    if a_i != -1 and b_i > a_i:
        try:
            arr = json.loads(cleaned[a_i : b_i + 1])
            if isinstance(arr, list):
                return arr
        except json.JSONDecodeError as exc:
            logger.debug("[papercut_director] Scene JSON array parse notice: %s", exc)

    # Incremental object-level recovery when LLM response has minor syntax glitches or truncation
    if a_i != -1:
        decoder = json.JSONDecoder()
        recovered: List[Dict[str, Any]] = []
        pos = a_i + 1
        while pos < len(cleaned):
            nxt = cleaned.find("{", pos)
            if nxt == -1:
                break
            try:
                item, end_pos = decoder.raw_decode(cleaned, nxt)
                if isinstance(item, dict) and ("image_prompt" in item or "hero_object" in item):
                    recovered.append(item)
                pos = end_pos
            except json.JSONDecodeError:
                pos = nxt + 1
        if recovered:
            logger.warning("[papercut_director] Recovered %d scene objects from imperfect JSON", len(recovered))
            return recovered

    raise ValueError("Failed parsing JSON scenes array from ModelGateway papercut director response")


def audit_papercut_plan(plan: Dict[str, Any]) -> Dict[str, Any]:
    """Fail-closed quality gate enforcing v3 multi-subject 4-plane diorama structure and zero desk/text clutter."""
    violations: List[str] = []
    scenes = plan.get("scenes") or []
    dur = float(plan.get("duration") or 0.0)
    if not scenes:
        violations.append("Papercut plan has 0 scenes")
    if dur <= 0.0:
        violations.append(f"Invalid plan duration: {dur}")

    prev_end = 0.0
    prev_hero = ""
    prev_prompt = ""
    prev_mode = ""
    for i, sc in enumerate(scenes):
        st = float(sc.get("start", -1.0))
        en = float(sc.get("end", -1.0))
        if abs(st - prev_end) > 0.15:
            violations.append(f"Scene {i} timing gap/overlap: start={st}, prev_end={prev_end}")
        if en <= st:
            violations.append(f"Scene {i} invalid duration: {st}..{en}")
        prev_end = en

        hero = str(sc.get("hero_object") or "").strip()
        if not hero:
            violations.append(f"Scene {i} missing hero_object")
        elif hero.lower() == prev_hero.lower():
            violations.append(f"Scene {i} repeats previous hero_object '{hero}'")
        prev_hero = hero

        supp = sc.get("supporting_objects") or []
        if len(supp) > 5:
            violations.append(f"Scene {i} exceeds max 5 supporting_objects ({len(supp)})")

        layers = sc.get("back_to_front_layers") or []
        if len(layers) < 3:
            violations.append(f"Scene {i} requires >= 3 back_to_front_layers ({len(layers)})")

        c_mode = str(sc.get("choreography_mode") or sc.get("mechanism_family") or "").strip()
        if c_mode:
            if c_mode == prev_mode:
                violations.append(f"Scene {i} repeats previous choreography_mode '{c_mode}'")
            prev_mode = c_mode

        img_p = str(sc.get("image_prompt") or "").strip()
        img_low = img_p.lower()
        if "no text" not in img_low:
            violations.append(f"Scene {i} image_prompt missing 'no text' constraint")
        if not any(tok in img_low for tok in ("cardstock", "paper", "kraft", "papercut")):
            violations.append(f"Scene {i} image_prompt missing tactile cardstock/paper material cue")
        for bad in _BANNED_VISUAL_TERMS:
            if bad in img_low:
                violations.append(f"Scene {i} image_prompt contains banned visual term '{bad}'")
        if img_low == prev_prompt:
            violations.append(f"Scene {i} image_prompt duplicates previous scene")
        prev_prompt = img_low

        vid_raw = str(sc.get("video_prompt") or "").strip()
        vid_p = vid_raw.lower()
        if "locked" not in vid_p or ("back to front" not in vid_p and "back-to-front" not in vid_p):
            violations.append(f"Scene {i} video_prompt missing locked camera or back-to-front assembly")
        if len(vid_raw) > 1400:
            violations.append(f"Scene {i} video_prompt exceeds 1400 chars ({len(vid_raw)})")

        if len(scenes) > 1 and (en - st) < 1.0:
            violations.append(f"Scene {i} duration {(en - st):.3f}s is an ultra-short fragment (< 1.0s)")

        narr_txt = str(sc.get("narration") or "").strip()
        if narr_txt and re.search(r"(?<![A-Z0-9])[.!?。？！][\"'’”)]*\s+\S", narr_txt):
            violations.append(f"Scene {i} narration merges multiple sentences")

        if "beat" in sc:
            raw_beat = sc.get("beat")
            if not (isinstance(raw_beat, int) and not isinstance(raw_beat, bool) and 1 <= raw_beat <= 5):
                violations.append(f"Scene {i} beat {raw_beat!r} out of canonical 1..5 range")

        stat_tag = sc.get("stat_callout")
        if stat_tag is not None and len(str(stat_tag).strip()) > 16:
            violations.append(f"Scene {i} stat_callout exceeds 16 chars ({stat_tag!r})")

    if scenes and abs(prev_end - dur) > 0.25:
        violations.append(f"Last scene end {prev_end:.3f}s mismatches plan duration {dur:.3f}s")

    return {
        "passed": len(violations) == 0,
        "total_scenes": len(scenes),
        "violations": violations,
    }


def _synthesize_deterministic_scene_spec(idx: int, beat: Dict[str, Any]) -> Dict[str, Any]:
    """[PAPERCUT-V3.1] Domain-agnostic fallback diorama selector guided lightly by narration cues."""
    palettes = (
        "deep midnight navy, pale cream clouds, and warm ochre cardstock accents",
        "warm kraft tan, burnt umber hills, and muted crimson cardstock highlights",
        "charcoal slate grey, ivory horizon ridges, and terracotta cardstock structures",
        "sage-olive paper terrain, off-white sky bands, and copper-toned cardstock",
    )
    # Neutral story ensembles applicable across Tech, Economy, Geopolitics, Science, Health & History
    ensembles = (
        (
            "rotary cardstock printing press feeding folded broadsheets past operator silhouettes",
            ["creased kraft rotary press cylinder", "cutout reporters guiding folded broadsheet sheets"],
            ["layered city rooftops", "crimson dispatch seal-ribbon", "cream corrugated paper counter", "foreground dark press arch"],
            "rotary paper drum unspools stacked broadsheet pages across an arched ramp toward waiting silhouettes",
            "crimson folded dispatch ribbon",
        ),
        (
            "tilted copper cardstock balance scale weighing stacked civic blocks beneath folded storm ridges",
            ["oversized copper paper balance fulcrum", "cutout observers bracing tilting ivory pillars"],
            ["pleated amber accordion folds", "layered paper storm clouds", "recessed cream horizon terrace", "foreground dark cutout ridge"],
            "stacked cardstock weights shift one fulcrum pan lower while tensioned red thread pulls across depth planes",
            "copper fulcrum and crimson thread",
        ),
        (
            "hinged monumental civic gate opening toward converging silhouette ranks along a stepped causeway",
            ["hinged slate cardstock portal", "row of cutout figures advancing along a creased causeway"],
            ["punched-window background skyline", "sliced crimson cloud slabs", "tiered plaster-tone courtyard steps", "foreground dark archway corner"],
            "tall cardstock portal swings open step-by-step as ranks of cutout silhouettes march across the bridge",
            "terracotta facade and red paper thread",
        ),
        (
            "split archival chamber revealing recessed crimson folio tiers held by tiny cutout inspectors",
            ["parted slate cardstock facade columns", "tiny inspector cutouts lifting crimson folded folio ribbon"],
            ["deep slate sky tiers", "pleated cream stair treads", "scattered kraft tile blocks", "foreground silhouetted horizon ridge"],
            "monolithic columns part along torn seams as red paper ribbon tightens between foreground inspectors",
            "crimson evidence ribbon",
        ),
        (
            "crested crimson paper pressure waves rising between tiered horizon silhouettes and foreground pylons",
            ["tiered cardstock directional gauge dial", "anchored cream barrier pylon bracing advancing waves"],
            ["layered indigo storm ridges", "tiny signal flags on wooden pins", "recessed valley blocks", "foreground torn kraft parapet"],
            "crimson dial needle clicks into the danger sector while folded pressure waves crest against the midground pylon",
            "copper dial ring and crimson horizon strip",
        ),
    )
    narr_low = str(beat.get("narration") or "").lower()
    if any(k in narr_low for k in ("press", "report", "news", "edition", "journal", "보도", "영문판", "신문", "취재", "báo", "tin")):
        ens_idx = 0
    elif any(k in narr_low for k in ("warn", "risk", "crisis", "wave", "surge", "loss", "경고", "손실", "위기", "cảnh báo", "khủng hoảng")):
        ens_idx = 4
    elif any(k in narr_low for k in ("split", "audit", "secret", "expose", "hidden", "공개", "조사", "kiểm toán", "tiết lộ")):
        ens_idx = 3
    else:
        ens_idx = idx % len(ensembles)

    variant_tags = (
        "across recessed studio horizon tiers",
        "over stepped cardstock depth ridges",
        "beneath looming layered storm clouds",
        "along an arched ivory paper viaduct",
    )
    pal = palettes[idx % len(palettes)]
    ens_title, prim, supp, logic_txt, motif = ensembles[ens_idx]
    hero = f"{ens_title} {variant_tags[(idx // len(ensembles)) % len(variant_tags)]}"
    choreo_mode, choreo_desc = _STORY_CHOREOGRAPHY_MODES[idx % len(_STORY_CHOREOGRAPHY_MODES)]
    layers = [
        f"far atmospheric cardstock sky, layered clouds, and horizon ridge in {pal}",
        f"midground architectural and terrain relief with {supp[0]} and {supp[1]}",
        f"foreground interlocking ensemble of {prim[0]} and {prim[1]} ({logic_txt})",
        f"extreme-foreground framing edge of {supp[-1]} casting deep studio drop shadow",
    ]
    img_prompt = (
        f"Wide 16:9 2.5D multi-plane layered papercut diorama across 4 distinct Z-depth cardstock tiers: "
        f"{layers[0]}; midground featuring {supp[0]}, {supp[1]}, and {supp[2]}; "
        f"foreground interlocking ensemble where {prim[0]} connects physically with {prim[1]} — {logic_txt}; "
        f"framed at bottom corner by {supp[-1]}, recurring visual motif of {motif}. "
        f"Palette of {pal}, visible 200gsm cut paper edges, handmade glue seams, warm key rim lighting, deep directional studio shadows between depth planes, "
        f"strictly clean pure cardstock surfaces, {MANDATORY_IMAGE_SUFFIX}"
    )
    return {
        "idx": idx,
        "beat": (idx % 5) + 1,
        "choreography_mode": choreo_mode,
        "story_action": f"{logic_txt}; {choreo_desc}",
        "hero_object": hero,
        "primary_subjects": prim,
        "supporting_objects": supp,
        "interaction_logic": logic_txt,
        "continuity_motif": motif,
        "palette": pal,
        "back_to_front_layers": layers,
        "image_prompt": _clean_prompt_text(img_prompt),
    }


def direct_papercut_stopmotion_plan(
    run_id: str,
    transcript_segments: List[Dict[str, Any]],
    audio_path: Path,
    grounding_claims: Optional[List[Dict[str, Any]]] = None,
    market: str = "EN",
    title: str = "",
    max_duration_sec: Optional[float] = None,
    dry_run: bool = False,
    enable_stat_stamps: bool = False,
    min_beat_s: float = 2.4,
    max_beat_s: float = 5.8,
    burn_subtitles: Optional[bool] = None,
    stopmotion_fps: int = 8,
    vignette_strength: float = 0.58,
    blink_transition_frames: int = 2,
    bgm_db: float = -22.0,
    model: str = "claude-opus-5-5",
    fallback_model: Optional[str] = "gpt-6.2-astra",
    max_tokens: int = 16000,
    timeout_sec: float = 180.0,
    reasoning_effort: Optional[str] = "low",
) -> Dict[str, Any]:
    """Generates and validates a complete 2.5D multi-subject story papercut stop-motion plan (v3)."""
    eff_min_beat = max(1.8, float(min_beat_s or 2.4))
    eff_max_beat = max(eff_min_beat + 0.5, float(max_beat_s or 5.8))
    beats = segment_transcript_into_beats(
        transcript_segments,
        max_duration_sec=max_duration_sec,
        min_beat_s=eff_min_beat,
        max_beat_s=eff_max_beat,
    )
    duration = float(beats[-1]["end"])
    image_spec = IMAGE_PROMPT_SPEC_PATH.read_text(encoding="utf-8")
    video_template = VIDEO_PROMPT_SPEC_PATH.read_text(encoding="utf-8")

    claims_summary = [
        {
            "metric": c.get("metric") or c.get("quantified_value") or "",
            "fact": str(c.get("claim_text") or c.get("statement") or "")[:140],
        }
        for c in (grounding_claims or [])[:12]
        if isinstance(c, dict)
    ]

    raw_by_idx: Dict[int, Dict[str, Any]] = {}
    llm_telemetry: Dict[str, Any] = {}
    if not dry_run:
        from app.services.model_gateway import get_global_gateway

        gw = get_global_gateway()
        gw.begin_stage_telemetry()
        # [PAPERCUT-V3.1] Chunk size 3 + missing-beat recovery retry prevents 4th-item JSON cutoff fallback
        chunk_size = 3
        prev_continuity_motif = ""

        def _dispatch_batch(batch_beats: List[Dict[str, Any]]) -> None:
            nonlocal prev_continuity_motif
            user_payload = {
                "market": market,
                "episode_title": title or run_id,
                "total_episode_beats": len(beats),
                "batch_indices": [b["idx"] for b in batch_beats],
                "previous_continuity_motif": prev_continuity_motif or None,
                "beats": [
                    {
                        "idx": b["idx"],
                        "scene_id": b["scene_id"],
                        "duration_sec": b["duration_sec"],
                        "narration": b["narration"],
                    }
                    for b in batch_beats
                ],
                "factual_context": claims_summary,
            }
            raw_reply = gw.call_llm(
                prompt=json.dumps(user_payload, ensure_ascii=False, indent=2),
                system_prompt=image_spec,
                model=model,
                max_tokens=max_tokens,
                temperature=0.4,
                timeout=timeout_sec,
                fallback=fallback_model,
                reasoning_effort=reasoning_effort,
            )
            batch_items = _extract_scenes_json(raw_reply)
            valid_indices = {b["idx"] for b in batch_beats}
            for pos_i, item in enumerate(batch_items):
                if not isinstance(item, dict):
                    continue
                raw_idx = item.get("idx")
                target_idx = int(raw_idx) if isinstance(raw_idx, int) and raw_idx in valid_indices else batch_beats[min(pos_i, len(batch_beats) - 1)]["idx"]
                raw_by_idx[target_idx] = item
                if item.get("continuity_motif"):
                    prev_continuity_motif = str(item.get("continuity_motif")).strip()

        try:
            for start_i in range(0, len(beats), chunk_size):
                _dispatch_batch(beats[start_i : start_i + chunk_size])

            missing_beats = [b for b in beats if b["idx"] not in raw_by_idx]
            if missing_beats:
                logger.info("[papercut_director] Recovering %d dropped beats via micro-batches of 2...", len(missing_beats))
                for r_start in range(0, len(missing_beats), 2):
                    _dispatch_batch(missing_beats[r_start : r_start + 2])
        finally:
            llm_telemetry = gw.end_stage_telemetry()

    directed_scenes: List[Dict[str, Any]] = []
    used_heroes: set[str] = set()
    prev_choreo: str = ""
    llm_directed_count = 0
    fallback_count = 0
    max_stamps = max(2, int(round(len(beats) * 0.28))) if (enable_stat_stamps and len(beats) >= 6) else (1 if (enable_stat_stamps and len(beats) >= 3) else 0)
    stamps_assigned = 0
    last_stamp_idx = -3

    for idx, beat in enumerate(beats):
        llm_sc = raw_by_idx.get(idx) or {}
        is_llm = bool(llm_sc and (llm_sc.get("image_prompt") or llm_sc.get("hero_object")))
        if is_llm:
            llm_directed_count += 1
        else:
            fallback_count += 1
        fallback_sc = _synthesize_deterministic_scene_spec(idx, beat)

        hero = str(llm_sc.get("hero_object") or fallback_sc["hero_object"]).strip()
        if hero.lower() in used_heroes:
            hero = f"{hero} — {beat['scene_id']}"
        used_heroes.add(hero.lower())

        raw_chap = str(llm_sc.get("chapter_title") or "").strip()
        chapter_title = _truncate_whole_words(raw_chap, 44) if raw_chap else _truncate_whole_words(beat["narration"], 42)
        if not chapter_title:
            chapter_title = _truncate_whole_words(hero, 42)

        prim_raw = llm_sc.get("primary_subjects")
        primary_subjects = (
            [str(s).strip() for s in prim_raw[:3] if str(s).strip()]
            if isinstance(prim_raw, list) and len(prim_raw) >= 2
            else fallback_sc["primary_subjects"]
        )
        supp_raw = llm_sc.get("supporting_objects")
        supp = (
            [str(s).strip() for s in supp_raw[:5] if str(s).strip()]
            if isinstance(supp_raw, list) and supp_raw
            else fallback_sc["supporting_objects"]
        )
        layers_raw = llm_sc.get("back_to_front_layers")
        layers = (
            [str(x).strip() for x in layers_raw[:4] if str(x).strip()]
            if isinstance(layers_raw, list) and len(layers_raw) >= 3
            else fallback_sc["back_to_front_layers"]
        )
        palette = str(llm_sc.get("palette") or fallback_sc["palette"]).strip()
        interaction_logic = str(llm_sc.get("interaction_logic") or fallback_sc["interaction_logic"]).strip()
        continuity_motif = str(llm_sc.get("continuity_motif") or fallback_sc["continuity_motif"]).strip()

        choreo_mode = str(llm_sc.get("choreography_mode") or fallback_sc["choreography_mode"]).strip()
        if choreo_mode == prev_choreo or not choreo_mode:
            alt_idx = (idx + 1) % len(_STORY_CHOREOGRAPHY_MODES)
            choreo_mode, default_story_action = _STORY_CHOREOGRAPHY_MODES[alt_idx]
        else:
            default_story_action = fallback_sc["story_action"]
        prev_choreo = choreo_mode
        story_action = str(llm_sc.get("story_action") or default_story_action).strip()

        raw_img_prompt = str(llm_sc.get("image_prompt") or fallback_sc["image_prompt"]).strip()
        if not any(tok in raw_img_prompt.lower() for tok in ("cardstock", "paper", "kraft", "papercut")):
            raw_img_prompt = f"Wide 16:9 2.5D multi-plane layered papercut cardstock diorama: {raw_img_prompt}"
        img_prompt = _clean_prompt_text(raw_img_prompt)

        raw_vid_p = re.sub(r"\s+", " ", str(llm_sc.get("video_prompt") or "")).strip()
        raw_vid_low = raw_vid_p.lower()
        if len(raw_vid_p) >= 60:
            if "locked" not in raw_vid_low or ("back to front" not in raw_vid_low and "back-to-front" not in raw_vid_low):
                raw_vid_p = f"Strictly locked static tripod camera, back-to-front cardstock snap assembly: {raw_vid_p}"
            if len(raw_vid_p) > 1350:
                raw_vid_p = _truncate_whole_words(raw_vid_p, 1300) + ", zero added text, zero logos"
            vid_prompt = raw_vid_p
        else:
            vid_prompt = _render_video_prompt(layers, video_template, story_action=story_action)

        stat_callout: Optional[str] = None
        if enable_stat_stamps and stamps_assigned < max_stamps and (idx - last_stamp_idx) >= 2:
            raw_stat = llm_sc.get("stat_callout")
            cand_stat = str(raw_stat).strip() if raw_stat else _extract_grounded_stat_callout(beat["narration"], claims_summary)
            if cand_stat and cand_stat.lower() not in ("none", "null"):
                stat_callout = cand_stat[:14]
                stamps_assigned += 1
                last_stamp_idx = idx

        cam_meta = _CAMERA_METADATA_CYCLE[idx % len(_CAMERA_METADATA_CYCLE)]
        depth_motion = "locked_hero"
        trans_type = _TRANSITION_CYCLE[idx % len(_TRANSITION_CYCLE)]
        sc_id = beat["scene_id"]
        raw_llm_beat = llm_sc.get("beat")
        beat_num = (
            int(raw_llm_beat)
            if isinstance(raw_llm_beat, (int, float)) and not isinstance(raw_llm_beat, bool) and 1 <= int(raw_llm_beat) <= 5
            else min(5, 1 + (idx * 5) // max(1, len(beats)))
        )

        directed_scenes.append({
            "idx": idx,
            "scene_id": sc_id,
            "beat": beat_num,
            "start": beat["start"],
            "end": beat["end"],
            "duration_sec": beat["duration_sec"],
            "narration": beat["narration"],
            "chapter_title": chapter_title,
            "headline": chapter_title,
            "generation_source": "llm" if is_llm else "deterministic_fallback",
            "hero_object": hero,
            "primary_subjects": primary_subjects,
            "supporting_objects": supp,
            "interaction_logic": interaction_logic,
            "continuity_motif": continuity_motif,
            "choreography_mode": choreo_mode,
            "story_action": story_action,
            "depth_motion": depth_motion,
            "stat_callout": stat_callout,
            "transition_type": trans_type,
            "palette": palette,
            "back_to_front_layers": layers,
            "image_prompt": img_prompt,
            "video_prompt": vid_prompt,
            "camera_directive": "LOCKED_STATIC",
            "camera": cam_meta,
            "camera_movement": cam_meta,
            "bg_prompt": f"2.5D layered paper diorama backdrop: {layers[0]} [beat_{idx + 1:03d}]",
            "fg": [
                {
                    "id": f"fg_{idx + 1:03d}_01",
                    "prompt": f"Sculpted thick cardstock {hero} cutout element [scene_{idx + 1:03d}]",
                    "anchor_x": 0.5,
                    "anchor_y": 0.5,
                    "scale": 0.65,
                    "depth": 0.5,
                    "enter_at": 0.0,
                }
            ],
            "shots": [
                {
                    "shot_id": f"{sc_id}_SH_01",
                    "visual_prompt": img_prompt,
                    "flow_video_prompt": vid_prompt,
                    "camera_move": cam_meta,
                    "duration_sec": beat["duration_sec"],
                    "render_mode": "veo",
                }
            ],
        })

    plan: Dict[str, Any] = {
        "schema_version": "papercut_stopmotion.v3",
        "engine_version": "3.1",
        "engine": "papercut_stopmotion",
        "run_id": run_id,
        "episode_id": run_id,
        "title": title or run_id,
        "market": market,
        "audio": str(audio_path),
        "duration": round(duration, 3),
        "max_duration_cap_sec": max_duration_sec,
        "beat_duration_min_s": eff_min_beat,
        "beat_duration_max_s": eff_max_beat,
        "stopmotion_fps": int(stopmotion_fps),
        "enable_stat_stamps": bool(enable_stat_stamps),
        "vignette_strength": float(vignette_strength),
        "blink_transition_frames": int(blink_transition_frames),
        "bgm_db": float(bgm_db),
        "total_scenes": len(directed_scenes),
        "llm_directed_scenes": llm_directed_count,
        "fallback_scenes": fallback_count,
        "llm_telemetry": llm_telemetry,
        "scenes": directed_scenes,
    }
    if burn_subtitles is not None:
        plan["burn_subtitles"] = bool(burn_subtitles)
    audit = audit_papercut_plan(plan)
    plan["audit"] = audit
    if not audit["passed"]:
        raise RuntimeError("Papercut director plan failed audit: " + "; ".join(audit["violations"]))
    return plan


def write_papercut_outputs(episode_dir: Path, plan: Dict[str, Any]) -> Dict[str, Path]:
    """Writes papercut_plan.json, bulk_image_prompts.txt, flow_video_manifest.json, and director_plan.json."""
    from stages.s05_director_plan import FLOW_ACCOUNTS

    episode_dir = Path(episode_dir)
    episode_dir.mkdir(parents=True, exist_ok=True)
    scenes = plan.get("scenes") or []

    plan_path = episode_dir / "papercut_plan.json"
    plan_path.write_text(json.dumps(plan, indent=2, ensure_ascii=False), encoding="utf-8")

    # Numbered single-line prompts ready for Google Flow bulk image generation
    bulk_lines = [f"{i + 1}. {sc['image_prompt']}" for i, sc in enumerate(scenes)]
    bulk_path = episode_dir / "bulk_image_prompts.txt"
    bulk_path.write_text("\n".join(bulk_lines) + "\n", encoding="utf-8")

    flow_clips = []
    for idx, sc in enumerate(scenes):
        sc_id = sc["scene_id"]
        slot = FLOW_ACCOUNTS[idx % len(FLOW_ACCOUNTS)]
        flow_clips.append({
            "scene_id": sc_id,
            "output_filename": f"clip_{sc_id.lower()}.mp4",
            "prompt": sc["video_prompt"],
            "video_prompt": sc["video_prompt"],
            "narration": sc["narration"],
            "duration_sec": sc["duration_sec"],
            "account_slot": slot,
            "flow_slot": slot,
        })

    manifest_obj = {
        "schema_version": "flow_video_manifest.v1",
        "episode_id": plan["run_id"],
        "engine": "papercut_stopmotion",
        "accounts_used": list(FLOW_ACCOUNTS),
        "total_clips": len(flow_clips),
        "clips": flow_clips,
    }
    manifest_path = episode_dir / "flow_video_manifest.json"
    manifest_path.write_text(json.dumps(manifest_obj, indent=2, ensure_ascii=False), encoding="utf-8")

    dp_obj = {
        "schema_version": "director_plan.papercut.v1",
        "project_id": plan["run_id"],
        "episode_id": plan["run_id"],
        "task_id": plan["run_id"],
        "title": plan.get("title") or plan["run_id"],
        "engine": "papercut_stopmotion",
        "audio_duration": plan["duration"],
        "runtime_seconds": plan["duration"],
        "total_scenes": len(scenes),
        "scenes": scenes,
    }
    dp_path = episode_dir / "director_plan.json"
    dp_path.write_text(json.dumps(dp_obj, indent=2, ensure_ascii=False), encoding="utf-8")

    return {
        "papercut_plan": plan_path,
        "bulk_image_prompts": bulk_path,
        "flow_video_manifest": manifest_path,
        "director_plan": dp_path,
    }
