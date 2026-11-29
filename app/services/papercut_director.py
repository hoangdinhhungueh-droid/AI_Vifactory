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

_MECHANISM_FAMILIES: tuple[tuple[str, str], ...] = (
    ("shell_split_reveal", "interlocking cardstock casing splits open along die-cut seams to expose nested inner bullion and relief chambers"),
    ("nested_gear_cascade", "multi-plane paper cogs and notched cardstock wheels ratchet cleanly forward while outer frame rings snap open"),
    ("red_yarn_snap_tether", "taut crimson paper cords and brass cardstock pins yank separated tiered layers into crisp multi-depth tension"),
    ("caliper_compression_burst", "heavy folded cardstock jaws compress a central paper core causing cut paper discs and slips to burst outward"),
    ("paper_strata_peel_up", "concentric stepped kraft and slate cardstock ridges peel upward sequentially to reveal recessed amber chambers beneath"),
    ("domino_vault_unfold", "pleated accordion paper ribs and stacked cardstock arches fan outward cleanly like an exploding pop-up engine"),
    ("stamp_confetti_impact", "stepped cardstock piston slams cleanly downward scattering miniature cut-paper scraps from inner recessed cavities"),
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


def segment_transcript_into_beats(
    transcript_segments: List[Dict[str, Any]],
    max_duration_sec: Optional[float] = None,
    min_beat_s: float = 2.2,
    max_beat_s: float = 3.9,
) -> List[Dict[str, Any]]:
    """Partitions Whisper words into contiguous 1-beat = 1-visual-cut diorama segments."""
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
    beats: List[Dict[str, Any]] = []
    cur_group: List[Dict[str, Any]] = []
    beat_start = 0.0

    for idx, w in enumerate(words):
        cur_group.append(w)
        span = w["end"] - beat_start
        remaining_words = len(words) - 1 - idx
        remaining_time = total_dur - w["end"]
        can_flush = span >= min_beat_s and (remaining_time >= min_beat_s or remaining_words == 0)
        must_flush = span >= max_beat_s and (remaining_time >= min_beat_s * 0.75 or remaining_words == 0)

        flush = False
        if remaining_words == 0:
            flush = True
        elif can_flush and _is_sentence_end(w["word"]):
            flush = True
        elif can_flush and span >= 2.7 and _is_clause_end(w["word"]):
            flush = True
        elif must_flush:
            flush = True

        if flush and cur_group:
            end_t = round(total_dur if remaining_words == 0 else float(w["end"]), 3)
            beats.append({
                "idx": len(beats),
                "scene_id": f"SCENE_{len(beats) + 1:02d}",
                "start": round(beat_start, 3),
                "end": end_t,
                "duration_sec": round(end_t - beat_start, 3),
                "narration": " ".join(x["word"] for x in cur_group).strip(),
                "words": list(cur_group),
            })
            cur_group = []
            beat_start = end_t

    # Enforce <= max_beat_s by splitting any oversized multi-word beat at measured word boundaries
    normalized_beats: List[Dict[str, Any]] = []
    cap_beat_s = min(max_beat_s, 3.85)
    for b in beats:
        b_words = b.get("words") or []
        if b["duration_sec"] > max_beat_s and len(b_words) >= 4:
            chunks: List[List[Dict[str, Any]]] = [b_words]
            while any((ch[-1]["end"] - ch[0]["start"]) > cap_beat_s and len(ch) >= 4 for ch in chunks):
                next_chunks: List[List[Dict[str, Any]]] = []
                for ch in chunks:
                    if (ch[-1]["end"] - ch[0]["start"]) > cap_beat_s and len(ch) >= 4:
                        mid_i = len(ch) // 2
                        next_chunks.append(ch[:mid_i])
                        next_chunks.append(ch[mid_i:])
                    else:
                        next_chunks.append(ch)
                if len(next_chunks) == len(chunks):
                    break
                chunks = next_chunks

            cur_s = float(b["start"])
            for c_idx, ch in enumerate(chunks):
                c_end = float(b["end"]) if c_idx == len(chunks) - 1 else round(float(ch[-1]["end"]), 3)
                normalized_beats.append({
                    "idx": len(normalized_beats),
                    "scene_id": f"SCENE_{len(normalized_beats) + 1:02d}",
                    "start": round(cur_s, 3),
                    "end": round(c_end, 3),
                    "duration_sec": round(c_end - cur_s, 3),
                    "narration": " ".join(x["word"] for x in ch).strip(),
                    "words": list(ch),
                })
                cur_s = round(c_end, 3)
        else:
            normalized_beats.append({
                "idx": len(normalized_beats),
                "scene_id": f"SCENE_{len(normalized_beats) + 1:02d}",
                "start": b["start"],
                "end": b["end"],
                "duration_sec": b["duration_sec"],
                "narration": b["narration"],
                "words": b_words,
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
    mechanism_desc: Optional[str] = None,
) -> str:
    clean_layers = [re.sub(r"\s+", " ", str(x or "")).strip() for x in (layers or []) if str(x or "").strip()]
    if not clean_layers:
        clean_layers = [
            "distant multi-plane paper skyline clouds and horizon hills",
            "midground sculpted cardstock architecture and arches",
            "foreground nested cardstock mechanism housing interlocking inner cores",
        ]
    layers_desc = "; then ".join(clean_layers[:3])
    mech_text = (
        re.sub(r"\s+", " ", str(mechanism_desc or "")).strip()
        or "outer cardstock shell hinges split cleanly along die-cut seams to expose rotating inner paper gears and stacked discs"
    )
    body_lines = [
        ln.strip()
        for ln in video_template.splitlines()
        if ln.strip() and not ln.strip().startswith("#")
    ]
    joined = " ".join(body_lines)
    return joined.replace("{layers_desc}", layers_desc).replace("{mechanism_desc}", mech_text)


def _extract_grounded_stat_callout(narration: str, claims_summary: List[Dict[str, Any]]) -> Optional[str]:
    """Extracts an exact grounded numeric metric from narration or S02 claims without hallucinating."""
    m_kr = re.search(r"(\d+(?:\.\d+)?\s*(?:조원|조|억원|억|%|배))", narration or "")
    if m_kr:
        cand = re.sub(r"\s+", "", m_kr.group(1))
        return cand[:12] if len(cand) <= 12 else None
    m_en = re.search(r"(\$\d+(?:\.\d+)?[BMKT]?|\d+(?:\.\d+)?%)", narration or "")
    if m_en:
        cand = m_en.group(1).strip()
        return cand[:12] if len(cand) <= 12 else None
    for cl in claims_summary:
        metric = str(cl.get("metric") or "").strip()
        if metric and len(metric) <= 12 and any(ch.isdigit() for ch in metric):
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
    """Fail-closed quality gate enforcing Hh0zvOU1eeE diorama structure and zero desk/text clutter."""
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
        if len(supp) > 3:
            violations.append(f"Scene {i} exceeds max 3 supporting_objects ({len(supp)})")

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

        vid_p = str(sc.get("video_prompt") or "").lower()
        if "locked" not in vid_p or ("back to front" not in vid_p and "back-to-front" not in vid_p):
            violations.append(f"Scene {i} video_prompt missing locked camera or back-to-front assembly")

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
    palettes = (
        "warm kraft tan, muted ochre, and soft cream cardstock shadows",
        "deep slate navy, pale ivory cardstock clouds, and brushed amber accent paper",
        "aged sandstone brown, charcoal silhouette cutouts, and muted crimson accent strip",
        "sage-olive folded hills, warm sand cardstock, and off-white paper horizon",
    )
    heroes = (
        "split-casing folded cardstock financial vault revealing interlocking brass paper gears",
        "nested kraft paper cargo scale with bursting stacked gold paper bullion core",
        "cutaway navy paper bank dome with hinged facade exposing rotating inner cogwheels",
        "terracotta cardstock compression press ejecting thin cream ledger discs outward",
        "stepped hourglass vault housing layered concentric paper chambers connected by red yarn",
        "monolithic charcoal paper bridge splitting open to drop accordion-folded arches",
    )
    variant_tags = (
        "with exposed inner hinge assembly",
        "over tiered cardstock fault ridges",
        "framed by deep stepped paper bays",
        "with tensioned red yarn anchor pins",
        "beside cut kraft counterweights",
        "set in recessed slate relief",
    )
    pal = palettes[idx % len(palettes)]
    hero = f"{heroes[idx % len(heroes)]} {variant_tags[(idx // len(heroes)) % len(variant_tags)]}"
    mech_family, mech_desc = _MECHANISM_FAMILIES[idx % len(_MECHANISM_FAMILIES)]
    layers = [
        f"layered paper sky and distant atmospheric skyline cutout in {pal}",
        "midground tiered folded cardstock terrain ridges and minimal supporting silhouettes",
        f"foreground nested focal {hero} with interlocking die-cut seams and glue joints",
    ]
    img_prompt = (
        f"Wide 16:9 2.5D nested layered papercut diorama featuring one dominant dissectable hero assembly: {hero}, "
        f"flanked by two subtle folded supporting cardstock silhouettes over tiered paper terrain and layered clouds, "
        f"palette of {pal}, generous negative space, soft directional studio lighting casting deep physical shadow gaps between inner and outer paper planes, "
        f"thick textured cardstock and kraft paper with visible cut edges, {MANDATORY_IMAGE_SUFFIX}"
    )
    return {
        "idx": idx,
        "beat": (idx % 5) + 1,
        "mechanism_family": mech_family,
        "mechanism_desc": mech_desc,
        "hero_object": hero,
        "supporting_objects": ["distant cardstock skyline", "layered paper horizon clouds"],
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
) -> Dict[str, Any]:
    """Generates and validates a complete 2.5D nested papercut stop-motion diorama plan."""
    beats = segment_transcript_into_beats(transcript_segments, max_duration_sec=max_duration_sec)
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
    if not dry_run:
        from app.services.model_gateway import get_global_gateway

        gw = get_global_gateway()
        chunk_size = 8
        for start_i in range(0, len(beats), chunk_size):
            batch = beats[start_i : start_i + chunk_size]
            user_payload = {
                "market": market,
                "episode_title": title or run_id,
                "total_episode_beats": len(beats),
                "batch_range": f"{start_i}..{start_i + len(batch) - 1}",
                "beats": [
                    {
                        "idx": b["idx"],
                        "scene_id": b["scene_id"],
                        "duration_sec": b["duration_sec"],
                        "narration": b["narration"],
                    }
                    for b in batch
                ],
                "factual_context": claims_summary,
            }
            raw_reply = gw.call_llm(
                prompt=json.dumps(user_payload, ensure_ascii=False, indent=2),
                system_prompt=image_spec,
                max_tokens=4800,
                temperature=0.4,
                timeout=120.0,
                fallback="gpt-6.1-sol",
            )
            batch_items = _extract_scenes_json(raw_reply)
            for pos_i, item in enumerate(batch_items):
                if not isinstance(item, dict):
                    continue
                target_idx = int(item.get("idx")) if isinstance(item.get("idx"), int) else (start_i + pos_i)
                raw_by_idx[target_idx] = item

    directed_scenes: List[Dict[str, Any]] = []
    used_heroes: set[str] = set()
    prev_mech: str = ""
    max_stamps = max(2, int(round(len(beats) * 0.28))) if len(beats) >= 6 else (1 if len(beats) >= 3 else 0)
    stamps_assigned = 0
    last_stamp_idx = -3

    for idx, beat in enumerate(beats):
        llm_sc = raw_by_idx.get(idx) or {}
        fallback_sc = _synthesize_deterministic_scene_spec(idx, beat)

        hero = str(llm_sc.get("hero_object") or fallback_sc["hero_object"]).strip()
        if hero.lower() in used_heroes:
            hero = f"{hero} (variant {idx + 1})"
        used_heroes.add(hero.lower())

        supp_raw = llm_sc.get("supporting_objects")
        supp = [str(s).strip() for s in supp_raw[:3] if str(s).strip()] if isinstance(supp_raw, list) else fallback_sc["supporting_objects"]
        layers_raw = llm_sc.get("back_to_front_layers")
        layers = [str(x).strip() for x in layers_raw[:3] if str(x).strip()] if isinstance(layers_raw, list) else fallback_sc["back_to_front_layers"]
        palette = str(llm_sc.get("palette") or fallback_sc["palette"]).strip()

        mech_family = str(llm_sc.get("mechanism_family") or fallback_sc["mechanism_family"]).strip()
        if mech_family == prev_mech or not mech_family:
            alt_idx = (idx + 1) % len(_MECHANISM_FAMILIES)
            mech_family, default_mech_desc = _MECHANISM_FAMILIES[alt_idx]
        else:
            default_mech_desc = fallback_sc["mechanism_desc"]
        prev_mech = mech_family
        mech_desc = str(llm_sc.get("mechanism_desc") or default_mech_desc).strip()

        raw_img_prompt = str(llm_sc.get("image_prompt") or fallback_sc["image_prompt"]).strip()
        if not any(tok in raw_img_prompt.lower() for tok in ("cardstock", "paper", "kraft", "papercut")):
            raw_img_prompt = f"Wide 16:9 2.5D nested layered papercut cardstock diorama: {raw_img_prompt}"
        img_prompt = _clean_prompt_text(raw_img_prompt)

        raw_vid_p = str(llm_sc.get("video_prompt") or "").strip()
        raw_vid_low = raw_vid_p.lower()
        if (
            len(raw_vid_p) >= 90
            and "locked" in raw_vid_low
            and ("back to front" in raw_vid_low or "back-to-front" in raw_vid_low)
        ):
            vid_prompt = raw_vid_p
        else:
            vid_prompt = _render_video_prompt(layers, video_template, mechanism_desc=mech_desc)

        stat_callout: Optional[str] = None
        if stamps_assigned < max_stamps and (idx - last_stamp_idx) >= 2:
            raw_stat = llm_sc.get("stat_callout")
            cand_stat = str(raw_stat).strip() if raw_stat else _extract_grounded_stat_callout(beat["narration"], claims_summary)
            if cand_stat and cand_stat.lower() not in ("none", "null"):
                stat_callout = cand_stat[:14]
                stamps_assigned += 1
                last_stamp_idx = idx

        cam_meta = _CAMERA_METADATA_CYCLE[idx % len(_CAMERA_METADATA_CYCLE)]
        trans_type = _TRANSITION_CYCLE[idx % len(_TRANSITION_CYCLE)]
        sc_id = beat["scene_id"]

        directed_scenes.append({
            "idx": idx,
            "scene_id": sc_id,
            "beat": int(llm_sc.get("beat") or min(5, 1 + (idx * 5) // max(1, len(beats)))),
            "start": beat["start"],
            "end": beat["end"],
            "duration_sec": beat["duration_sec"],
            "narration": beat["narration"],
            "headline": hero[:42],
            "hero_object": hero,
            "supporting_objects": supp,
            "mechanism_family": mech_family,
            "mechanism_desc": mech_desc,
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
        "schema_version": "papercut_stopmotion.v2",
        "engine": "papercut_stopmotion",
        "run_id": run_id,
        "episode_id": run_id,
        "title": title or run_id,
        "market": market,
        "audio": str(audio_path),
        "duration": round(duration, 3),
        "max_duration_cap_sec": max_duration_sec,
        "stopmotion_fps": 12,
        "enable_stat_stamps": True,
        "vignette_strength": 0.58,
        "blink_transition_frames": 2,
        "total_scenes": len(directed_scenes),
        "scenes": directed_scenes,
    }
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
        flow_clips.append({
            "scene_id": sc_id,
            "output_filename": f"clip_{sc_id.lower()}.mp4",
            "prompt": sc["video_prompt"],
            "video_prompt": sc["video_prompt"],
            "narration": sc["narration"],
            "duration_sec": sc["duration_sec"],
            "account_slot": FLOW_ACCOUNTS[idx % len(FLOW_ACCOUNTS)],
        })

    manifest_obj = {
        "schema_version": "flow_video_manifest.v1",
        "episode_id": plan["run_id"],
        "engine": "papercut_stopmotion",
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
