#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stages/s05_director_plan.py — Stage S5: Vox-Style Director Plan & Prompts (AVF-STAB-001).

Implements Stage Shape Standard. Encodes Prompt 2 (Director & Image) and Prompt 3 (Universal Video Prompt).
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from core.config import CANONICAL_FLOW_ACCOUNTS, RunContext
from core.contracts.stages import (
    AssetRegistry,
    AssetRegistryItem,
    Chunk,
    Provenance,
    Scene,
    Shot,
    StageArtifact,
    StageID,
)
from core.gates import emit_artifact, validate_artifact
from tools.codemap.runtime import pipeline_stage
from vox.planner import plan_scenes_from_script

logger = logging.getLogger("s05_director_plan")

STAGE: StageID = StageID.S5_DIRECTOR_PLAN

__all__ = [
    "STAGE",
    "run",
    "build_vox_scene_prompts",
    "plan_scenes_from_script",
    "partition_timeline_into_chunks",
    "build_master_asset_registry",
    "validate_and_sanitize_director_plan",
    "generate_7acc_flow_manifest",
    "FLOW_ACCOUNTS"
]

FLOW_ACCOUNTS: List[str] = list(CANONICAL_FLOW_ACCOUNTS)

CANONICAL_DOCUMENTARY_CAMERA_DIRECTIVES: List[str] = [
    "TOP_DOWN_TRACKING",
    "RAKE_30_RACK_FOCUS",
    "LATERAL_WHIP_PAN",
    "DUTCH_FORENSIC_SNAP",
    "ORBIT_ARC_15",
    "SURFACE_MACRO_GLIDE"
]

CANONICAL_H_CYCLE: List[str] = [
    "H7_DISPLACE",
    "H1_IMPACT",
    "H2_CONSTRAINT",
    "H4_TETHER",
    "H5_OPTICAL",
    "H6_MARK",
    "H3_SEVER"
]


class SceneKinematicHistory:
    """Tracks scene kinematic states and enforces strict Anti-Repetition invariants (Rule 125, 140)."""

    def __init__(self) -> None:
        self.history: List[Dict[str, str]] = []
        self.h_cycle = list(CANONICAL_H_CYCLE)
        self.camera_pool = list(CANONICAL_DOCUMENTARY_CAMERA_DIRECTIVES)
        self.h_to_cameras = {
            "H1_IMPACT": ["RAKE_30_RACK_FOCUS", "DUTCH_FORENSIC_SNAP", "TOP_DOWN_TRACKING"],
            "H2_CONSTRAINT": ["RAKE_30_RACK_FOCUS", "SURFACE_MACRO_GLIDE", "TOP_DOWN_TRACKING"],
            "H3_SEVER": ["LATERAL_WHIP_PAN", "RAKE_30_RACK_FOCUS", "DUTCH_FORENSIC_SNAP"],
            "H4_TETHER": ["LATERAL_WHIP_PAN", "TOP_DOWN_TRACKING", "ORBIT_ARC_15"],
            "H5_OPTICAL": ["SURFACE_MACRO_GLIDE", "ORBIT_ARC_15", "RAKE_30_RACK_FOCUS"],
            "H6_MARK": ["TOP_DOWN_TRACKING", "SURFACE_MACRO_GLIDE", "LATERAL_WHIP_PAN"],
            "H7_DISPLACE": ["TOP_DOWN_TRACKING", "ORBIT_ARC_15", "RAKE_30_RACK_FOCUS"],
        }

    def allocate_next(self, idx: int, sentence: str = "", existing_h: Optional[str] = None) -> Tuple[str, str]:
        last_h = self.history[-1]["h_family"] if self.history else None
        last_cam = self.history[-1]["camera_directive"] if self.history else None
        prev_cam = self.history[-2]["camera_directive"] if len(self.history) >= 2 else None

        # 1. Determine H-family ensuring no two consecutive scenes share the same
        if existing_h and existing_h != last_h:
            h_fam = existing_h
        else:
            cand_h = self.h_cycle[idx % len(self.h_cycle)]
            if cand_h == last_h:
                cand_h = self.h_cycle[(idx + 1) % len(self.h_cycle)]
            h_fam = cand_h

        # 2. Select compatible camera directive with anti-repetition invariant
        compatible_cams = self.h_to_cameras.get(h_fam, self.camera_pool)
        filtered_cams = [c for c in compatible_cams if c != last_cam and c != prev_cam]
        if not filtered_cams:
            filtered_cams = [c for c in compatible_cams if c != last_cam]
        if not filtered_cams:
            filtered_cams = [c for c in self.camera_pool if c != last_cam]

        chosen_cam = filtered_cams[idx % len(filtered_cams)]
        self.history.append({"scene_index": str(idx), "h_family": h_fam, "camera_directive": chosen_cam})
        return h_fam, chosen_cam


def generate_7acc_flow_manifest(target_dir: Path, episode_id: str, scenes: List[Any]) -> Dict[str, Any]:
    """Generates canonical flow_video_manifest.json for Google Flow (Veo 3.1 / Omni 1.1 Flash)
    with guaranteed round-robin rotation across 7 accounts (Rule 125, 128, 132).
    """
    clips = []
    for idx, s in enumerate(scenes):
        slot = FLOW_ACCOUNTS[idx % len(FLOW_ACCOUNTS)]
        sc_id = getattr(s, "scene_id", None) or (s.get("scene_id") if isinstance(s, dict) else f"SCENE_{idx+1:02d}")
        out_fn = f"clip_{sc_id.lower()}.mp4"
        i2v_prompt = (
            getattr(s, "i2v_prompt_omni", None)
            or getattr(s, "i2v_prompt_google_flow", None)
            or (s.get("i2v_prompt_omni") if isinstance(s, dict) else "")
            or (s.get("i2v_prompt_google_flow") if isinstance(s, dict) else "")
            or (s.get("flow_video_prompt") if isinstance(s, dict) else "")
            or ""
        )
        dur = float(
            getattr(s, "duration_est_sec", None)
            or (s.get("duration_s") if isinstance(s, dict) else None)
            or (s.get("duration_sec") if isinstance(s, dict) else None)
            or (s.get("duration_est_sec") if isinstance(s, dict) else None)
            or 5.0
        )
        hero = getattr(s, "hero_cutout_object", None) or (s.get("hero_cutout_object") if isinstance(s, dict) else "")
        cam = getattr(s, "camera_directive", None) or (s.get("camera_directive") if isinstance(s, dict) else "STATIC_OVERHEAD")
        h_fam = (
            getattr(s, "h_family", None)
            or (s.get("h_family") if isinstance(s, dict) else "")
            or ""
        )

        if not i2v_prompt:
            try:
                from app.services.semantic_evidence_extractor import extract_evidence_for_sentence
                from core.market_resolver import resolve_canonical_market
                sentence_val = (
                    getattr(s, "narration", "")
                    or getattr(s, "narration_text", "")
                    or getattr(s, "headline", "")
                    or (s.get("narration") if isinstance(s, dict) else "")
                    or (s.get("sentence") if isinstance(s, dict) else "")
                    or "investigation"
                )
                market_val = resolve_canonical_market(market_raw=getattr(s, "market", None) or (s.get("market") if isinstance(s, dict) else None) or episode_id.split("_")[0])
                ev = extract_evidence_for_sentence(sentence_val, market=market_val, scene_id=sc_id)
                h_fam_val = h_fam or "H1_IMPACT"
                hero = hero or ev.hero_anchor_prop
                t_assembly = max(2.5, min(5.0, round(dur * 0.65, 1)))
                t_living = max(1.5, round(dur - t_assembly, 1))
                i2v_prompt = (
                    f"Slow continuous documentary camera dolly-in (~8% push-in toward the focal evidence over the full shot) with 3-plane parallax depth. "
                    f"Handcrafted tactile paper-collage diorama on aged archival cream newsprint. "
                    f"All documents remain anchored firmly in place on the newsprint desk, strictly zero gravity falling, zero sheets dropping from above. "
                    f"A thick red directional route line draws on progressively across {ev.hero_anchor_prop}, "
                    f"while {ev.interacting_tool_prop} {ev.tactile_action_verb}, causing {ev.physical_reaction} and leaving {ev.tactile_residue}. "
                    f"Living paper grain vibration and subtle tactile shadow breathing at 12fps on twos. "
                    f"Strictly zero human hands, zero live-action body parts, zero falling paper, zero slideshow transitions, zero 3D CGI photorealism, zero 3D metallic physics."
                )
            except Exception as _gen_err:
                logger.debug(f"Manifest i2v prompt fallback notice: {_gen_err}")

        clips.append({
            "scene_id": sc_id,
            "clip_index": idx + 1,
            "flow_slot": slot,
            "output_filename": out_fn,
            "prompt": i2v_prompt,
            "duration_sec": dur,
            "hero_cutout_object": hero,
            "camera_directive": cam,
            "h_family": h_fam,
        })

    manifest = {
        "episode_id": episode_id,
        "format": "FLOW_VEO_7_ACCOUNT_DISPATCH",
        "total_clips": len(clips),
        "accounts_used": FLOW_ACCOUNTS,
        "clips": clips
    }
    target_dir.mkdir(parents=True, exist_ok=True)
    man_path = target_dir / "flow_video_manifest.json"
    with open(man_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, ensure_ascii=False)
    logger.info(f"[s05_director_plan] Generated flow_video_manifest.json ({len(clips)} clips) -> {man_path}")
    return manifest


def build_vox_scene_prompts(
    scene: Scene,
    idx: int,
    total_scenes: int,
    prev_scene: Optional[Scene] = None,
    market: Optional[str] = None,
    camera_directive: Optional[str] = None,
    h_family: Optional[str] = None
) -> Dict[str, Any]:
    """Decomposes scene into rich Vox Physical Objects, Kinematics, Omni and Google Flow I2V Prompts."""
    headline = scene.headline or f"BEAT {idx+1:02d}"
    color = scene.color_accent or "Vox Yellow #F2C230 & Navy #1B2B4A"
    sentence_text = getattr(scene, "narration_text", "") or getattr(scene, "sentence", "") or getattr(scene, "narration", "") or headline
    market_str = market or getattr(scene, "market", "EN") or "EN"

    if scene.duration_est_sec and float(scene.duration_est_sec) > 0.0:
        dur = float(scene.duration_est_sec)
    else:
        from core.pacing_budgeter import estimate_calibrated_speech_duration
        dur = estimate_calibrated_speech_duration(sentence_text, market=market_str, docudrama_tempo=True)

    from app.services.semantic_evidence_extractor import extract_evidence_for_sentence
    sc_id_str = getattr(scene, "scene_id", f"SCENE_{idx+1:02d}")
    evidence = extract_evidence_for_sentence(sentence_text, market=market_str, scene_id=sc_id_str)

    # Rule 141 (Claim-to-Evidence Binding): Ignore visual_metaphor if it's merely a sentence/narration copy
    raw_metaphor = getattr(scene, "visual_metaphor", "") or ""
    is_narration_copy = (
        raw_metaphor and (
            raw_metaphor.strip() == sentence_text.strip()
            or raw_metaphor.strip() == headline.strip()
            or raw_metaphor.strip() == getattr(scene, "narration", "").strip()
            or "Tactile editorial evidence" in raw_metaphor
            or "Forensic visual evidence" in raw_metaphor
            or "evidence exhibit for" in raw_metaphor
            or "evidence for B" in raw_metaphor
            or "Tactile evidence" in raw_metaphor
            or "tactile evidence" in raw_metaphor.lower()
            or "evidence" in raw_metaphor.lower()
        )
    )
    # Resolve hero cutout object: prioritize planned hero object from ClaudeVoxDirector
    planned_hero = getattr(scene, "hero_cutout_object", None) or (scene.get("hero_cutout_object") if isinstance(scene, dict) else None)
    if planned_hero and not is_narration_copy and len(planned_hero) >= 5 and "evidence" not in planned_hero.lower():
        hero_obj = planned_hero
    elif is_narration_copy or not raw_metaphor:
        hero_obj = evidence.hero_anchor_prop
    else:
        hero_obj = raw_metaphor
    tool_prop = evidence.interacting_tool_prop
    desk_surface = "Aged archival cream newsprint"

    # Pick dynamic documentary camera movement with anti-repetition (Rule 140)
    resolved_camera_directive = (
        camera_directive
        or getattr(scene, "camera_directive", None)
        or CANONICAL_DOCUMENTARY_CAMERA_DIRECTIVES[idx % len(CANONICAL_DOCUMENTARY_CAMERA_DIRECTIVES)]
    )
    resolved_h_family = (
        h_family
        or getattr(scene, "h_family", None)
        or CANONICAL_H_CYCLE[idx % len(CANONICAL_H_CYCLE)]
    )
    camera_directive = resolved_camera_directive
    camera_move = CANONICAL_CAMERA_MOVES[idx % len(CANONICAL_CAMERA_MOVES)]

    # 1. Physical Objects Breakdown & Objects Roster
    objects = [
        {
            "id": f"o{idx+1}_1",
            "name": hero_obj,
            "attributes": ["tactile paper cutout", "2-4px deckle edge", "soft drop shadow"],
            "role": "primary"
        },
        {
            "id": f"o{idx+1}_2",
            "name": tool_prop,
            "attributes": ["tactile documentary prop", "forensic inspection artifact"],
            "role": "secondary"
        },
        {
            "id": f"o{idx+1}_3",
            "name": f"aged desk backdrop ({desk_surface})",
            "attributes": [desk_surface, "vintage print halftone grid", "creased archival paper"],
            "role": "backdrop"
        }
    ]

    objects_roster = [
        {
            "object_id": f"o{idx+1}_1",
            "name": f"asset_doc_{idx+1:03d}",
            "type": "paper_cutout",
            "texture_spec": "Halftone black-and-white 60lpi print with crisp 3px white deckle edge and 2mm flat drop shadow"
        },
        {
            "object_id": f"o{idx+1}_2",
            "name": f"asset_tool_{str(getattr(evidence.archetype, 'value', evidence.archetype)).lower()}",
            "type": "investigative_tool",
            "texture_spec": f"Tactile {tool_prop} with sharp edge contrast and documentary lighting"
        }
    ]

    # 2. Kinematics Actions Breakdown & Second-by-Second Decomposition (S0 -> S1 -> S2)
    t_entry_end = min(1.5, round(dur * 0.3, 1))
    t_hold_start = max(t_entry_end + 1.0, round(dur - 1.0, 1))
    # Opuscar Readcheck formula hold calculation: hold >= max(1.8s, chars/4.5 + 1.5s, VO + 0.6s)
    chars_cnt = len(sentence_text.strip()) if sentence_text else 0
    readcheck_min_hold = max(1.8, (chars_cnt / 4.5) + 1.5, dur * 0.4)
    t_hold_start = max(t_entry_end + 0.3, round(dur - min(dur - t_entry_end - 0.3, readcheck_min_hold), 1))

    # Opuscar specialized kinetic action descriptions
    is_impact = "IMPACT" in resolved_h_family.upper()
    is_constraint = "CONSTRAINT" in resolved_h_family.upper()
    if is_impact:
        mech_action = f"Tactile {tool_prop} stamp slams in 0.09s drop from 2.6x to 1x onto {hero_obj} with damped micro-bounce and soft ink squelch, leaving permanent pitted impression"
    elif is_constraint:
        mech_action = f"Tactile {tool_prop} rides along dimension line with arrowhead taps and mechanical counter ticks locking coordinates across {hero_obj}"
    else:
        mech_action = f"Tactile {tool_prop} {evidence.tactile_action_verb} {hero_obj}, causing {evidence.physical_reaction}"

    second_by_second_action_breakdown = [
        {
            "time_window": f"0.0s - {t_entry_end:.1f}s",
            "active_object_id": f"o{idx+1}_1",
            "action_type": "slide_in",
            "mechanical_action": f"{hero_obj} snappy cubic-bezier(.7, 0, .2, 1) ease-in with mechanical back-overshoot and settle within 0.2s-0.3s",
            "spatial_coordinate": "X:30%, Y:45%"
        },
        {
            "time_window": f"{t_entry_end:.1f}s - {t_hold_start:.1f}s",
            "active_object_id": f"o{idx+1}_2",
            "action_type": str(getattr(evidence.dominant_family, 'value', evidence.dominant_family)).lower(),
            "mechanical_action": mech_action,
            "spatial_coordinate": "X:35%, Y:60%"
        },
        {
            "time_window": f"{t_hold_start:.1f}s - {dur:.1f}s",
            "active_object_id": "ALL_OBJECTS",
            "action_type": "living_poster_hold",
            "mechanical_action": "All objects freeze rigidly into spatial anchor, dual-rate motion (24/30fps camera with 12fps paper shadow breathing on twos)",
            "spatial_coordinate": "LOCKED_SPATIAL_ANCHOR"
        }
    ]

    actions = [
        {
            "subject": f"o{idx+1}_1",
            "verb": "slides_in",
            "target": "center_stage",
            "motion": "smooth_slide_left_to_right",
            "intensity": "low",
            "role": "primary"
        },
        {
            "subject": f"o{idx+1}_2",
            "verb": evidence.tactile_action_verb.split()[0] if evidence.tactile_action_verb else "interacts",
            "target": f"o{idx+1}_1",
            "motion": "tactile_interaction",
            "intensity": "medium",
            "role": "secondary"
        }
    ]

    # 3. Kinematic Motion Track
    motion_track = {
        "entry_action": f"0.0-{t_entry_end:.1f}s: Tactile entry of {hero_obj} sliding into center stage with soft paper drop shadow.",
        "assembly_step": f"{t_entry_end:.1f}-{t_hold_start:.1f}s: {tool_prop} interacts with document; leaving {evidence.tactile_residue}.",
        "spatial_anchor": "Center-left quadrant of canvas, permanently locked as anchor for subsequent scene.",
        "camera_rule": camera_directive
    }

    # 4. Graphic Typography
    resolved_tag = headline.split("//")[-1].strip() if "//" in headline else (getattr(scene, "headline", "") or f"EXHIBIT {idx+1:02d}")
    graphic_typo = {
        "headline": headline,
        "english_tag": resolved_tag,
        "color_bar": color,
        "position": "Top-left quadrant, occupying 25% negative space"
    }

    headline_typography = {
        "text": headline,
        "color_accent": color,
        "reserved_negative_space": "Top 30% empty flat block"
    }

    # 5. Visual Continuity Link
    continuity_link = (
        f"Object o{idx+1}_1 remains locked on the newsprint desk; "
        f"Scene {idx+2 if idx+1 < total_scenes else 'Outro'} physically builds upon this exact foundation."
    )

    audio_foley_cues = [
        {"at_second": 0.8, "sfx_name": "paper_slide_fast"},
        {"at_second": min(2.0, max(0.9, t_hold_start - 0.2)), "sfx_name": evidence.sound_foley}
    ]

    # 5.5 Clean Background Description
    from app.services.template_registry import get_template_registry
    _reg = get_template_registry()
    _canonical_bgs = _reg.get_canonical_backgrounds()
    _bg_choice = _canonical_bgs[idx % len(_canonical_bgs)] if _canonical_bgs else "cool backlit light table on aged archival cream newsprint"
    clean_bg_prompt = re.sub(r'#[0-9a-fA-F]{3,8}\b', '', f"Background: {_bg_choice}.").strip()
    clean_bg_prompt = re.sub(r'\s{2,}', ' ', clean_bg_prompt)

    # 6. Canonical CL3 2-Block Image Prompt (config/prompts/cl3_vox_engine/image_prompts_system.md)
    try:
        from app.services.kinetic_sub_director import build_cl3_paper_diorama_image_prompt
        image_prompt = build_cl3_paper_diorama_image_prompt(
            sentence_text,
            market=market_str,
            scene_id=getattr(scene, "scene_id", f"SCENE_{idx+1:02d}"),
            hero_object_override=hero_obj,
            interacting_tool_override=tool_prop,
        )
    except Exception as _img_err:
        if market_str in ("VN", "VI", "VIETNAM"):
            non_en_neg = ", no English text, no English words, no English labels, no floating English typography"
        elif market_str not in ("EN", "US", "GB"):
            non_en_neg = ", no English text, no Latin letters, no English words, no English labels, no floating English typography, no Western alphabet"
        else:
            non_en_neg = ""
        image_prompt = (
            f"Authentic Vox CL3 visual system editorial documentary frame in paper-cut collage style. "
            f"[Layer 1: Deep 3D paper diorama on aged archival cream newsprint and kraft cardstock with subtle print halftone grid] -> "
            f"[Layer 2: bold flat geometric color block in {color}] -> "
            f"[Layer 3: pure clean archival diorama negative space on aged archival cream newsprint, strictly zero floating typography, zero letters, zero text labels. "
            f"The target document surface is dense with pre-printed forensic evidence, micro-tabular audit ledger rows, and a deeply pressed circular carved relief seal matrix with authentic wet vermilion ink bleed and textured carved relief matrix grooves, never a blank dotted circle outline] -> "
            f"[Layer 4: high-contrast 60lpi halftone black-and-white photographic cutout with crisp 2-4px white deckle edge and offset crimson red or mustard gold drop shadow: {hero_obj}. "
            f"Interacting elements: {tool_prop}] -> "
            f"[Layer 5: vintage print ink texture, natural paper grain, subtle fold creases, authentic newspaper print misregistration, turned-wood vermilion seal stamps, vintage brass calipers, taut red evidence yarn]. "
            f"Strictly locked color palette: Hot Red, Crimson, Vox Yellow, Mustard Gold, Ink Black on Archival Cream and Tan Kraft. "
            f"Clear object-assembly composition, strong editorial hierarchy, tactile paper craft. "
            f"Negative prompt: no photorealism, no real photography, no stainless steel forensic tables, no blue latex gloves, no police evidence tags, "
            f"no clutter, no unnecessary objects, no glossy 3D rendering, no oversaturated rainbow colors, no text, no letters, no words, no headlines, no typography, no English labels{non_en_neg}, maintain clean premium VOX editorial collage."
        )
        image_prompt = re.sub(r'#[0-9a-fA-F]{3,8}\b', '', image_prompt)
        image_prompt = re.sub(r'\s{2,}', ' ', image_prompt).strip()

    # 7. Sub-Director Plan & Canonical CL3 4-Block Video Prompts (Rule 140 & video_prompts_system.md)
    try:
        from app.services.kinetic_sub_director import (
            build_cl3_paper_diorama_prompt,
            generate_scene_sub_director_plan,
        )
        from core.market_resolver import resolve_canonical_market
        resolved_market = resolve_canonical_market(market_raw=market or getattr(scene, "market", None))
        sub_plan = generate_scene_sub_director_plan(
            scene_id=getattr(scene, "scene_id", f"SCENE_{idx+1:02d}"),
            sentence=getattr(scene, "narration_text", "") or getattr(scene, "sentence", "") or headline,
            hero_cutout_object=hero_obj,
            interacting_objects=getattr(scene, "interacting_objects", None),
            duration_sec=dur,
            market=resolved_market,
            whisper_words=getattr(scene, "whisper_words", None),
            bounding_box=getattr(scene, "bounding_box", None) or getattr(scene, "focal_region", None),
            object_roles=getattr(scene, "object_roles", None),
            camera_directive=camera_directive,
            action_type=getattr(scene, "action_type", None) or (scene.get("action_type") if isinstance(scene, dict) else None) or resolved_h_family,
            action_verb=getattr(scene, "action_verb", None) or (scene.get("action_verb") if isinstance(scene, dict) else None),
            interacting_tool=tool_prop,
            physical_reaction=getattr(scene, "physical_reaction", None) or (scene.get("physical_reaction") if isinstance(scene, dict) else None),
            tactile_residue=getattr(scene, "tactile_residue", None) or (scene.get("tactile_residue") if isinstance(scene, dict) else None),
        )
        i2v_google_flow = build_cl3_paper_diorama_prompt(
            sub_plan,
            market=resolved_market,
            style_mode="deep_diorama",
            camera_directive=camera_directive
        )
        i2v_omni = i2v_google_flow
    except Exception as _k_err:
        logger.warning(f"[build_vox_scene_prompts] Kinetic sub-director fallback notice: {_k_err}")
        sub_plan = {}
        i2v_omni = (
            f"[STYLE BLOCK]: Deep 3D paper diorama on archival cream newsprint, tan kraft, and cool backlit light table with subtle erased dry-erase residue smudges. "
            f"Halftone B&W 60lpi cutouts with rough keylines and offset ink shadows in crimson red. "
            f"Ben-Day halftone density fields, pitted rubber stamps, and giant stat numbers with miniature paper index tags.\n"
            f"[CAMERA & ENVIRONMENT]: {camera_directive} on Aged Cream Paper desk with smooth 24/30fps motion. Settle on the {hero_obj}.\n"
            f"[ACTION PHASE]: Snappy cubic-bezier(.7, 0, .2, 1) ease-in with mechanical back-overshoot and settle in 0.2s-0.3s. In 0.3s (9 frames at 30fps), the {tool_prop} {evidence.tactile_action_verb} {hero_obj}.\n"
            f"[PHYSICAL REACTION & RESIDUE]: {evidence.physical_reaction.capitalize()}, leaving {evidence.tactile_residue}.\n"
            f"[HOLD & LIVING MOMENTUM]: Hold duration conforms to readcheck formula max(1.8s, chars/4.5 + 1.5s, VO + 0.6s). Continuous tactile momentum with dual-rate motion: smooth camera, with independent 12fps paper grain/shadow breathing on twos, zero frozen frames.\n"
            f"[AUDIO]: Tactile paper pops, soft ink squelch stamps, ticks, and ducked silence before slams. No music, no voice-over.\n"
            f"[AVOID]: no photorealism, no stainless steel forensic tables, no blue latex gloves, no police evidence tags, no music, no voice-over."
        )
        i2v_omni = re.sub(r'#[0-9a-fA-F]{3,8}\b', '', i2v_omni).strip()
        i2v_omni = re.sub(r'\s{2,}', ' ', i2v_omni)
        i2v_google_flow = i2v_omni

    resolved_interacting = [o["label"] for o in sub_plan.get("object_roster", []) if o.get("role") != "primary_anchor"] if sub_plan else ["tactile investigation tool", "forensic verification prop"]

    decomposed_prompts = {
        "assembled_anchor_prompt": image_prompt,
        "hero_cutout_prompt": (
            f"Authentic Vox tactile paper cutout: {hero_obj}. "
            f"Halftone B&W 60lpi photographic cutout with crisp 2-4px white deckle border and offset crimson red ink accent line. "
            f"Isolated cleanly on pure solid white background (#FFFFFF) with zero edge clipping and zero shadow bleed. Authentic archival papercraft."
        ),
        "interacting_tool_prompt": (
            f"Authentic Vox tactile mechanical tool: {tool_prop}. "
            f"Tactile physical investigation instrument with aged metal patina and deckle paper index tags. "
            f"Isolated cleanly on pure solid white background (#FFFFFF). Zero background clutter."
        ),
        "stage_backdrop_prompt": (
            f"Authentic Vox tactile diorama stage backdrop: {clean_bg_prompt} on aged archival cream newsprint (#F4F1EA) "
            f"and tan kraft cardstock (#C9BB9C) with subtle micro-tabular grid and fine paper grain. Flat top-down desk view."
        ),
        "relational_motion_mechanism": (
            f"Unidirectional high-speed ingress on X-axis (<=0.4s, cubic-bezier): {hero_obj} locks at center stage, "
            f"then {tool_prop} slides in from screen-right and interacts ({evidence.tactile_action_verb}), "
            f"leaving {evidence.tactile_residue} with continuous 12fps paper vibration."
        ),
    }

    return {
        "canvas_workspace": "Aged Cream Newsprint Desk with subtle print halftone grid",
        "hero_cutout_object": hero_obj,
        "interacting_tool": tool_prop,
        "interacting_objects": resolved_interacting,
        "motion_track_and_assembly": motion_track,
        "graphic_typography": graphic_typo,
        "visual_continuity_link_to_next": continuity_link,
        "objects": objects,
        "actions": actions,
        "camera_move": camera_move,
        "camera_directive": camera_directive,
        "objects_roster": objects_roster,
        "second_by_second_action_breakdown": second_by_second_action_breakdown,
        "headline_typography": headline_typography,
        "audio_foley_cues": audio_foley_cues,
        "image_prompt": image_prompt,
        "bg_prompt": clean_bg_prompt,
        "i2v_prompt_omni": i2v_omni,
        "i2v_prompt_google_flow": i2v_google_flow,
        "scene_sub_director_plan": sub_plan,
        "decomposed_prompts": decomposed_prompts,
    }


def build_universal_video_prompt(scene: Scene) -> str:
    """Encodes Natural Kinetic Video Prompt (Rule 140 v3 / Made by AI Playbook)."""
    if scene.i2v_prompt_google_flow:
        return scene.i2v_prompt_google_flow
    try:
        from app.services.kinetic_sub_director import build_cl3_paper_diorama_prompt, generate_scene_sub_director_plan
        from core.market_resolver import resolve_canonical_market
        sentence_str = getattr(scene, "narration_text", "") or getattr(scene, "sentence", "") or getattr(scene, "narration", "") or getattr(scene, "headline", "")
        raw_dur = getattr(scene, "duration_est_sec", None)
        res_market = resolve_canonical_market(market_raw=getattr(scene, "market", None))
        sub_plan = generate_scene_sub_director_plan(
            scene_id=getattr(scene, "scene_id", "SCENE_01"),
            sentence=sentence_str,
            hero_cutout_object=getattr(scene, "visual_metaphor", "") or getattr(scene, "hero_cutout_object", ""),
            interacting_objects=getattr(scene, "interacting_objects", None),
            duration_sec=float(raw_dur) if raw_dur else None,
            market=res_market,
            whisper_words=getattr(scene, "whisper_words", None),
            bounding_box=getattr(scene, "bounding_box", None) or getattr(scene, "focal_region", None),
            object_roles=getattr(scene, "object_roles", None)
        )
        return build_cl3_paper_diorama_prompt(sub_plan, market=res_market, style_mode="deep_diorama")
    except Exception as _ex:
        logger.warning(f"[build_universal_video_prompt] Fallback notice: {_ex}")
    from app.services.semantic_evidence_extractor import extract_evidence_for_sentence
    sentence_val = (
        getattr(scene, "narration", "")
        or getattr(scene, "narration_text", "")
        or getattr(scene, "headline", "")
        or "investigation"
    )
    market_val = getattr(scene, "market", None) or "EN"
    ev = extract_evidence_for_sentence(sentence_val, market=market_val)
    return (
        f"[CAMERA & ENVIRONMENT]: Static top-down desk view on Aged Cream Paper.\n"
        f"[ACTION PHASE (0.2s - 0.4s)]: The {ev.interacting_tool_prop} {ev.tactile_action_verb} {ev.hero_anchor_prop}.\n"
        f"[PHYSICAL REACTION & RESIDUE]: {ev.physical_reaction.capitalize()}, leaving {ev.tactile_residue}.\n"
        f"[HOLD & LIVING TEXTURE]: All objects hold firmly in place with subtle living paper grain flutter and micro shadow breathing at 12fps (on twos). Zero 3D camera drift, zero static freeze."
    )


def partition_timeline_into_chunks(
    scenes: List[Scene],
    target_chunk_duration: float = 36.0,
    min_chunk_duration: float = 24.0,
    max_chunk_duration: float = 48.0
) -> List[Chunk]:
    """Partitions documentary timeline into coherent 24-48s Sequence Block chunks.

    Invariants:
    - No gaps, no overlaps. 100% timeline coverage.
    - Shots and scenes fall on strict scene boundaries.
    - Every multi-scene chunk satisfies 24-48 second bounds:
      * Hard Upper Bound: duration_s <= 48.0s strictly enforced (unless an individual single scene > 48.0s).
      * Lower Bound: duration_s >= 24.0s strictly enforced for multi-chunk timelines.
    - Tail Rebalancing: Trailing scenes (< 24s) are merged into the preceding chunk IF and ONLY IF
      combined duration <= 48.0s. If merging would exceed 48.0s, boundary rebalancing shifts preceding
      scenes to ensure neither chunk exceeds 48.0s.
    - Approved Documented Exceptions:
      * 'complete_timeline': Total duration <= 24.0s (single chunk).
      * 'oversized_single_scene_exception': An individual scene duration > 48.0s.
      * 'discrete_scene_bound_exception': Irreducible discrete scene boundary where splitting would violate scene integrity.
    """
    if not scenes:
        return []

    total_duration = sum(float(s.duration_est_sec or 5.0) for s in scenes)
    if total_duration <= min_chunk_duration:
        shot_ids = [shot.shot_id for s in scenes for shot in s.shots]
        scene_ids = [s.scene_id for s in scenes]
        return [
            Chunk(
                chunk_id="chunk_001",
                start_s=0.0,
                end_s=round(total_duration, 2),
                duration_s=round(total_duration, 2),
                shot_ids=shot_ids,
                scene_ids=scene_ids,
                boundary_reason="complete_timeline"
            )
        ]

    def _make_chunk(cid: str, c_scenes: List[Scene], start_s: float, reason: str = "scene_boundary") -> Chunk:
        dur = sum(float(s.duration_est_sec or 5.0) for s in c_scenes)
        c_shots = [shot.shot_id for s in c_scenes for shot in s.shots]
        c_ids = [s.scene_id for s in c_scenes]
        return Chunk(
            chunk_id=cid,
            start_s=round(start_s, 2),
            end_s=round(start_s + dur, 2),
            duration_s=round(dur, 2),
            shot_ids=c_shots,
            scene_ids=c_ids,
            boundary_reason=reason
        )

    chunk_groups: List[List[Scene]] = []
    curr_group: List[Scene] = []
    curr_dur = 0.0

    for i, sc in enumerate(scenes):
        dur = float(sc.duration_est_sec or 5.0)
        remaining_scenes = scenes[i + 1:]
        remaining_dur = sum(float(s.duration_est_sec or 5.0) for s in remaining_scenes)

        should_split = False
        if curr_group:
            if curr_dur + dur > max_chunk_duration:
                should_split = True
            elif curr_dur >= target_chunk_duration and remaining_dur >= min_chunk_duration:
                should_split = True

        if should_split:
            chunk_groups.append(curr_group)
            curr_group = [sc]
            curr_dur = dur
        else:
            curr_group.append(sc)
            curr_dur += dur

    if curr_group:
        chunk_groups.append(curr_group)

    if len(chunk_groups) >= 2:
        last_group = chunk_groups[-1]
        prev_group = chunk_groups[-2]
        last_dur = sum(float(s.duration_est_sec or 5.0) for s in last_group)
        prev_dur = sum(float(s.duration_est_sec or 5.0) for s in prev_group)

        if last_dur < min_chunk_duration:
            if prev_dur + last_dur <= max_chunk_duration:
                prev_group.extend(last_group)
                chunk_groups.pop()
            elif len(prev_group) > 1:
                while len(prev_group) > 1 and last_dur < min_chunk_duration:
                    shifted = prev_group.pop()
                    shifted_dur = float(shifted.duration_est_sec or 5.0)
                    if last_dur + shifted_dur > max_chunk_duration:
                        prev_group.append(shifted)
                        break
                    last_group.insert(0, shifted)
                    last_dur += shifted_dur
                    prev_dur -= shifted_dur

    chunks: List[Chunk] = []
    running_s = 0.0
    for idx, grp in enumerate(chunk_groups):
        dur = sum(float(s.duration_est_sec or 5.0) for s in grp)
        reason = "scene_boundary"
        if len(grp) == 1 and dur > max_chunk_duration:
            reason = "oversized_single_scene_exception"
        elif dur < min_chunk_duration and len(chunk_groups) > 1:
            reason = "discrete_scene_bound_exception"
        elif idx == len(chunk_groups) - 1 and len(chunk_groups) > 1:
            reason = "rebalanced_final_chunk"

        c = _make_chunk(f"chunk_{idx+1:03d}", grp, running_s, reason=reason)
        chunks.append(c)
        running_s = c.end_s

    return chunks


# Canonical Forensic Documentary Materials Library (Vox Studio Touch 5)
CANONICAL_DOCUMENTARY_PROPS: List[Dict[str, Any]] = [
    {
        "id": "asset_seal_stamp",
        "type": "tactile_prop",
        "name": "Turned-Wood Vermilion Docket Seal Stamp",
        "desc": "Heavy turned-wood handle seal stamp with vermilion indelible ink on paper",
        "texture": "Turned-wood vermilion seal stamp with deep crimson #D62E1F ink imprint and paper dent"
    },
    {
        "id": "asset_brass_pin",
        "type": "tactile_prop",
        "name": "Brass Archival Evidence Pin",
        "desc": "Patina brass anchor pushpin for securing documents to evidence board",
        "texture": "Matte brass metal with slight corrosion patina and sharp anchor point"
    },
    {
        "id": "asset_manila_docket",
        "type": "paper_cutout",
        "name": "Manila Archival Docket Cardstock",
        "desc": "Fibrous manila cardstock folder with tabbed index corners and coffee ring aging",
        "texture": "Heavy fibrous #DFD2B5 cardstock with 3px deckle edge and soft drop shadow"
    },
    {
        "id": "asset_magnifier_loupe",
        "type": "tactile_prop",
        "name": "Vintage Brass Inspection Magnifier Loupe",
        "desc": "Solid brass rim inspection glass with convex lens caustic reflection",
        "texture": "Polished brass bezel with optical glass reflection highlighting paper fibers"
    },
    {
        "id": "asset_redacted_tape",
        "type": "graphic_element",
        "name": "Matte Black Redaction Censor Tape",
        "desc": "Matte black vinyl tape strip covering sensitive financial records",
        "texture": "Dense pitch black matte strip with jagged scissor-cut ends and subtle paper lift"
    },
    {
        "id": "asset_newsprint_desk",
        "type": "backdrop",
        "name": "Aged Archival Cream Newsprint Desk Surface",
        "desc": "Wood-pulp unbleached newsprint desk #F4F1EA with subtle halftone printing grid",
        "texture": "Unbleached aged cream paper fiber with 60lpi halftone grid lines"
    },
    {
        "id": "asset_evidence_envelope",
        "type": "paper_cutout",
        "name": "Heavy Tan Kraft Envelope #C9BB9C",
        "desc": "Brown kraft postal document pouch with red string tie closure",
        "texture": "#C9BB9C rough kraft paper with visible wood speckles and tie grommet"
    },
    {
        "id": "asset_financial_ledger",
        "type": "paper_cutout",
        "name": "Forensic Accounting Ledger Spread",
        "desc": "Double-entry column ledger with printed cyan guideline grids and audit stamps",
        "texture": "Aged accounting ledger paper with crisp deckle edge and ink numeral columns"
    },
    {
        "id": "asset_paper_shears",
        "type": "tactile_prop",
        "name": "Vintage Paper Cutting Shears",
        "desc": "Heavy office cutting shears with black enameled finger loops",
        "texture": "Beveled steel blades with black cast handles resting on paper surface"
    },
    {
        "id": "asset_stat_number",
        "type": "paper_cutout",
        "name": "Giant Bold Stat Number Cutout",
        "desc": "Giant stat numeral cut from heavy crimson red #D62E1F cardstock treated as hero exhibit",
        "texture": "Heavy #D62E1F cardstock die-cut with crisp 3px white deckle edge and flat drop-shadow"
    },
    {
        "id": "asset_flow_arrow",
        "type": "graphic_element",
        "name": "Die-Cut Vector Flow Indicator",
        "desc": "Bold geometric directional chevron cut from mustard gold #D9A441 cardstock",
        "texture": "Solid #D9A441 cardstock cutout with 2px white keyline and soft shadow"
    },
    {
        "id": "asset_cadastral_map",
        "type": "paper_cutout",
        "name": "Folded Topographic Cadastral Chart",
        "desc": "Architectural grid overlay showing offshore jurisdictions and maritime routes",
        "texture": "Semi-translucent vellum sheet with blue drafting lines and crease fold marks"
    },
    {
        "id": "asset_microfilm_strip",
        "type": "tactile_prop",
        "name": "Archival 35mm Microfilm Negative",
        "desc": "Translucent silver halide film strip with sprocket perforations",
        "texture": "Glossy acetate negative strip with dark monochrome documentary frames"
    },
    {
        "id": "asset_typewriter_memo",
        "type": "paper_cutout",
        "name": "Typewritten Whistleblower Memorandum",
        "desc": "Courier font carbon copy dispatch memo on onion-skin tissue paper",
        "texture": "Translucent lightweight onion-skin paper with authentic ribbon ink bleed"
    },
    {
        "id": "asset_notarial_stamp",
        "type": "tactile_prop",
        "name": "Embossed Official Notarial Seal",
        "desc": "Circular saw-tooth metallic gold wafer with embossed institutional crest",
        "texture": "Mustard gold foil #D9A441 wafer with 3D raised relief serrated edges"
    },
    {
        "id": "asset_red_yarn",
        "type": "tactile_prop",
        "name": "Taut Red Evidence Yarn Strand",
        "desc": "Taut red fibrous yarn stretched between copper pins on aged archival board",
        "texture": "Vibrant crimson #D62E1F yarn under mechanical tension with micro vibration"
    },
    {
        "id": "asset_brass_caliper",
        "type": "tactile_prop",
        "name": "Vintage Brass Vernier Caliper",
        "desc": "Vintage brass vernier caliper measuring document margin and locking measurement",
        "texture": "Aged brass vernier caliper with engraved scale marks and vernier lock"
    },
    {
        "id": "asset_dossier_folder",
        "type": "paper_cutout",
        "name": "Classified Investigation Dossier Folder",
        "desc": "Heavy pressboard classification folder with twin metal prong fasteners",
        "texture": "Charcoal pressboard folder with red confidential diagonal banner"
    }
]


def build_master_asset_registry(project_id: str, scenes: List[Scene]) -> AssetRegistry:
    """Builds a bounded Master Asset Registry of 18-24 items for 8-10 min documentary.

    Guarantees:
    - 18 <= len(items) <= 24
    - Stable immutable asset IDs
    - Real visual attributes and source URIs
    - Complete tracking of used_by_shot_ids and used_by_scene_ids
    """
    items_map: Dict[str, AssetRegistryItem] = {}

    # 1. Harvest objects from scenes
    for sc in scenes:
        sc_id = sc.scene_id
        shot_ids = [shot.shot_id for shot in sc.shots]

        if sc.hero_cutout_object:
            slug = re.sub(r"[^a-z0-9]+", "_", sc.hero_cutout_object.lower()).strip("_")[:24]
            a_id = f"asset_{slug}" if slug else f"asset_hero_{sc_id.lower()}"
            if a_id not in items_map:
                items_map[a_id] = AssetRegistryItem(
                    asset_id=a_id,
                    asset_type="paper_cutout",
                    name=sc.hero_cutout_object[:40],
                    description=f"Tactile paper cutout of {sc.hero_cutout_object}",
                    visual_attributes={
                        "deckle_edge": "2-4px crisp white",
                        "drop_shadow": "soft flat 2mm #00000033",
                        "texture": "Halftone 60lpi print"
                    },
                    texture_spec="Halftone B&W 60lpi print with crisp 3px white deckle edge",
                    source_uri=f"assets/cutouts/{a_id}.png",
                    used_by_shot_ids=list(shot_ids),
                    used_by_scene_ids=[sc_id],
                    status="ready"
                )
            else:
                for sh in shot_ids:
                    if sh not in items_map[a_id].used_by_shot_ids:
                        items_map[a_id].used_by_shot_ids.append(sh)
                if sc_id not in items_map[a_id].used_by_scene_ids:
                    items_map[a_id].used_by_scene_ids.append(sc_id)

    # 2. Harvest objects_roster items
    for sc in scenes:
        sc_id = sc.scene_id
        shot_ids = [shot.shot_id for shot in sc.shots]
        for obj in (sc.objects_roster or []):
            o_name = obj.get("name", "")
            o_id = obj.get("object_id") or obj.get("id") or o_name
            slug = re.sub(r"[^a-z0-9]+", "_", o_id.lower()).strip("_")[:24]
            a_id = f"asset_{slug}" if not slug.startswith("asset_") else slug
            if a_id not in items_map:
                items_map[a_id] = AssetRegistryItem(
                    asset_id=a_id,
                    asset_type=obj.get("type", "tactile_prop"),
                    name=o_name or a_id,
                    description=obj.get("texture_spec", f"Tactile prop {o_name}"),
                    visual_attributes={"style": "Vox editorial tactile"},
                    texture_spec=obj.get("texture_spec"),
                    source_uri=f"assets/props/{a_id}.png",
                    used_by_shot_ids=list(shot_ids),
                    used_by_scene_ids=[sc_id],
                    status="ready"
                )
            else:
                for sh in shot_ids:
                    if sh not in items_map[a_id].used_by_shot_ids:
                        items_map[a_id].used_by_shot_ids.append(sh)
                if sc_id not in items_map[a_id].used_by_scene_ids:
                    items_map[a_id].used_by_scene_ids.append(sc_id)

    # 3. Ensure bounded set between 18 and 24 items using canonical documentary props
    prop_idx = 0
    while len(items_map) < 18 and prop_idx < len(CANONICAL_DOCUMENTARY_PROPS):
        prop = CANONICAL_DOCUMENTARY_PROPS[prop_idx]
        prop_idx += 1
        p_id = prop["id"]
        if p_id not in items_map:
            assoc_scene = scenes[len(items_map) % len(scenes)] if scenes else None
            assoc_sc_id = assoc_scene.scene_id if assoc_scene else "SCENE_01"
            assoc_shots = [s.shot_id for s in assoc_scene.shots] if assoc_scene else []
            items_map[p_id] = AssetRegistryItem(
                asset_id=p_id,
                asset_type=prop["type"],
                name=prop["name"],
                description=prop["desc"],
                visual_attributes={"texture": prop["texture"]},
                texture_spec=prop["texture"],
                source_uri=f"assets/props/{p_id}.png",
                used_by_shot_ids=assoc_shots,
                used_by_scene_ids=[assoc_sc_id],
                status="ready"
            )

    sorted_items = sorted(items_map.values(), key=lambda it: len(it.used_by_shot_ids), reverse=True)
    final_items = sorted_items[:24]

    return AssetRegistry(
        schema_version="asset_registry.v2",
        project_id=project_id,
        items=final_items
    )


BANNED_EMOTIONAL_ADJECTIVES = [
    r"\bdramatic\b", r"\bepic\b", r"\bscary\b", r"\bbreathtaking\b",
    r"\binsane\b", r"\bshocking\b", r"\bawesome\b", r"\bhorrific\b",
    r"\bheartbreaking\b", r"\btragic\b", r"\bunbelievable\b", r"\bmindblowing\b", r"\bstunning\b"
]


def validate_and_sanitize_director_plan(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Semantic linter enforcing Studio Touch principles on the director plan."""
    violations: List[str] = []
    scenes = payload.get("scenes", [])

    for idx, sc in enumerate(scenes):
        sc_id = sc.get("scene_id", f"scene_{idx+1}")
        prompt_texts = [
            sc.get("visual_prompt", ""),
            sc.get("image_prompt", ""),
            sc.get("i2v_prompt_google_flow", "")
        ]
        for sh in sc.get("shots", []):
            if isinstance(sh, dict):
                prompt_texts.extend([
                    sh.get("visual_prompt", ""),
                    sh.get("i2v_prompt_google_flow", ""),
                    sh.get("camera_movement", "")
                ])
        combined = " ".join(prompt_texts).lower()
        for pat in BANNED_EMOTIONAL_ADJECTIVES:
            if re.search(pat, combined):
                violations.append(f"Scene {sc_id} contains banned emotional adjective matching '{pat}'")

        for boilerplate in [r"\bdrops and slams\b", r"\bdrops from above\b"]:
            if re.search(boilerplate, combined):
                violations.append(f"Scene {sc_id} contains banned kinetic boilerplate '{boilerplate}'")

    allowed_dirs = {
        "STATIC_OVERHEAD", "SLOW_PUSH_IN_0_1X", "SLOW_HORIZONTAL_PAN", "SUBTLE_TILT_DOWN",
        "ORBIT_QUARTER_TURN", "WHIP_LEFT_TO_RIGHT",
        "TOP_DOWN_TRACKING", "RAKE_30_RACK_FOCUS", "LATERAL_WHIP_PAN",
        "DUTCH_FORENSIC_SNAP", "ORBIT_ARC_15", "SURFACE_MACRO_GLIDE"
    }
    for idx, sc in enumerate(scenes):
        cd = sc.get("camera_directive")
        if cd and cd not in allowed_dirs:
            violations.append(f"Scene {sc.get('scene_id')} has non-canonical camera directive '{cd}'")
        if idx > 0 and len(scenes) > 2:
            prev_cd = scenes[idx - 1].get("camera_directive")
            if cd and prev_cd and cd == prev_cd:
                violations.append(f"Anti-repetition violation: Scene {sc.get('scene_id')} repeats camera directive '{cd}' from preceding scene")

    asset_reg = payload.get("asset_registry", {})
    items = asset_reg.get("items", [])
    if len(scenes) >= 10 and not (18 <= len(items) <= 24):
        violations.append(f"Asset registry must contain between 18 and 24 items, got {len(items)}")

    chunks = payload.get("chunks", [])
    if len(scenes) >= 10 and not chunks:
        violations.append("Director plan missing Sequence Block chunks for multi-scene production")

    return {
        "ok": len(violations) == 0,
        "violations": violations,
        "total_scenes": len(scenes),
        "total_chunks": len(chunks),
        "total_assets": len(items)
    }


def _run_papercut_stopmotion_director(
    ctx: RunContext,
    s3_artifact: StageArtifact,
    market: str,
    start_ts: float,
) -> StageArtifact:
    """Hh0zvOU1eeE 2.5D Layered Papercut Stop-Motion Director for --preset papercut_stopmotion."""
    from app.services.papercut_director import (
        direct_papercut_stopmotion_plan,
        write_papercut_outputs,
    )
    from core.market_resolver import resolve_canonical_market

    s9_path = ctx.paths.artifact_file(StageID.S9_VOICE_TTS.value)
    if not s9_path.exists():
        raise FileNotFoundError(
            f"[s05_director_plan] Papercut stop-motion mode requires S09 voice & ASR artifact at '{s9_path}'."
        )
    s9_payload = json.loads(s9_path.read_text(encoding="utf-8")).get("payload", {})
    audio_path = ctx.paths.resolve_audio_path(s9_payload.get("audio_file"))
    if not audio_path.exists():
        raise FileNotFoundError(f"[s05_director_plan] S09 audio file missing at '{audio_path}'")

    whisper_segs = s9_payload.get("segments") or []
    if not whisper_segs:
        seg_file = ctx.paths.audio_dir / "transcript_segments.json"
        if seg_file.exists():
            seg_doc = json.loads(seg_file.read_text(encoding="utf-8"))
            whisper_segs = seg_doc.get("segments") or []
    if not whisper_segs:
        raise ValueError("[s05_director_plan] S09 missing measured word segments for papercut directing.")

    grounding_claims: List[Dict[str, Any]] = []
    s2_path = ctx.paths.artifact_file(StageID.S2_RESEARCH.value)
    if s2_path.exists():
        try:
            s2_payload = json.loads(s2_path.read_text(encoding="utf-8")).get("payload", {})
            grounding_claims = list(s2_payload.get("claims") or s2_payload.get("grounding_claims") or [])
        except (OSError, json.JSONDecodeError) as s2_err:
            logger.warning(f"[s05_director_plan] Could not read S2 grounding claims: {s2_err}")

    s3_payload = s3_artifact.payload or {}
    ep_title = str(s3_payload.get("title") or ctx.topic or ctx.run_id).strip()
    try:
        market_code = resolve_canonical_market(ctx=ctx)
    except ValueError:
        market_code = market or "EN"

    max_dur = getattr(ctx, "max_duration_sec", None)
    llm_cfg = getattr(ctx.config, "llm", None) if ctx.config else None
    s5_model = str(getattr(llm_cfg, "s05_director_model", "claude-opus-5-5") or "claude-opus-5-5")
    s5_fallback = getattr(llm_cfg, "s05_director_fallback", "gpt-6.2-astra")
    s5_max_tokens = int(getattr(llm_cfg, "s05_max_tokens", 16000) or 16000)
    s5_timeout = float(getattr(llm_cfg, "s05_timeout_sec", 180.0) or 180.0)
    s5_reasoning_effort = getattr(llm_cfg, "s05_reasoning_effort", "low")

    preset_obj = getattr(ctx, "preset", None)
    p_min_beat = float(getattr(preset_obj, "beat_duration_min_s", 2.4) or 2.4) if preset_obj else 2.4
    p_max_beat = float(getattr(preset_obj, "beat_duration_max_s", 5.8) or 5.8) if preset_obj else 5.8
    p_burn_sub = getattr(preset_obj, "burn_subtitles", None) if preset_obj else None
    p_sm_fps = int(getattr(preset_obj, "stopmotion_fps", 8) or 8) if preset_obj else 8
    p_stamps = bool(getattr(preset_obj, "enable_stat_stamps", False)) if preset_obj else False
    p_vig = float(getattr(preset_obj, "vignette_strength", 0.58) or 0.58) if preset_obj else 0.58
    p_blink = int(getattr(preset_obj, "blink_transition_frames", 2) or 2) if preset_obj else 2
    p_bgm = float(getattr(preset_obj, "bgm_db", -22.0) if preset_obj and getattr(preset_obj, "bgm_db", None) is not None else -22.0)

    plan = direct_papercut_stopmotion_plan(
        run_id=ctx.run_id,
        transcript_segments=whisper_segs,
        audio_path=audio_path,
        grounding_claims=grounding_claims,
        market=market_code,
        title=ep_title,
        max_duration_sec=float(max_dur) if max_dur else None,
        dry_run=bool(ctx.dry_run),
        enable_stat_stamps=p_stamps,
        min_beat_s=p_min_beat,
        max_beat_s=p_max_beat,
        burn_subtitles=bool(p_burn_sub) if p_burn_sub is not None else None,
        stopmotion_fps=p_sm_fps,
        vignette_strength=p_vig,
        blink_transition_frames=p_blink,
        bgm_db=p_bgm,
        model=s5_model,
        fallback_model=s5_fallback,
        max_tokens=s5_max_tokens,
        timeout_sec=s5_timeout,
        reasoning_effort=s5_reasoning_effort,
    )
    exported = write_papercut_outputs(ctx.paths.root, plan)

    payload: Dict[str, Any] = {
        "schema_version": "director_plan.papercut.v1",
        "project_id": ctx.run_id,
        "episode_id": ctx.run_id,
        "task_id": ctx.run_id,
        "title": ep_title,
        "format": "PAPERTRAILS_PAPERCUT_STOPMOTION",
        "engine": "papercut_stopmotion",
        "runtime_seconds": plan["duration"],
        "total_scenes": plan["total_scenes"],
        "papercut_plan_file": str(exported["papercut_plan"]),
        "bulk_image_prompts_file": str(exported["bulk_image_prompts"]),
        "flow_video_manifest_file": str(exported["flow_video_manifest"]),
        "scenes": plan["scenes"],
        "audit": plan.get("audit"),
    }
    tel = plan.get("llm_telemetry") or {}
    prov = Provenance(
        generator="stages.s05_director_plan.papercut_stopmotion",
        model_name=tel.get("model_name") or (None if ctx.dry_run else s5_model),
        cost_usd=float(tel.get("cost_usd", 0.0) or 0.0),
        total_tokens=int(tel.get("total_tokens", 0) or 0),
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


def _run_papertrails_voice_first_director(
    ctx: RunContext,
    s3_artifact: StageArtifact,
    market: str,
    start_ts: float,
) -> StageArtifact:
    """Voice-First Papertrails LLM Semantic 3D Director path for live prod runs (FT-301)."""
    from app.services.papertrails_director import (
        audit_papertrails_timeline_antipatterns,
        direct_papertrails_timeline_with_llm,
    )

    s9_path = ctx.paths.artifact_file(StageID.S9_VOICE_TTS.value)
    if not s9_path.exists():
        raise FileNotFoundError(
            f"[s05_director_plan] Voice-First Papertrails mode requires S09 voice & ASR artifact at '{s9_path}'. "
            f"Execute Stage S09 before S05 (--only s09_voice_tts)."
        )
    s9_payload = json.loads(s9_path.read_text(encoding="utf-8")).get("payload", {})
    audio_path = ctx.paths.resolve_audio_path(s9_payload.get("audio_file"))
    if not audio_path.exists():
        raise FileNotFoundError(f"[s05_director_plan] S09 audio file missing at '{audio_path}'")

    audio_dur = float(s9_payload.get("measured_duration_s") or s9_payload.get("total_duration_sec") or 0.0)
    whisper_segs = s9_payload.get("segments") or []
    timing_source = str(s9_payload.get("timing_source") or "faster-whisper+edge-boundary")
    if not whisper_segs:
        seg_file = ctx.paths.audio_dir / "transcript_segments.json"
        if seg_file.exists():
            seg_doc = json.loads(seg_file.read_text(encoding="utf-8"))
            whisper_segs = seg_doc.get("segments") or []
            timing_source = str(seg_doc.get("timing_source") or timing_source)
            audio_dur = audio_dur or float(seg_doc.get("duration") or 0.0)
    if not whisper_segs or audio_dur <= 0:
        raise ValueError("[s05_director_plan] S09 missing measured word segments/duration for Voice-First directing.")

    grounding_claims: List[Dict[str, Any]] = []
    s2_path = ctx.paths.artifact_file(StageID.S2_RESEARCH.value)
    if s2_path.exists():
        try:
            s2_payload = json.loads(s2_path.read_text(encoding="utf-8")).get("payload", {})
            grounding_claims = list(s2_payload.get("claims") or s2_payload.get("grounding_claims") or [])
        except (OSError, json.JSONDecodeError) as s2_err:
            logger.warning(f"[s05_director_plan] Could not read S2 grounding claims: {s2_err}")

    s3_payload = s3_artifact.payload or {}
    s3_scenes = list(s3_payload.get("scenes") or [])
    ep_title = str(s3_payload.get("title") or ctx.topic or ctx.run_id).strip()
    fps = getattr(ctx.config.render, "fps", 30) if ctx.config else 30

    from core.market_resolver import resolve_canonical_market

    try:
        market_code = resolve_canonical_market(ctx=ctx)
    except ValueError:
        market_code = "EN"

    direction_md_path = ctx.paths.root / "DIRECTION.md"
    timeline_spec = direct_papertrails_timeline_with_llm(
        transcript_segments=whisper_segs,
        audio_path=audio_path,
        audio_duration=audio_dur,
        grounding_claims=grounding_claims,
        s3_scenes=s3_scenes,
        timing_source=timing_source,
        market=market_code,
        orientation="landscape",
        fps=fps,
        seed=42,
        direction_md_path=direction_md_path,
        composite_seeds_dir=ctx.paths.composite_seeds_dir,
        dry_run=ctx.dry_run,
    )

    anti_audit = audit_papertrails_timeline_antipatterns(timeline_spec)
    if not anti_audit["passed"]:
        raise RuntimeError(
            "Stage S05 failed closed at Animation Anti-Pattern Audit Gate: "
            + "; ".join(anti_audit["violations"])
        )

    timeline_path = ctx.paths.root / "timeline.json"
    timeline_path.write_text(json.dumps(timeline_spec, indent=2, ensure_ascii=False), encoding="utf-8")

    cam_pools = {
        "push": ("slow_push_in", "dolly_zoom"),
        "orbit": ("macro_orbit", "cinematic_pan"),
        "crane": ("slow_pull_out", "seamless_whip_pan"),
        "low": ("macro_tilt", "continuous_drift"),
    }
    all_moves = (
        "slow_push_in",
        "macro_orbit",
        "slow_pull_out",
        "macro_tilt",
        "dolly_zoom",
        "cinematic_pan",
        "seamless_whip_pan",
        "continuous_drift",
    )
    cam_counts: Dict[str, int] = {}
    prev_cam_move: Optional[str] = None
    plan_scenes: List[Dict[str, Any]] = []
    for idx, pt_sc in enumerate(timeline_spec.get("scenes") or []):
        st = float(pt_sc["start"])
        en = float(pt_sc["end"])
        pt_cam = pt_sc["camera"]
        pool = cam_pools.get(pt_cam, ("slow_push_in", "dolly_zoom"))
        c_idx = cam_counts.get(pt_cam, 0)
        cam_move = pool[c_idx % len(pool)]
        cam_counts[pt_cam] = c_idx + 1
        if cam_move == prev_cam_move:
            cam_move = next((m for m in all_moves if m != prev_cam_move), cam_move)
        prev_cam_move = cam_move
        sc_id = f"SC_{idx + 1:03d}"
        plan_scenes.append({
            "idx": idx,
            "scene_id": sc_id,
            "start": st,
            "end": en,
            "start_sec": st,
            "end_sec": en,
            "duration_est_sec": round(en - st, 3),
            "narration": pt_sc["narration"],
            "headline": pt_sc["title"],
            "market": market,
            "prop": pt_sc["prop"],
            "biome": pt_sc["biome"],
            "action": pt_sc["action"],
            "papertrails_camera": pt_cam,
            "camera_movement": cam_move,
            "bg_prompt": f"Papertrails 3D pop-up {pt_sc['biome']} diorama terrain stage [{sc_id}]",
            "hero_cutout_object": f"Papertrails 3D folded {pt_sc['prop']} model ({pt_sc['action']}) [{sc_id}]",
            "image_prompt": f"Papertrails 3D {pt_sc['prop']} in {pt_sc['biome']} [{sc_id}]",
            "production_route": "PAPERTRAILS_3D",
            "shots": [
                {
                    "shot_id": f"{sc_id}_SH_01",
                    "visual_prompt": pt_sc["visual"],
                    "camera_move": cam_move,
                    "duration_sec": round(en - st, 3),
                }
            ],
        })

    if len(plan_scenes) >= 6:
        from collections import Counter

        used_moves = {s["camera_movement"] for s in plan_scenes}
        if len(used_moves) < 6:
            move_counts = Counter(s["camera_movement"] for s in plan_scenes)
            unused = [m for m in all_moves if m not in used_moves]
            for k in range(len(plan_scenes) - 1, -1, -1):
                if len(used_moves) >= 6 or not unused:
                    break
                cur_m = plan_scenes[k]["camera_movement"]
                if move_counts[cur_m] <= 1:
                    continue
                prev_m = plan_scenes[k - 1]["camera_movement"] if k > 0 else None
                next_m = plan_scenes[k + 1]["camera_movement"] if k + 1 < len(plan_scenes) else None
                cand = next((m for m in unused if m != prev_m and m != next_m), None)
                if cand:
                    plan_scenes[k]["camera_movement"] = cand
                    plan_scenes[k]["shots"][0]["camera_move"] = cand
                    move_counts[cur_m] -= 1
                    move_counts[cand] += 1
                    used_moves.add(cand)
                    unused.remove(cand)

    payload: Dict[str, Any] = {
        "schema_version": "director_plan.papertrails.v1",
        "project_id": ctx.run_id,
        "episode_id": ctx.run_id,
        "task_id": ctx.run_id,
        "title": ep_title,
        "format": "PAPERTRAILS_3D_VOICE_FIRST",
        "runtime_seconds": round(audio_dur, 3),
        "total_scenes": len(plan_scenes),
        "timing_source": timing_source,
        "timeline_file": str(timeline_path),
        "direction_md_file": str(direction_md_path),
        "scenes": plan_scenes,
    }

    import hashlib
    prompt_spec = ctx.paths.repo_root / "config" / "prompts" / "papertrails_director.md"
    p_sha = hashlib.sha256(prompt_spec.read_bytes()).hexdigest() if prompt_spec.exists() else ""
    prov = Provenance(
        generator="stages.s05_director_plan.papertrails_voice_first",
        prompt_id=p_sha[:16] if p_sha else None,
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
    dp_path = ctx.paths.root / "director_plan.json"
    dp_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    logger.info(
        f"[s05_director_plan] Voice-First Papertrails directed {len(plan_scenes)} shots -> {timeline_path} & {direction_md_path}"
    )
    return artifact


@pipeline_stage(
    id="s05_director_plan",
    order=5,
    name="Dynamic Director Plan & Cutouts",
    input_model="StageArtifact",
    output_model="StageArtifact",
    triggers=["stage:s04_critic_script"],
    upstream=["s04_critic_script"],
    downstream=["s06_critic_visual"],
    artifacts=["runs/{run_id}/s05_director_plan/artifact.json"],
    verify_cmds=["python -m orchestrator.run_pipeline --only s05_director_plan --profile e2e_min"]
)
def run(ctx: RunContext) -> StageArtifact:
    """Executes Stage S5: Director Plan (Voice-First Papertrails 3D in live prod; hermetic fallback in e2e_min)."""
    start_ts = time.time()

    # Read and validate S3 script artifact schema (Rule 121, Rule 139)
    s3_artifact_path = ctx.paths.artifact_file(StageID.S3_SCRIPT.value)
    if not s3_artifact_path.exists():
        raise FileNotFoundError(f"Missing S3 artifact at: {s3_artifact_path}")

    try:
        with open(s3_artifact_path, "r", encoding="utf-8") as f:
            s3_raw = json.load(f)
    except Exception as parse_err:
        raise RuntimeError(f"Failed to parse S3 script artifact JSON at {s3_artifact_path}: {parse_err}") from parse_err

    s3_artifact = validate_artifact(StageID.S3_SCRIPT, s3_raw)

    # Voice-First isolation path (live prod runs branch between papercut_stopmotion and papertrails_3d)
    if ctx.config and ctx.config.name == "prod" and not ctx.dry_run:
        from core.market_resolver import resolve_canonical_market
        market = resolve_canonical_market(ctx=ctx)
        if ctx.preset and getattr(ctx.preset, "name", "") == "papercut_stopmotion":
            return _run_papercut_stopmotion_director(ctx, s3_artifact, market, start_ts)
        return _run_papertrails_voice_first_director(ctx, s3_artifact, market, start_ts)

    raw_scenes = s3_artifact.payload.get("scenes", [])
    b2_source_path = s3_artifact.payload.get("b2_source_path", "")
    b2_source_sha256 = s3_artifact.payload.get("b2_source_sha256", "")

    if not raw_scenes:
        logger.critical("[s05_director_plan] No scenes available in S3 artifact (fail-closed)")
        raise RuntimeError("Stage S05 failed closed: no scenes found in S3 artifact")

    from core.market_resolver import resolve_canonical_market
    market = resolve_canonical_market(ctx=ctx)

    # Load master prompt sha256 for cryptographic provenance
    master_prompt_path = ctx.paths.repo_root / "config" / "prompts" / "vox_b3_director_image_prompt.md"
    prompt_sha256 = ""
    if master_prompt_path.exists():
        import hashlib
        prompt_sha256 = hashlib.sha256(master_prompt_path.read_bytes()).hexdigest()

    acc_pool = ctx.config.video_generation.account_pool or list(CANONICAL_FLOW_ACCOUNTS)
    total_sc = len(raw_scenes)
    scenes: List[Scene] = []
    prev_scene: Optional[Scene] = None

    # Dynamic Master Prompt 2 Vox Storyboard via Claude Sonnet 5.5 / Fallback GPT-6.1-Sol
    sentences = [sc_dict.get("narration", "") for sc_dict in raw_scenes if isinstance(sc_dict, dict) and sc_dict.get("narration")]
    story_text = "\n".join(sentences)

    planned_storyboard = []
    director_status = "ok"
    if not ctx.dry_run:
        try:
            from app.services.claude_vox_director import ClaudeVoxDirector
            director = ClaudeVoxDirector()
            planned_storyboard = director.plan_storyboard(
                story_text=story_text,
                market=market,
                sentences_override=sentences
            )
        except Exception as dir_err:
            logger.warning(f"[s05_director_plan] ClaudeVoxDirector notice: {dir_err}")
            director_status = "degraded"

    kinematic_tracker = SceneKinematicHistory()

    for idx, sc_dict in enumerate(raw_scenes):
        scene = Scene.model_validate(sc_dict)
        scene.market = market
        slot = acc_pool[idx % len(acc_pool)]
        shot_id = f"sc_{idx+1:02d}_sh_01"
        prev_shot_id = f"sc_{idx:02d}_sh_01" if idx > 0 else None

        # Anti-Infinite-Zoom & Discrete Diorama Exhibit Mandate (Rule 140 & CL3 Vox Standard):
        # Every scene represents a discrete editorial diorama exhibit on the desk.
        # Inter-scene transitions MUST start from their own clean composite seed frame (uses_previous_end_frame=False)
        # to guarantee distinct exhibits, prevent compression degeneration, and eliminate infinite optical zoom stalls.
        uses_chain = False

        # Enrich with Claude Sonnet 5.5 planned exhibits if available
        if planned_storyboard and idx < len(planned_storyboard):
            item = planned_storyboard[idx]
            if item.get("editorial_title") and (not scene.headline or scene.headline.startswith("BEAT ")):
                scene.headline = item["editorial_title"]
            if item.get("visual_metaphor") and (not scene.visual_metaphor or "Tactile editorial evidence" in scene.visual_metaphor or "Tactile evidence" in scene.visual_metaphor or "evidence" in scene.visual_metaphor.lower()):
                scene.visual_metaphor = item["visual_metaphor"]
            if item.get("main_subject_cutout", {}).get("label"):
                scene.hero_cutout_object = item["main_subject_cutout"]["label"]
            if item.get("supporting_exhibits"):
                scene.interacting_objects = [ex.get("label") for ex in item["supporting_exhibits"] if ex.get("label")]

        # Populate BoundingBox from storyboard if available (Rule 118: zero mock data)
        if not scene.bounding_box:
            from core.contracts.stages import BoundingBox
            if planned_storyboard and idx < len(planned_storyboard) and planned_storyboard[idx].get("main_subject_cutout", {}).get("bounding_box"):
                bbox_raw = planned_storyboard[idx]["main_subject_cutout"]["bounding_box"]
                scene.bounding_box = BoundingBox.model_validate(bbox_raw)

        # Check if whisper alignment exists in audio_dir or root
        if not scene.whisper_words:
            from core.contracts.stages import WhisperWord
            whisper_path = ctx.paths.audio_dir / "whisper_segments.json"
            if not whisper_path.exists():
                whisper_path = ctx.paths.root / "whisper_segments.json"
            if whisper_path.exists():
                try:
                    with open(whisper_path, "r", encoding="utf-8") as wf:
                        w_data = json.load(wf)
                        for seg in (w_data if isinstance(w_data, list) else w_data.get("segments", [])):
                            if seg.get("scene_id") == scene.scene_id:
                                scene.whisper_words = [WhisperWord.model_validate(w) for w in seg.get("words", [])]
                                break
                except (OSError, json.JSONDecodeError, ValueError) as _w_err:
                    logger.warning(f"[s05] Failed loading whisper_segments from {whisper_path}: {_w_err}")

        # Populate Object Roles from storyboard if present (Rule 118: zero placeholder defaults)
        if not scene.object_roles:
            if planned_storyboard and idx < len(planned_storyboard) and planned_storyboard[idx].get("object_roles"):
                scene.object_roles = planned_storyboard[idx]["object_roles"]

        # Allocate dynamic H-family and documentary camera directive with anti-repetition (Rule 140)
        h_fam, cam_dir = kinematic_tracker.allocate_next(
            idx=idx,
            sentence=getattr(scene, "narration", "") or getattr(scene, "sentence", "") or "",
            existing_h=getattr(scene, "h_family", None)
        )
        scene.h_family = h_fam
        scene.camera_directive = cam_dir

        # Decompose into full Vox Object-Assembly Kinematics
        vox_meta = build_vox_scene_prompts(
            scene,
            idx=idx,
            total_scenes=total_sc,
            prev_scene=prev_scene,
            market=market,
            camera_directive=cam_dir,
            h_family=h_fam
        )
        scene.canvas_workspace = vox_meta["canvas_workspace"]
        scene.hero_cutout_object = vox_meta["hero_cutout_object"]
        scene.interacting_tool = vox_meta.get("interacting_tool")
        scene.interacting_objects = vox_meta["interacting_objects"]
        scene.decomposed_prompts = vox_meta.get("decomposed_prompts")
        scene.motion_track_and_assembly = vox_meta["motion_track_and_assembly"]
        scene.graphic_typography = vox_meta["graphic_typography"]
        scene.visual_continuity_link_to_next = vox_meta["visual_continuity_link_to_next"]
        scene.objects = vox_meta["objects"]
        scene.actions = vox_meta["actions"]
        scene.camera_move = vox_meta["camera_move"]
        scene.image_prompt = vox_meta["image_prompt"]
        scene.bg_prompt = vox_meta.get("bg_prompt")
        scene.i2v_prompt_omni = vox_meta["i2v_prompt_omni"]
        scene.i2v_prompt_google_flow = vox_meta["i2v_prompt_google_flow"]
        scene.second_by_second_action_breakdown = vox_meta["second_by_second_action_breakdown"]
        scene.camera_directive = vox_meta["camera_directive"]
        scene.objects_roster = vox_meta["objects_roster"]
        scene.headline_typography = vox_meta["headline_typography"]
        scene.audio_foley_cues = vox_meta["audio_foley_cues"]

        # Opus 5.5 Bespoke Art Director Manifest (FT-206) with Rich Macro Context
        try:
            from app.services.opus_art_director import generate_dynamic_art_manifest
            context_payload = {
                "episode_id": getattr(ctx, "run_id", "EPISODE"),
                "topic": getattr(ctx, "topic", "") or getattr(ctx, "run_id", ""),
                "market": market,
                "scene_index": idx + 1,
                "total_scenes": total_sc,
                "core_idea": getattr(scene, "core_idea", "") or "",
                "visual_metaphor": getattr(scene, "visual_metaphor", "") or "",
                "hero_cutout_object": getattr(scene, "hero_cutout_object", "") or vox_meta.get("hero_cutout_object", ""),
                "interacting_tool": getattr(scene, "interacting_tool", "") or vox_meta.get("interacting_tool", ""),
                "h_family": h_fam,
                "camera_directive": cam_dir,
                "previous_scene_headline": getattr(prev_scene, "headline", "") if prev_scene else "",
                "story_excerpt": story_text[:600] if story_text else "",
            }
            manifest = generate_dynamic_art_manifest(
                scene_id=scene.scene_id,
                narration=getattr(scene, "narration", "") or getattr(scene, "sentence", "") or "",
                headline=getattr(scene, "headline", "") or "",
                context=context_payload,
                preferred_model="claude-opus-5-5",
                fallback_model="gpt-6-astra",
            )
            manifest_data = manifest.model_dump() if hasattr(manifest, "model_dump") else manifest.dict()
            scene.dynamic_art_manifest = manifest_data
            if hasattr(scene, "production_route"):
                scene.production_route = manifest_data.get("production_route", "REMOTION_COLLAGE_MOTION")

            # Synchronize Opus 5.5 Bespoke Prompts into decomposed_prompts (FT-201 & FT-206 parity)
            if not scene.decomposed_prompts:
                scene.decomposed_prompts = {}
            scene.decomposed_prompts["assembled_anchor_prompt"] = manifest.assembled_keyframe_prompt or manifest_data.get("assembled_scene_prompt", "")
            scene.decomposed_prompts["hero_cutout_prompt"] = manifest.hero_cutout_prompt or manifest_data.get("hero_asset_prompt", "")
            scene.decomposed_prompts["interacting_tool_prompt"] = manifest.interacting_tool_prompt or manifest_data.get("tool_asset_prompt", "")
            scene.decomposed_prompts["contact_point"] = manifest_data.get("contact_point")
            scene.decomposed_prompts["macro_camera"] = manifest_data.get("macro_camera")
            scene.decomposed_prompts["production_route"] = manifest_data.get("production_route", "REMOTION_COLLAGE_MOTION")
            scene.decomposed_prompts["atmosphere"] = manifest_data.get("atmosphere")
            scene.decomposed_prompts["hero_artifact"] = manifest_data.get("hero_artifact")
            scene.decomposed_prompts["interaction"] = manifest_data.get("interaction")
            scene.decomposed_prompts["causal_link"] = manifest_data.get("causal_link")
            scene.image_prompt = manifest.assembled_keyframe_prompt or scene.image_prompt
        except Exception as _manifest_err:
            logger.warning(f"[s05_director_plan] Dynamic Art Director notice for {scene.scene_id}: {_manifest_err}")

        shot = Shot(
            shot_id=shot_id,
            scene_id=scene.scene_id,
            visual_prompt=vox_meta["i2v_prompt_google_flow"],
            negative_prompt="photorealistic, 3d render, glossy, blurry, chaotic motion, camera shake",
            seed_image=f"composite_{scene.scene_id.lower()}.png",
            duration_sec=ctx.config.video_generation.duration_per_clip_sec,
            aspect=ctx.config.video_generation.aspect,
            account_slot=slot,
            start_frame_id=f"frame_{shot_id}_start",
            end_frame_id=f"frame_{shot_id}_end",
            previous_shot_id=prev_shot_id,
            uses_previous_end_frame=uses_chain,
            camera_directive=vox_meta["camera_directive"],
            second_by_second_action_breakdown=vox_meta["second_by_second_action_breakdown"]
        )
        scene.shots = [shot]
        scenes.append(scene)
        prev_scene = scene

    from core.pacing_budgeter import calculate_wpm, calibrate_scene_durations_to_target

    target_run_s = 240.0
    if hasattr(ctx, "preset") and ctx.preset:
        dw = getattr(ctx.preset, "duration_window_s", None)
        if dw and hasattr(dw, "target"):
            target_run_s = float(getattr(dw, "target", 240.0) or 240.0)

    # Enforce exact docudrama pacing calibration if total duration drifts
    total_words = sum(len((getattr(s, "narration", "") or "").split()) for s in scenes)
    curr_dur = sum(float(s.duration_est_sec or 5.0) for s in scenes)
    current_wpm = calculate_wpm(total_words, curr_dur)
    if total_words > 0 and (current_wpm < 115.0 or current_wpm > 135.0 or abs(curr_dur - target_run_s) > 1.0):
        calibrate_scene_durations_to_target(scenes, target_total_duration_sec=target_run_s, market=market)
        for sc in scenes:
            if hasattr(sc, "shots") and sc.shots:
                sc.shots[0].duration_sec = float(sc.duration_est_sec or 5.0)

    total_runtime = sum(float(s.duration_est_sec or 5.0) for s in scenes)
    chunks = partition_timeline_into_chunks(scenes)
    asset_registry = build_master_asset_registry(ctx.run_id, scenes)

    is_story = bool(ctx.preset and getattr(ctx.preset, "name", "") in ("story_forensic", "vox_narrative")) or bool(s3_artifact.payload.get("beats"))
    story_shots = []
    if is_story:
        from app.schemas.story_contracts import StoryShotPlan
        h_cycle = ["H1_IMPACT", "H2_CONSTRAINT", "H7_DISPLACE", "H4_TETHER", "H5_OPTICAL", "H6_MARK", "H3_SEVER"]
        all_s3_lines = []
        for b in s3_artifact.payload.get("beats", []):
            for ln in b.get("lines", []):
                all_s3_lines.append(ln.get("line_id", ""))

        accum_start_s = 0.0
        for idx, sc in enumerate(scenes):
            shot_id = f"S{idx+1:03d}"
            # Opening hook is tactile stop-motion (vox_native); Veo distributed at ~25% share (<= 30% ceiling)
            r_mode = "veo" if (len(scenes) >= 4 and idx % 4 == 3) else "vox_native"
            h_fam = getattr(sc, "h_family", None) or h_cycle[idx % len(h_cycle)]
            setattr(sc, "h_family", h_fam)
            if hasattr(sc, "shots") and sc.shots:
                setattr(sc.shots[0], "h_family", h_fam)
            props = ["stamp", "newspaper_cutout"] if "IMPACT" in h_fam else (["compass", "ruler"] if "CONSTRAINT" in h_fam else ["red_thread"])
            matched_line_id = all_s3_lines[idx] if idx < len(all_s3_lines) else f"L{idx+1:02d}"
            clean_narration = (getattr(sc, "narration", "") or "")[:80].strip()
            shot_prompt = (
                f"Authentic Vox CL3 tactile paper diorama illustrating: {clean_narration}. "
                f"Deep 3D paper diorama on archival cream paper #F4F1EA and kraft cardstock #C9BB9C, "
                f"halftone black-and-white 60lpi cutouts with offset crimson ink #D62E1F or mustard gold #D9A441 drop-shadows, "
                f"tactile paper layers, deckle torn edges, cinematic 16:9 widescreen composition."
            )
            sc_dur = float(sc.duration_est_sec or 5.5)
            story_shots.append(StoryShotPlan(
                shot_id=shot_id,
                line_ids=[matched_line_id],
                start_hint_s=round(accum_start_s, 2),
                duration_s=round(sc_dur, 2),
                render_mode=r_mode,
                h_family=h_fam,
                tactile_props=props,
                prompt=shot_prompt,
                contains_real_person=False,
            ))
            accum_start_s += sc_dur

    payload = {
        "schema_version": "director_plan.v2",
        "project_id": ctx.run_id,
        "task_id": ctx.run_id,
        "format": "VOX_CONTINUOUS_OBJECT_ASSEMBLY_COLLAGE",
        "runtime_seconds": round(total_runtime, 2),
        "total_scenes": len(scenes),
        "total_sequence_blocks": len(chunks),
        "director_status": director_status,
        "account_slots_used": acc_pool,
        "story_shots": [s.model_dump() for s in story_shots] if story_shots else [],
        "source": {
            "b2_path": b2_source_path,
            "b2_sha256": b2_source_sha256
        },
        "prompt": {
            "path": str(master_prompt_path),
            "sha256": prompt_sha256
        },
        "chunks": [c.model_dump() for c in chunks],
        "asset_registry": asset_registry.model_dump(),
        "scenes": [s.model_dump() for s in scenes]
    }

    # Run semantic linter & invariants audit (Fail-Closed per Rule 118, 121, 139)
    linter_result = validate_and_sanitize_director_plan(payload)
    if not linter_result["ok"]:
        raise ValueError(
            f"[s05_director_plan] Production plan failed semantic linter with {len(linter_result['violations'])} "
            f"violation(s): {linter_result['violations']}"
        )

    prov = Provenance(
        generator="stages.s05_director_plan",
        prompt_id=prompt_sha256[:16] if prompt_sha256 else None,
        latency_sec=round(time.time() - start_ts, 2)
    )

    # Automatically generate flow_video_manifest.json for Google Flow / Omni 7-account dispatch (Rule 125 & 128)
    try:
        generate_7acc_flow_manifest(ctx.paths.root, ctx.run_id, scenes)
    except Exception as _man_err:
        logger.warning(f"[s05_director_plan] Notice generating workspace flow_video_manifest.json: {_man_err}")

    # Generate Vox Style Master Scene Package (System Master Sheet & Per-Scene Storyboards)
    master_sheet_manifest = None
    try:
        from app.services.master_scene_sheet import generate_master_scene_package
        scenes_dicts = [s.model_dump() for s in scenes]
        master_sheet_manifest = generate_master_scene_package(ctx, scenes=scenes_dicts, payload=payload, image_mode=False)
    except Exception as _ms_err:
        logger.warning(f"[s05_director_plan] Notice generating master_scene_package: {_ms_err}")

    if master_sheet_manifest:
        payload["master_sheets"] = {
            "dir": str(ctx.paths.root / "master_sheets"),
            "manifest": master_sheet_manifest,
        }
        # Wire dynamic story asset manifests back into each scene object (FT-201 / AVF-VOX-001)
        bundles = master_sheet_manifest.get("master_sheet_bundles", {})
        for sc_dict in payload.get("scenes", []):
            sc_id = sc_dict.get("scene_id")
            if sc_id and sc_id in bundles:
                sc_dict["master_scene_manifest"] = bundles[sc_id]

    artifact = StageArtifact(
        run_id=ctx.run_id,
        stage=STAGE,
        status="ok",
        payload=payload,
        provenance=prov
    )

    emit_artifact(artifact, ctx.paths)

    # Synchronize director_plan.json to episode directory for Remotion & downstream consumers
    ep_candidates = [
        ctx.paths.root,
        Path(os.getenv("VF_EPISODES_DIR", "/var/vf/episodes")) / ctx.run_id,
        ctx.paths.repo_root / "episodes" / ctx.run_id,
        ctx.paths.repo_root / "workspace" / ctx.run_id,
    ]
    for ep_dir in ep_candidates:
        if ep_dir.exists():
            try:
                dp_file = ep_dir / "director_plan.json"
                with open(dp_file, "w", encoding="utf-8") as f:
                    json.dump(payload, f, indent=2, ensure_ascii=False)
                logger.info(f"[s05_director_plan] Synchronized director_plan.json to {dp_file}")

                # Automatically generate and synchronize flow_video_manifest.json to episode directory
                generate_7acc_flow_manifest(ep_dir, ctx.run_id, scenes)

                # Synchronize master_sheets directory to episode directory if separate
                ms_src = ctx.paths.root / "master_sheets"
                if ms_src.exists() and ep_dir.resolve() != ctx.paths.root.resolve():
                    import shutil
                    shutil.copytree(str(ms_src), str(ep_dir / "master_sheets"), dirs_exist_ok=True)

                # Synchronize dp_plan.json and canonical prompts_forge.json for Remotion, B4 & DACL
                with open(ep_dir / "dp_plan.json", "w", encoding="utf-8") as f:
                    json.dump({"episode_id": ctx.run_id, "scenes": payload.get("scenes", [])}, f, indent=2, ensure_ascii=False)

                # [FT-301] Build and synchronize canonical Papertrails timeline.json
                try:
                    from app.services.papertrails_director import build_papertrails_timeline
                    pt_scenes = payload.get("scenes", [])
                    audio_cand = ctx.paths.audio_dir / "voice_narration.mp3"
                    audio_dur = sum(float(s.duration_est_sec or 5.0) for s in scenes)
                    whisper_segs = None
                    s9_file = ctx.paths.artifact_file(StageID.S9_VOICE_TTS.value)
                    if s9_file.exists():
                        try:
                            s9_data = json.loads(s9_file.read_text(encoding="utf-8"))
                            whisper_segs = s9_data.get("payload", {}).get("segments")
                            if s9_data.get("payload", {}).get("total_duration_sec"):
                                audio_dur = float(s9_data["payload"]["total_duration_sec"])
                        except (OSError, json.JSONDecodeError, ValueError) as s9_err:
                            logger.debug(f"[s05_director_plan] S9 read notice during timeline sync: {s9_err}")
                    pt_timeline = build_papertrails_timeline(
                        scenes_script=pt_scenes,
                        audio_path=audio_cand,
                        audio_duration=audio_dur,
                        transcript_segments=whisper_segs,
                        orientation="landscape",
                        fps=getattr(ctx.config.render, "fps", 30) if ctx.config else 30,
                    )
                    pt_file = ep_dir / "timeline.json"
                    pt_file.write_text(json.dumps(pt_timeline, indent=2, ensure_ascii=False), encoding="utf-8")
                    logger.info(f"[s05_director_plan] Synchronized Papertrails timeline.json to {pt_file}")
                except Exception as _pt_err:
                    logger.warning(f"[s05_director_plan] Notice generating Papertrails timeline: {_pt_err}")

                prompts_manifest = {
                    "episode_id": ctx.run_id,
                    "market": market,
                    "total_scenes": len(scenes),
                    "backgrounds": {s.scene_id: getattr(s, "bg_prompt", None) or s.image_prompt for s in scenes},
                    "foregrounds": {s.scene_id: s.hero_cutout_object for s in scenes},
                    "vox_collages": {s.scene_id: s.image_prompt for s in scenes},
                    "universal_video_prompt": build_universal_video_prompt(scenes[0]) if scenes else "",
                    "omni_i2v_prompts": {s.scene_id: s.i2v_prompt_omni for s in scenes},
                    "flow_i2v_prompts": {s.scene_id: s.i2v_prompt_google_flow for s in scenes},
                    "thumbnails": {}
                }
                pf_file = ep_dir / "prompts_forge.json"
                with open(pf_file, "w", encoding="utf-8") as f:
                    json.dump(prompts_manifest, f, indent=2, ensure_ascii=False)
                logger.info(f"[s05_director_plan] Synchronized prompts_forge.json to {pf_file}")

                # Emit human-readable bulk_image_prompts.txt for Gate 2/Gate 3
                bulk_lines = [f"# Bulk Image Prompts for {ctx.run_id} (Market: {market})", ""]
                for s in scenes:
                    bulk_lines.append(f"=== {s.scene_id} // {s.headline} ===")
                    bulk_lines.append(f"Target File: composite_{s.scene_id.lower()}.png")
                    bulk_lines.append(f"Narration: {getattr(s, 'narration', '')}")
                    bulk_lines.append(f"Prompt:\n{s.image_prompt.strip()}")
                    bulk_lines.append("")
                (ep_dir / "bulk_image_prompts.txt").write_text("\n".join(bulk_lines), encoding="utf-8")
                if ctx.paths.composite_seeds_dir.exists():
                    (ctx.paths.composite_seeds_dir / "prompts.txt").write_text("\n".join(bulk_lines), encoding="utf-8")
            except Exception as _sync_err:
                logger.warning(f"[s05_director_plan] Notice syncing director_plan.json to {ep_dir}: {_sync_err}")

    return artifact


MAX_USES_PER_ASSET: int = 3
MIN_GAP_SCENES: int = 4

CANONICAL_BEATS: List[str] = [
    "Cold Strike",
    "False Narrative",
    "Forensic Paper Trail",
    "Smoking Gun",
    "Modern Mirror",
]

# 12 Canonical Cinematic Camera Movements (Expanded with VOX 3D & Focus Dynamics)
CANONICAL_CAMERA_MOVES: List[str] = [
    "slow_push_in",
    "snap_zoom",
    "cinematic_pan",
    "macro_tilt",
    "slow_pull_out",
    "handheld_shake",
    "dolly_zoom",
    "focus_breathe_push",
    "continuous_drift",
    "seamless_whip_pan",
    "macro_orbit",
    "whip_zoom",
]


def validate_asset_reuse_limits(scenes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Enforces Vox Masterclass asset diversity invariants: max 3 uses per asset, min gap 4 scenes."""
    bg_usage: Dict[str, List[int]] = {}
    fg_usage: Dict[str, List[int]] = {}
    violations: List[str] = []

    for i, sc in enumerate(scenes):
        bg_k = sc.get("bg_reuse_key") or sc.get("background_reuse_key") or ""
        fg_k = sc.get("fg_reuse_key") or sc.get("foreground_reuse_key") or ""

        if bg_k:
            bg_usage.setdefault(bg_k, []).append(i)
        if fg_k:
            fg_usage.setdefault(fg_k, []).append(i)

    for k, indices in bg_usage.items():
        if len(indices) > MAX_USES_PER_ASSET:
            violations.append(f"BG asset '{k}' overused: {len(indices)} times (max {MAX_USES_PER_ASSET})")
        for a, b in zip(indices, indices[1:]):
            if b - a < MIN_GAP_SCENES:
                violations.append(f"BG asset '{k}' repeated too quickly at scenes {a} and {b} (gap {b-a} < {MIN_GAP_SCENES})")

    for k, indices in fg_usage.items():
        if len(indices) > MAX_USES_PER_ASSET:
            violations.append(f"FG asset '{k}' overused: {len(indices)} times (max {MAX_USES_PER_ASSET})")
        for a, b in zip(indices, indices[1:]):
            if b - a < MIN_GAP_SCENES:
                violations.append(f"FG asset '{k}' repeated too quickly at scenes {a} and {b} (gap {b-a} < {MIN_GAP_SCENES})")

    return {
        "ok": len(violations) == 0,
        "violations": violations,
        "bg_usage": {k: len(v) for k, v in bg_usage.items()},
        "fg_usage": {k: len(v) for k, v in fg_usage.items()}
    }


def validate_cinematic_tokens(tokens: list | None, narration: str = "") -> list:
    """Rule 128 & Rule 132: Validate and sanitize cinematic flow & transition tokens against the 38 canonical tokens.
    Provides deterministic fallback if LLM omitted tokens.
    """
    valid_set = {
        "/straightdown", "/groundlevel", "/birdseye", "/firstperson", "/secondview",
        "/closecrop", "/tightframe", "/extremeclose", "/thirdgrid", "/innerframe",
        "/darkmood", "/edgelight", "/spotbeam", "/lightrays", "/sunsetglow", "/duskhour",
        "/filmlook", "/highcontrast", "/edgefade", "/digitalglitch",
        "/whip_pan", "/smash_cut", "/match_cut", "/ink_bleed", "/zoom_through",
        "/light_leak", "/paper_tear", "/circle_wipe",
        "/dolly_zoom", "/macro_orbit", "/focus_breathe", "/continuous_drift", "/whip_zoom",
        "/map_pin_drop", "/callout_circle", "/route_draw", "/counter_countup", "/paper_stopmotion"
    }
    cleaned = []
    if isinstance(tokens, list):
        for tok in tokens:
            if isinstance(tok, str):
                t_str = tok.strip()
                if not t_str.startswith("/"):
                    t_str = f"/{t_str}"
                if t_str in valid_set and t_str not in cleaned:
                    cleaned.append(t_str)

    if not cleaned and narration:
        t_low = narration.lower()
        if any(k in t_low for k in ["bản đồ", "tọa độ", "vị trí", "biên giới", "hành trình", "tuyến đường", "map", "coordinate", "border", "route", "chokepoint"]):
            cleaned = ["/route_draw", "/callout_circle", "/map_pin_drop"]
        elif any(k in t_low for k in ["con số", "tỷ", "triệu", "đô la", "usd", "khoản tiền", "thiệt hại", "counter", "metric", "loss", "billion"]):
            cleaned = ["/counter_countup", "/snap_zoom", "/spotbeam"]
        elif any(k in t_low for k in ["hồ sơ", "con dấu", "hợp đồng", "bản án", "bàn làm việc", "dossier", "contract", "verdict", "document", "ledger", "seal", "stamp"]):
            cleaned = ["/straightdown", "/paper_stopmotion", "/edgelight"]
        elif any(k in t_low for k in ["biến mất", "toàn cảnh", "thành phố", "tòa nhà", "quốc gia", "hệ thống", "skyline", "scale"]):
            cleaned = ["/birdseye", "/duskhour", "/filmlook"]
        elif any(k in t_low for k in ["khuôn mặt", "nói", "thì thầm", "khai nhận", "nhìn thẳng", "eyes", "whisper", "confession"]):
            cleaned = ["/tightframe", "/focus_breathe", "/highcontrast"]
        elif any(k in t_low for k in ["chấn động", "bất ngờ", "sụp đổ", "shock", "collapse", "crisis", "fraud"]):
            cleaned = ["/smash_cut", "/dolly_zoom", "/darkmood"]
        else:
            cleaned = ["/thirdgrid", "/darkmood"]

    return cleaned[:3]


def sanitize_beat_spoken_for_llm(spoken_list: list) -> list:
    """
    Prune heavy Whisper audio metadata (word-level timestamps, score arrays,
    and karaoke highlight tokens) from LLM director payload.
    Preserves exact sentence text, sentence ID, and duration budget.
    Downstream Remotion props generator retains full verbatim spoken_sentences.json.
    """
    if not spoken_list:
        return []
    lean = []
    for s in spoken_list:
        if not isinstance(s, dict):
            continue
        duration_s = s.get("duration_sec")
        if duration_s is None:
            start = s.get("start")
            end = s.get("end")
            if start is not None and end is not None:
                if end <= start:
                    raise ValueError(f"Invalid sentence timestamp: end ({end}) <= start ({start}) violates Rule 118 & Rule 120")
                duration_s = round(end - start, 2)
            else:
                duration_s = 5.0
        elif duration_s <= 0:
            raise ValueError(f"Invalid duration_sec ({duration_s}) <= 0 violates Rule 118 & Rule 120")
        lean.append({
            "sentence_id": s.get("sentence_id") or s.get("id") or f"sent_{len(lean)+1:03d}",
            "text": s.get("text") or s.get("sentence") or "",
            "duration_sec": duration_s,
            "beat_index": s.get("beat_index", 1)
        })
    return lean

_sanitize_beat_spoken_for_llm = sanitize_beat_spoken_for_llm


def resolve_market_redacted_terms(market: str = "EN") -> List[str]:
    """Rule 128: Market-aware redacted terms resolver preventing CJK token bleed into EN documents."""
    m = (market or "EN").upper().strip()
    if m in ("EN", "US", "UK"):
        return ["CONFIDENTIAL", "UNVERIFIED", "RESTRICTED", "CLASSIFIED"]
    elif m == "JP":
        return ["極秘", "機密", "未確認", "非公開", "不適切", "不正"]
    elif m == "KR":
        return ["기밀", "미확인", "부적절", "위반"]
    elif m in ("VN", "VI", "VIETNAM"):
        return ["MẬT", "TỐI MẬT", "CHƯA XÁC MINH", "HẠN CHẾ"]
    return ["CONFIDENTIAL", "UNVERIFIED", "RESTRICTED"]


