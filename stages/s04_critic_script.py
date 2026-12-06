#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stages/s04_critic_script.py — Stage S4: Dual-LLM & Forensic Script Critic Council (AVF-STAB-001).

Implements Stage Shape Standard. Enforces un-tautological TTS duration calibration,
full legal/procedural/verification attribution, strict target-market script & institutional
purity, generic multi-market grounding, proportional causal claim-alignment auditing,
and calibrated rubric scoring (Rule 118, Rule 128, Rule 130, Rule 139).
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from collections import Counter
from typing import Any, Dict, List, Optional, Set, Tuple

from core.config import RunContext
from core.contracts.stages import CouncilDecision, CriticVerdict, Provenance, StageArtifact, StageID
from core.gates import emit_artifact, require_input
from tools.codemap.runtime import pipeline_stage

logger = logging.getLogger(__name__)

STAGE: StageID = StageID.S4_CRITIC_SCRIPT

_GENERIC_ACRONYM_ALLOWLIST = {"KRW", "USD", "JPY", "VND", "EUR", "GDP", "CPI", "IPO", "ETF", "LTV", "SEC", "FTC"}


def _detect_repetitive_explainer_filler(lines: List[Dict[str, Any]], topic: Optional[str] = None) -> bool:
    """Detect boilerplate template filler, repetitive openings, or legal disclaimers padded across beats."""
    import math

    texts = [str(ln.get("text", "")).strip() for ln in lines if str(ln.get("text", "")).strip()]
    if len(texts) < 6:
        return False

    # Strip legitimate single-clause 'settled' disclaimer suffixes and trailing topic mentions
    cleaned_for_tails = []
    for t in texts:
        c_tail = re.sub(
            r"\s*\((?:공식적인 잘못을 인정하지 않고 합의됨|違法性を認めることなく和解|dàn xếp mà không thừa nhận hành vi sai trái|settled without admitting wrongdoing)\)\s*$",
            "",
            t,
        ).strip()
        if topic:
            c_tail = re.sub(re.escape(topic) + r"\.?$", "", c_tail, flags=re.IGNORECASE).strip()
        cleaned_for_tails.append(c_tail)

    unique_cids = {str(cid) for ln in lines for cid in (ln.get("claim_ids") or []) if cid}
    # Allow unavoidable reuse when claims are expanded to target video duration
    tail_threshold = max(4, math.ceil(len(texts) / max(1, len(unique_cids))) + 2)

    # Check if identical normalized sentence tails (>= 18 chars) repeat beyond threshold across script
    tails = [re.sub(r"\s+", " ", t[-26:]) for t in cleaned_for_tails if len(t) >= 26]
    tail_counts = Counter(tails)
    if any(cnt >= tail_threshold for cnt in tail_counts.values()):
        return True

    # Check if identical normalized sentence openings (>= 22 chars) repeat monotonically on normal ledgers (>=6 claims or unmapped)
    if len(unique_cids) == 0 or len(unique_cids) >= 6:
        heads = [re.sub(r"\s+", " ", t[:22]) for t in texts if len(t) >= 22]
        head_counts = Counter(heads)
        if any(cnt >= max(6, int(len(texts) * 0.60)) for cnt in head_counts.values()):
            return True

    # Check generic video/meta-explainer filler phrases
    filler_patterns = [
        r"이\s*영상은\s*단순\s*정보",
        r"투자\s*판단의\s*책임은",
        r"오늘\s*이\s*영상에서는",
        r"구독과\s*좋아요",
        r"この動画は投資助言",
        r"チャンネル登録",
        r"video này chỉ mang tính",
        r"đừng quên đăng ký kênh",
        r"this video is for informational purposes only",
        r"not financial advice",
        r"before we dive in,?\s+hit subscribe",
    ]
    filler_hits = sum(1 for t in texts if any(re.search(pat, t, re.IGNORECASE) for pat in filler_patterns))
    return filler_hits >= 2


@pipeline_stage(
    id="s04_critic_script",
    order=4,
    name="Critic Council Script Audit",
    input_model="StageArtifact",
    output_model="StageArtifact",
    triggers=["stage:s03_script"],
    upstream=["s03_script"],
    downstream=["s05_director_plan"],
    artifacts=["runs/{run_id}/s04_critic_script/artifact.json"],
    verify_cmds=["python -m orchestrator.run_pipeline --only s04_critic_script --profile e2e_min"],
)
def run(ctx: RunContext) -> StageArtifact:
    """Executes Stage S4: Script Critic Council Audit."""
    start_ts = time.time()
    s3_art = require_input(STAGE, ctx.paths)
    scenes = s3_art.payload.get("scenes", [])

    preset_raw = (
        (getattr(ctx.preset, "name", ctx.preset) if ctx.preset else getattr(getattr(ctx, "manifest", None), "preset", None))
        or "story_forensic"
    )
    is_story = bool(preset_raw in ("story_forensic", "vox_narrative", "papercut_stopmotion"))
    all_gates_pass = True
    critic_payload = None
    violations: List[Dict[str, Any]] = []
    llm_telemetry: Dict[str, Any] = {"model_name": None, "total_tokens": 0, "cost_usd": 0.0}

    if is_story:
        from app.schemas.story_contracts import StoryCriticViolation, StoryScriptCriticGates, StoryScriptCriticPayload
        from app.services.story_provenance_engine import (
            GENERIC_FORENSIC_CONCEPTS,
            HANGUL_SYLLABLE_RE,
            JP_KANA_RE,
            VN_DIACRITIC_RE,
            audit_statement_claim_alignment,
            check_audit_speak_leakage,
            check_market_entity_appropriateness,
            check_narrative_case_balance,
            check_stage_direction_leakage,
            check_target_market_language_purity,
            check_within_script_redundancy,
            compute_calibrated_script_score,
            extract_claim_elements,
            line_matches_expected_qualifier,
            localize_dates_and_metrics,
            normalize_market_code,
            summarize_evidence_provenance,
        )
        from core.pacing_budgeter import estimate_script_speech_duration

        beats = s3_art.payload.get("beats", [])
        evidence_raw = s3_art.payload.get("evidence_ledger") or []
        s02_timeline: Optional[List[Dict[str, Any]]] = None
        try:
            s2_path = ctx.paths.artifact_file(StageID.S2_RESEARCH.value)
            if s2_path.exists():
                s2_data = json.loads(s2_path.read_text(encoding="utf-8"))
                s2_payload = s2_data.get("payload", {}) or {}
                if not evidence_raw:
                    evidence_raw = s2_payload.get("evidence_ledger", []) or []
                if isinstance(s2_payload.get("timeline"), list):
                    s02_timeline = [t for t in s2_payload.get("timeline", []) if isinstance(t, dict)]
        except Exception as _s2_load_err:
            logger.debug(f"[S04_CRITIC] Notice loading S02 context: {_s2_load_err}")
            if not evidence_raw:
                evidence_raw = []
        evidence_list: List[Dict[str, Any]] = [
            (c if isinstance(c, dict) else (c.model_dump() if hasattr(c, "model_dump") else {}))
            for c in evidence_raw
        ]
        evidence_map: Dict[str, Dict[str, Any]] = {
            str(c["claim_id"]): c for c in evidence_list if "claim_id" in c
        }

        raw_market = s3_art.payload.get("market") or getattr(ctx.manifest, "market", None) or "EN"
        market = normalize_market_code(raw_market)
        topic = str(s3_art.payload.get("topic", ""))
        statement_claim_map = s3_art.payload.get("statement_claim_map")

        total_words = int(s3_art.payload.get("total_words", 0))
        self_est_dur = float(s3_art.payload.get("est_duration_s", 0.0))

        preset_obj = ctx.preset if hasattr(ctx.preset, "duration_window_s") else None
        if not preset_obj:
            try:
                from app.services.preset_loader import load_preset

                preset_obj = load_preset(preset_raw)
            except Exception:
                preset_obj = None

        all_lines = [ln for b in beats for ln in b.get("lines", []) if isinstance(ln, dict)]
        all_line_texts = [str(ln.get("text", "")).strip() for ln in all_lines if str(ln.get("text", "")).strip()]
        all_text = " ".join(all_line_texts)

        # ------------------------------------------------------------------
        # Gate 1: Un-Tautological TTS Duration & Spoken-Unit Budget Window
        # ------------------------------------------------------------------
        measured_timing = estimate_script_speech_duration(
            all_line_texts,
            market=market,
            docudrama_tempo=True,
        )
        measured_dur = float(measured_timing["estimated_duration_sec"])
        measured_units = int(measured_timing["spoken_units"])
        unit_type = str(measured_timing["unit_type"])

        d_min = float(preset_obj.duration_window_s.min) if (preset_obj and hasattr(preset_obj, "duration_window_s")) else 180.0
        d_max = float(preset_obj.duration_window_s.max) if (preset_obj and hasattr(preset_obj, "duration_window_s")) else 300.0

        # Market-calibrated spoken-unit bounds corresponding to ~180s-300s docudrama pacing (single truth from pacing_budgeter)
        from core.pacing_budgeter import get_market_unit_bounds
        u_min, u_max = get_market_unit_bounds(market, preset_obj=preset_obj)

        duration_ok = True
        drift_s = abs(self_est_dur - measured_dur)
        max_allowed_drift = max(30.0, max(self_est_dur, measured_dur) * 0.25)
        if self_est_dur > 0 and drift_s > max_allowed_drift:
            duration_ok = False
            violations.append({
                "line_id": None,
                "gate": "duration_estimate_in_window",
                "detail": (
                    f"Self-reported est_duration_s={self_est_dur:.1f}s diverges from measured "
                    f"TTS timing={measured_dur:.1f}s ({measured_units} {unit_type}) by {drift_s:.1f}s."
                ),
            })
        if not (u_min <= measured_units <= u_max) or not (d_min <= measured_dur <= d_max):
            duration_ok = False
            violations.append({
                "line_id": None,
                "gate": "duration_estimate_in_window",
                "detail": (
                    f"Measured TTS duration {measured_dur:.1f}s (window {d_min:.0f}-{d_max:.0f}s) "
                    f"or spoken units {measured_units} {unit_type} (window {u_min}-{u_max}) out of bounds."
                ),
            })

        # ------------------------------------------------------------------
        # Gate 2: Every factual line has valid claim_id(s)
        # Gate 3: Legal, procedural & verification qualifiers match provenance
        # ------------------------------------------------------------------
        claims_ok = True
        legal_ok = True
        for b in beats:
            for ln in b.get("lines", []):
                line_id = str(ln.get("line_id", ""))
                text = str(ln.get("text", ""))
                c_ids = ln.get("claim_ids", []) or []
                if not c_ids:
                    from stages.s03_script import _is_editorial_pattern_interrupt
                    if _is_editorial_pattern_interrupt(ln, text, market=market):
                        continue
                    claims_ok = False
                    violations.append({
                        "line_id": line_id,
                        "gate": "every_factual_line_has_claim_id",
                        "detail": f"Line '{line_id}' has no claim_ids anchored to evidence ledger.",
                    })
                    continue

                for cid in c_ids:
                    claim = evidence_map.get(str(cid))
                    if not claim:
                        claims_ok = False
                        violations.append({
                            "line_id": line_id,
                            "gate": "every_factual_line_has_claim_id",
                            "detail": f"Claim ID '{cid}' in line '{line_id}' not found in evidence_ledger.",
                        })
                    else:
                        peer_dicts = [evidence_map[str(c)] for c in c_ids if evidence_map.get(str(c))]
                        ok_q, reason_q = line_matches_expected_qualifier(text, claim, market=market, peer_claims=peer_dicts)
                        if not ok_q:
                            legal_ok = False
                            violations.append({
                                "line_id": line_id,
                                "gate": "legal_language_matches_status",
                                "detail": f"Line '{line_id}' ({cid}): {reason_q}",
                            })

        # ------------------------------------------------------------------
        # Gate 4: Hook within time cap & 3+ micro-scenes decomposition
        # ------------------------------------------------------------------
        hook_ok = True
        if beats and len(beats) != 5:
            hook_ok = False
            violations.append({
                "line_id": "B1",
                "gate": "hook_within_20s",
                "detail": f"Story forensic script must contain exactly 5 narrative beats (found {len(beats)}).",
            })
        if beats:
            b1 = beats[0]
            b1_lines = [ln for ln in b1.get("lines", []) if isinstance(ln, dict)]
            b1_timing = estimate_script_speech_duration(
                [str(ln.get("text", "")) for ln in b1_lines],
                market=market,
                docudrama_tempo=True,
            )
            b1_measured_dur = float(b1_timing["estimated_duration_sec"])
            b1_reported_dur = float(b1.get("target_duration_s", 0) or 0)
            if max(b1_measured_dur, b1_reported_dur) > 28.0 or b1_reported_dur > 25.0:
                hook_ok = False
                violations.append({
                    "line_id": "B1",
                    "gate": "hook_within_20s",
                    "detail": (
                        f"Hook beat duration exceeds threshold: target={b1_reported_dur:.1f}s, "
                        f"measured={b1_measured_dur:.1f}s."
                    ),
                })
            if len(b1_lines) < 3:
                hook_ok = False
                violations.append({
                    "line_id": "B1",
                    "gate": "hook_within_20s",
                    "detail": f"Beat 1 Hook must contain 3-4 distinct micro-scenes (found {len(b1_lines)}).",
                })

        # ------------------------------------------------------------------
        # Gate 5: Pattern interrupt gap <= max_gap_s (using TTS-normalized time)
        # ------------------------------------------------------------------
        pattern_ok = True
        max_gap = float(preset_obj.retention.pattern_interrupt_max_gap_s) if (preset_obj and hasattr(preset_obj, "retention")) else 30.0
        curr_gap = 0.0
        for b in beats:
            for ln in b.get("lines", []):
                ln_text = str(ln.get("text", ""))
                ln_dur = float(
                    estimate_script_speech_duration([ln_text], market=market, docudrama_tempo=True)["estimated_duration_sec"]
                )
                curr_gap += max(1.0, ln_dur)
                if ln.get("visual_hook") and ln.get("visual_hook") != "none":
                    curr_gap = 0.0
                elif curr_gap > max_gap:
                    pattern_ok = False
                    violations.append({
                        "line_id": ln.get("line_id"),
                        "gate": "pattern_interrupt_gap_ok",
                        "detail": f"Pattern interrupt gap {curr_gap:.1f}s exceeded {max_gap}s at {ln.get('line_id')}.",
                    })

        # ------------------------------------------------------------------
        # Gate 6A: Target Market Script/Language Purity (EN/KR/JA/VN bidirectional)
        # Gate 6B: Market Institutional & Currency Appropriateness
        # ------------------------------------------------------------------
        grounded_proper_nouns: Set[str] = set(_GENERIC_ACRONYM_ALLOWLIST)
        for token in re.findall(r"\b[A-Z][A-Za-z0-9&\-]{1,}\b", topic):
            grounded_proper_nouns.add(token)
        for c_dict in evidence_list:
            elems = extract_claim_elements(str(c_dict.get("claim", "")))
            for ent in elems.get("entities", []):
                grounded_proper_nouns.add(ent)
            for token in re.findall(r"\b[A-Z][A-Za-z0-9&\-]{1,}\b", str(c_dict.get("source_name", ""))):
                grounded_proper_nouns.add(token)

        language_ok, lang_issues = check_target_market_language_purity(
            all_text,
            market=market,
            grounded_proper_nouns=grounded_proper_nouns,
        )
        for issue in lang_issues:
            violations.append({
                "line_id": None,
                "gate": "target_market_language_compliance",
                "detail": issue,
            })

        entity_fit_ok, entity_fit_issues = check_market_entity_appropriateness(
            all_text,
            market=market,
            evidence_ledger=evidence_list,
            topic=topic,
        )
        for issue in entity_fit_issues:
            violations.append({
                "line_id": None,
                "gate": "market_entity_appropriateness",
                "detail": issue,
            })

        # ------------------------------------------------------------------
        # Gate 7: Generic Topic Specificity Gate (Zero Hardcoded Episode Terms)
        # ------------------------------------------------------------------
        topic_specificity_ok = True
        evidence_entities: Set[str] = set()
        evidence_metrics: Set[str] = set()
        evidence_domain_stems: Set[str] = set()

        for c_dict in evidence_list:
            c_text = str(c_dict.get("claim", ""))
            elems = extract_claim_elements(c_text)
            for ent in elems.get("entities", []):
                evidence_entities.add(ent.lower())
            for met in elems.get("metrics", []) + elems.get("dates", []):
                clean_m = met.strip().lower()
                if clean_m:
                    evidence_metrics.add(clean_m)
            for st_tok in elems.get("stems", []):
                if len(st_tok) >= 3:
                    evidence_domain_stems.add(st_tok)

        all_text_lower = all_text.lower()
        all_text_nospace = re.sub(r"[,\s]+", "", all_text_lower)

        def _term_present(term: str) -> bool:
            t_norm = re.sub(r"[,\s]+", "", term)
            if term in all_text_lower or (len(t_norm) >= 2 and t_norm in all_text_nospace):
                return True
            if len(t_norm) >= 5 and re.fullmatch(r"[가-힣]+", t_norm) and t_norm[-3:] in all_text_nospace:
                return True
            t_words = term.split()
            if len(t_words) >= 3:
                head_phrase = " ".join(t_words[:2])
                if len(head_phrase) >= 8 and head_phrase in all_text_lower:
                    return True
            return False

        def _metric_present(m_tok: str) -> bool:
            if _term_present(m_tok):
                return True
            loc_m = localize_dates_and_metrics(m_tok, market).strip().lower()
            return bool(loc_m and _term_present(loc_m))

        def _stem_present(st_tok: str) -> bool:
            if st_tok in all_text_lower:
                return True
            if st_tok in GENERIC_FORENSIC_CONCEPTS:
                for lang_terms in GENERIC_FORENSIC_CONCEPTS[st_tok].values():
                    if any(lt.lower() in all_text_lower for lt in lang_terms):
                        return True
            return False

        matched_entities = [e for e in evidence_entities if _term_present(e)]
        matched_metrics = [m_tok for m_tok in evidence_metrics if _metric_present(m_tok)]
        matched_stems = [st_tok for st_tok in evidence_domain_stems if _stem_present(st_tok)]

        # In cross-script markets (e.g. EN evidence synthesized cleanly into KR/JA/VN),
        # check native entities & short acronyms rather than forcing unlocalized Latin proper phrases.
        is_cross_script_synth = False
        if market in ("KR", "JA", "VN") and evidence_entities:
            native_entities = [
                e for e in evidence_entities
                if HANGUL_SYLLABLE_RE.search(e)
                or JP_KANA_RE.search(e)
                or VN_DIACRITIC_RE.search(e)
                or re.fullmatch(r"[a-z0-9&\-]{2,8}", e)
            ]
            if len(native_entities) < len(evidence_entities) and len(matched_stems) >= 3:
                is_cross_script_synth = True

        min_req_entities = min(3, len(evidence_entities)) if evidence_entities else 0
        min_req_metrics = min(1, len(evidence_metrics)) if evidence_metrics else 0

        # Substantive topic specificity passes if:
        # 1. Direct entity match meets min_req_entities, OR
        # 2. At least 2 entities matched AND at least 2 quantitative metrics/dates matched, OR
        # 3. At least 1 entity matched AND at least 3 quantitative metrics/dates matched AND 3+ domain stems matched
        has_substantive_anchors = (
            len(matched_entities) >= min_req_entities
            or (len(matched_entities) >= 2 and len(matched_metrics) >= 2)
            or (len(matched_entities) >= 1 and len(matched_metrics) >= 3 and len(matched_stems) >= 3)
            or is_cross_script_synth
        )

        if evidence_entities and not has_substantive_anchors:
            # Allow high-specificity ledger domain stems only if explicit institutional entities < 3
            if len(evidence_entities) < 3 and (len(matched_entities) + len(matched_stems)) >= 3:
                pass
            else:
                topic_specificity_ok = False
                violations.append({
                    "line_id": None,
                    "gate": "topic_specificity_gate",
                    "detail": (
                        f"Script failed topic specificity: found {len(matched_entities)} concrete ledger entities "
                        f"(minimum {min_req_entities} required)."
                    ),
                })
        elif not evidence_entities and len(evidence_domain_stems) >= 3 and len(matched_stems) < 3:
            topic_specificity_ok = False
            violations.append({
                "line_id": None,
                "gate": "topic_specificity_gate",
                "detail": f"Script failed topic specificity: matched only {len(matched_stems)} domain concepts from ledger.",
            })

        if evidence_metrics and len(matched_metrics) < min_req_metrics:
            topic_specificity_ok = False
            violations.append({
                "line_id": None,
                "gate": "topic_specificity_gate",
                "detail": (
                    f"Script failed topic specificity: found {len(matched_metrics)} quantitative metrics/dates "
                    f"(minimum {min_req_metrics} required)."
                ),
            })

        # ------------------------------------------------------------------
        # Gate 8: Proportional Coverage, Catalyst/Mechanism Priority, Polarity & Statement-Claim Audit
        # ------------------------------------------------------------------
        claim_audit = audit_statement_claim_alignment(
            beats=beats,
            evidence_ledger=evidence_list,
            statement_claim_map=statement_claim_map,
            market=market,
        )
        claim_coverage_ok = bool(claim_audit["passed"])

        if not claim_audit["coverage_ok"]:
            violations.append({
                "line_id": None,
                "gate": "claim_coverage_gate",
                "detail": (
                    f"Claim coverage insufficient: substantively covered "
                    f"{claim_audit['substantive_covered_count']}/{claim_audit['total_claims']} "
                    f"({claim_audit['coverage_ratio']:.0%}, minimum 60% required)."
                ),
            })
        if not claim_audit["catalysts_ok"]:
            violations.append({
                "line_id": None,
                "gate": "claim_coverage_gate",
                "detail": (
                    f"Primary catalyst coverage incomplete: covered "
                    f"{claim_audit['verified_catalysts_covered']}/{claim_audit['verified_catalysts_total']} "
                    "verified catalysts (100% required)."
                ),
            })
        if not claim_audit["mechanisms_ok"]:
            violations.append({
                "line_id": None,
                "gate": "claim_coverage_gate",
                "detail": (
                    f"Transmission mechanism coverage incomplete: covered "
                    f"{claim_audit['verified_mechanisms_covered']}/{claim_audit['verified_mechanisms_total']} "
                    "verified mechanisms (>=75% required)."
                ),
            })
        if claim_audit["beat1_unverified_elevation"]:
            violations.append({
                "line_id": "B1",
                "gate": "claim_coverage_gate",
                "detail": "Beat 1 opening hook premise relies solely on an unverified secondary claim without verified anchor.",
            })
        for pm in claim_audit.get("polarity_mismatches", []):
            violations.append({
                "line_id": None,
                "gate": "claim_coverage_gate",
                "detail": pm,
            })
        for ugap in claim_audit.get("unverified_attribution_gaps", []):
            legal_ok = False
            violations.append({
                "line_id": None,
                "gate": "legal_language_matches_status",
                "detail": ugap,
            })

        # Guard against per-line dummy citation padding on lines lacking any claim overlap
        hollow_line_citations = 0
        total_line_citations = 0
        for ln in all_lines:
            ln_txt = str(ln.get("text", ""))
            for cid in ln.get("claim_ids", []) or []:
                cl_obj = evidence_map.get(str(cid))
                if cl_obj is None:
                    continue
                total_line_citations += 1
                from app.services.story_provenance_engine import has_entity_or_metric_signal

                ok_sig, _ = has_entity_or_metric_signal(
                    ln_txt,
                    extract_claim_elements(str(cl_obj.get("claim", ""))),
                    min_stem_hits=1,
                )
                if not ok_sig:
                    hollow_line_citations += 1

        if total_line_citations > 0 and (hollow_line_citations / total_line_citations) > 0.40:
            claim_coverage_ok = False
            violations.append({
                "line_id": None,
                "gate": "claim_coverage_gate",
                "detail": (
                    f"Excessive hollow citations: {hollow_line_citations}/{total_line_citations} line citations "
                    "lack factual entity, numeric metric, or keyword overlap."
                ),
            })

        has_explainer_filler = _detect_repetitive_explainer_filler(all_lines, topic=topic)
        if has_explainer_filler:
            pattern_ok = False
            violations.append({
                "line_id": None,
                "gate": "pattern_interrupt_gap_ok",
                "detail": "Repetitive explainer disclaimer/filler phrasing detected across script beats.",
            })

        prov_summary = summarize_evidence_provenance(evidence_list)
        unverified_dossier_block = bool(
            len(evidence_list) >= 8
            and prov_summary.get("verified_primary", 0) == 0
            and float(prov_summary.get("verified_or_corroborated_ratio", 0.0)) < 0.30
        )
        if unverified_dossier_block:
            violations.append({
                "line_id": None,
                "gate": "topic_specificity_gate",
                "detail": (
                    f"Insufficient primary/corroborated grounding: {prov_summary.get('verified_primary', 0)} primary, "
                    f"{prov_summary.get('verified_or_corroborated_ratio', 0.0):.0%} corroborated across {len(evidence_list)} claims."
                ),
            })

        # ------------------------------------------------------------------
        # Gate 9: Anti-Double-Hedging & KR Broadcast Register Gate (Rule 128 / 131)
        # ------------------------------------------------------------------
        from app.services.story_provenance_engine import (
            check_currency_sanity,
            check_kr_broadcast_register,
            check_script_double_hedging,
            strip_attribution_prefix,
        )

        double_hedging_ok, double_hedging_issues = check_script_double_hedging(all_lines, market=market)
        if not double_hedging_ok:
            for issue in double_hedging_issues:
                violations.append({
                    "line_id": None,
                    "gate": "anti_double_hedging_gate",
                    "detail": issue,
                })

        kr_reg_ok, kr_reg_issues = check_kr_broadcast_register(all_lines, market=market)
        if not kr_reg_ok:
            language_ok = False
            for issue in kr_reg_issues:
                violations.append({
                    "line_id": None,
                    "gate": "target_market_language_compliance",
                    "detail": issue,
                })

        # ------------------------------------------------------------------
        # Gate 10: Currency Sanity Gate (Local FX scaling & currency symbol consistency)
        # ------------------------------------------------------------------
        money_usd_val = getattr(getattr(ctx, "manifest", None), "money_at_stake_usd", None)
        if money_usd_val is None:
            s1_file = ctx.paths.artifact_file("s01_ideation")
            if s1_file.exists():
                try:
                    s1_data = json.loads(s1_file.read_text(encoding="utf-8"))
                    s1_payload = s1_data.get("payload", {})
                    if isinstance(s1_payload, dict):
                        money_usd_val = s1_payload.get("money_at_stake_usd")
                except Exception as _s1_err:
                    logger.debug(f"[S04_CRITIC] S01 artifact money_at_stake_usd not loaded: {_s1_err}")
        currency_sanity_ok, currency_issues = check_currency_sanity(
            money_at_stake_usd=money_usd_val,
            all_text=all_text,
            market=market,
        )
        if not currency_sanity_ok:
            for issue in currency_issues:
                violations.append({
                    "line_id": None,
                    "gate": "currency_sanity_gate",
                    "detail": issue,
                })

        # ------------------------------------------------------------------
        # Gate 11: Beat 5 Living Warning & Anti-Monopoly Gate (Rule 131)
        # ------------------------------------------------------------------
        living_warning_ok = True
        if len(beats) >= 5:
            b5 = beats[4]
            b5_lines = [ln for ln in b5.get("lines", []) if isinstance(ln, dict)]
            has_b5_living_warning = any(
                str(ln.get("visual_hook", "")).lower() in ("stop_motion_hit", "pattern_interrupt")
                and len(ln.get("claim_ids", []) or []) == 0
                for ln in b5_lines
            )
            if not has_b5_living_warning:
                has_b5_living_warning = any(
                    any(
                        warn in str(ln.get("text", "")).lower()
                        for warn in ("빈틈", "경고", "남겨진", "구독", "추적", "歪み", "hổng", "loophole", "warning", "subscribe", "follow", "登録", "đăng ký", "theo dõi")
                    )
                    for ln in b5_lines
                )
            if not has_b5_living_warning and len(b5_lines) >= 3:
                living_warning_ok = False
                violations.append({
                    "line_id": "B5",
                    "gate": "living_warning_gate",
                    "detail": "Beat 5 must contain a Living Warning / pattern interrupt reflecting on systemic unresolved risks.",
                })

        # ------------------------------------------------------------------
        # Gate 12: Beat Advancement & Anti-Spoken-Redundancy Gate (Rule 130/131)
        # ------------------------------------------------------------------
        spoken_redundancy_ok = True
        substantive_lines: List[Tuple[str, str, str, Set[str], List[str]]] = []
        for b in beats:
            b_id = str(b.get("beat_id", ""))
            for ln in b.get("lines", []):
                t_raw = str(ln.get("text", "")).strip()
                if not t_raw:
                    continue
                core_t, _ = strip_attribution_prefix(t_raw, market=market)
                core_t = re.sub(r"^[가-힣A-Za-z0-9\s,·]+(?:따르면|의하면|보면|revealed|reported|indicates|states)[,:]?\s*", "", core_t)
                words = set(re.findall(r"[가-힣A-Za-z0-9]{2,}", core_t.lower()))
                cids = [cid for cid in (ln.get("claim_ids", []) or []) if cid]
                if len(words) >= 4:
                    substantive_lines.append((b_id, str(ln.get("line_id", "")), core_t, words, cids))

        # Redundancy check: Beat 5 must advance the narrative and not repeat Beat 1 or Beat 3 claims
        # When evidence ledger has sufficient claims (>= 8), B5 repeating B1/B3 lines near-verbatim is a strict failure (Rule 131)
        for i, (b1_id, l1_id, t1, w1, c1) in enumerate(substantive_lines):
            for b2_id, l2_id, t2, w2, c2 in substantive_lines[i + 1:]:
                if b1_id != b2_id:
                    shared_claims = set(c1) & set(c2)
                    intersection = len(w1 & w2)
                    min_len = min(len(w1), len(w2))
                    containment = (intersection / min_len) if min_len > 0 else 0.0

                    is_b5_b1_b3_echo = (
                        (b1_id.startswith("B5") and (b2_id.startswith("B1") or b2_id.startswith("B3")))
                        or (b2_id.startswith("B5") and (b1_id.startswith("B1") or b1_id.startswith("B3")))
                    )
                    if is_b5_b1_b3_echo and shared_claims and containment >= 0.50 and len(evidence_list) >= 8:
                        spoken_redundancy_ok = False
                        violations.append({
                            "line_id": l2_id if b2_id.startswith("B5") else l1_id,
                            "gate": "spoken_redundancy_gate",
                            "detail": f"Beat 5 line repeats claim(s) {list(shared_claims)} from {b1_id if b2_id.startswith('B5') else b2_id} near-verbatim (containment {containment:.0%}), causing spoken redundancy and stalling narrative advancement (Rule 131).",
                        })
                    elif containment >= 0.95 and len(evidence_list) >= 8:
                        spoken_redundancy_ok = False
                        violations.append({
                            "line_id": l2_id,
                            "gate": "spoken_redundancy_gate",
                            "detail": f"Line '{l2_id}' in {b2_id} duplicates line '{l1_id}' in {b1_id} near-verbatim (overlap {containment:.0%}).",
                        })

        within_red_ok, within_red_issues = check_within_script_redundancy(beats, evidence_list, market=market)
        if not within_red_ok:
            spoken_redundancy_ok = False
            for r_issue in within_red_issues:
                violations.append({
                    "line_id": None,
                    "gate": "spoken_redundancy_gate",
                    "detail": r_issue,
                })

        # ------------------------------------------------------------------
        # Gate 13: Anti-Audit-Speak & Anti-Stage-Direction Gates
        # Gate 14: Narrative Case Balance & Visualizability Gate (Anti-Textbook)
        # ------------------------------------------------------------------
        audit_speak_ok, audit_speak_issues = check_audit_speak_leakage(all_lines, market=market)
        if not audit_speak_ok:
            for issue in audit_speak_issues:
                violations.append({
                    "line_id": None,
                    "gate": "anti_audit_speak_gate",
                    "detail": issue,
                })

        stage_dir_ok, stage_dir_issues = check_stage_direction_leakage(all_lines, market=market)
        if not stage_dir_ok:
            for s_issue in stage_dir_issues:
                s_lid = s_issue.split(":", 1)[0].strip() if ":" in s_issue else None
                violations.append({
                    "line_id": s_lid if (s_lid and s_lid.startswith("B")) else None,
                    "gate": "anti_stage_direction_gate",
                    "detail": s_issue,
                })

        narrative_balance_ok, narrative_balance_issues, narrative_balance_summary = check_narrative_case_balance(
            beats, evidence_list, timeline=s02_timeline, market=market
        )
        if not narrative_balance_ok:
            for issue in narrative_balance_issues:
                violations.append({
                    "line_id": None,
                    "gate": "narrative_case_balance_gate",
                    "detail": issue,
                })

        from app.services.story_provenance_engine import check_hook_watchability_and_retention
        watchability_ok, watchability_issues, watchability_summary = check_hook_watchability_and_retention(
            beats,
            evidence_list,
            title=str(s3_art.payload.get("title") or ""),
            market=market,
        )
        if not watchability_ok:
            for w_issue in watchability_issues:
                violations.append({
                    "line_id": "B1" if "Beat 1" in w_issue else ("B5" if "Beat 5" in w_issue else None),
                    "gate": "watchability_hook_gate",
                    "detail": w_issue,
                })

        # ------------------------------------------------------------------
        # Active LLM Critic Evaluation via model_gateway (Live Runs Only)
        # ------------------------------------------------------------------
        det_duration_ok = bool(duration_ok)
        det_hook_ok = bool(hook_ok)
        det_legal_ok = bool(legal_ok)
        det_watchability_ok = bool(watchability_ok)
        llm_verdict = None
        llm_score = None
        llm_feedback: List[str] = []
        if not ctx.dry_run:
            try:
                from app.services.model_gateway import get_global_gateway
                from core.llm_json import parse_llm_json

                gateway = get_global_gateway()
                gateway.begin_stage_telemetry()
                prompt_file = ctx.paths.repo_root / "config" / "prompts" / "story_forensic" / "s04_critic_script.md"
                system_prompt = prompt_file.read_text(encoding="utf-8") if prompt_file.is_file() else ""
                if system_prompt:
                    script_summary = {
                        "market": market,
                        "preset": preset_raw,
                        "topic": topic,
                        "title": str(s3_art.payload.get("title") or ""),
                        "measured_spoken_units": measured_units,
                        "measured_unit_type": unit_type,
                        "deterministic_unit_bounds": [u_min, u_max],
                        "self_est_duration_s": self_est_dur,
                        "measured_speech_duration_s": measured_dur,
                        "deterministic_duration_window_s": [d_min, d_max],
                        "deterministic_duration_ok": det_duration_ok,
                        "deterministic_hook_ok": det_hook_ok,
                        "narrative_balance_summary": narrative_balance_summary,
                        "watchability_summary": watchability_summary,
                        "statement_claim_audit": claim_audit,
                        "beats": beats,
                    }
                    if market not in ("KR", "JA"):
                        script_summary["total_words"] = total_words
                    user_prompt = (
                        f"Target Market: {market}\n"
                        f"Preset Style: {preset_raw}\n"
                        f"Script Under Audit:\n{json.dumps(script_summary, indent=2, ensure_ascii=False)}\n\n"
                        f"Evidence Ledger:\n{json.dumps(evidence_list, indent=2, ensure_ascii=False)}\n\n"
                        "Audit the script against all 15 evaluation gates (provenance verification, "
                        "legal/procedural qualifier specificity, script/institutional purity, causal polarity & claim coverage, "
                        "anti_audit_speak_gate, anti_stage_direction_gate, spoken_redundancy_gate, narrative_case_balance_gate, and watchability_hook_gate). "
                        f"NOTE: Deterministic TTS timing already verified duration={measured_dur:.2f}s ({measured_units} {unit_type}) "
                        f"against preset window [{d_min:.0f}s, {d_max:.0f}s] with deterministic_duration_ok={det_duration_ok}; do NOT invent a word-count or 180s-floor mismatch when deterministic_duration_ok=True.\n"
                        f"NOTE: deterministic_hook_ok={det_hook_ok} has already verified Beat 1 speech duration against the <= 25s cap; do NOT fail hook_within_20s demanding downstream S09 TTS measurement when deterministic_hook_ok=True.\n"
                        "NOTE: Audit whether the spoken script faithfully matches each cited ledger entry's source_name, verification_status, legal_status, and claim; do NOT fail the script merely because an upstream S02 ledger URL is an RSS/aggregator link when the script properly names the outlet and qualifies the status.\n"
                        "NOTE: Concise stakes-first B1_hook lines (0-20s) without leading media-outlet names (keeping clean reported qualifiers like '보도에 따르면' / '전해졌습니다') and a non-factual Beat 5 subscribe/series closing line (claim_ids: []) are REQUIRED by watchability_hook_gate; do NOT penalize them under legal_language_matches_status or every_factual_line_has_claim_id.\n"
                        "NOTE: Standard preliminary unverified qualifiers (e.g. '초기/미확인 보도', 'preliminary/initial unverified reports', '未確認の初期報道', 'thông tin ban đầu chưa kiểm chứng') mark unconfirmed evidentiary status rather than chronological 'first-ever' claims; do NOT reject them as chronological errors.\n"
                        "NOTE: Short 2-6 word pattern interrupt lines (e.g. '경고는 무시됐습니다.', 'The warning was ignored.') are dramatic pacing shifts, NOT factual evidentiary claims; do NOT require claim_ids or attribution qualifiers on them.\n"
                        "NOTE: Single-attribution rule (anti-double-hedging): In B2-B4, if a line ALREADY opens with explicit outlet attribution + unverified qualifier (e.g. '<매체명>의 확인되지 않은 초기 보도에 따르면,' / '<매체명>의 미확인 보도에서는'), clean active ending verbs ('요구했습니다.', '담겼습니다.', '분석입니다.') satisfy legal_language_matches_status — do NOT demand double-hedging reported verb suffixes at the sentence ending.\n"
                        "NOTE: Natural journalistic reported predicates (e.g. '~것으로 보도됐습니다', '~것으로 전해졌습니다') in Asian languages are appropriate attribution markers and do not constitute repetitive disclaimer boilerplate when the main narrative facts are substantively varied.\n"
                        "NOTE: Penalize dry statutory-textbook lectures (>35% law articles) or internal missing-document disclaimers spoken aloud, and verify tangible visualizable scenes for Beats 2-5.\n"
                        "Output ONLY a single valid JSON block starting with { and ending with }."
                    )
                    llm_cfg_s04 = getattr(ctx.config, "llm", None)
                    s04_model = (os.getenv("S04_CRITIC_MODEL") or getattr(llm_cfg_s04, "s04_critic_model", None) or "gpt-6.2-astra").strip()
                    raw_s04_fb = os.getenv("S04_CRITIC_FALLBACK")
                    if raw_s04_fb is not None:
                        s04_fallback = None if raw_s04_fb.strip().lower() in ("", "none", "null") else raw_s04_fb.strip()
                    else:
                        s04_fallback = getattr(llm_cfg_s04, "s04_critic_fallback", "gpt-6-astra")
                    s04_timeout = float(os.getenv("S04_TIMEOUT_SEC") or getattr(llm_cfg_s04, "s04_timeout_sec", None) or 180.0)
                    s04_max_tokens_cfg = int(os.getenv("S04_MAX_TOKENS") or getattr(llm_cfg_s04, "s04_max_tokens", None) or 7500)
                    raw_s04_effort = os.getenv("S04_REASONING_EFFORT")
                    if raw_s04_effort is not None:
                        s04_reasoning_effort = None if raw_s04_effort.strip().lower() in ("", "none", "null") else raw_s04_effort.strip()
                    else:
                        s04_reasoning_effort = getattr(llm_cfg_s04, "s04_reasoning_effort", "low") or None
                    s04_max_tokens = min(s04_max_tokens_cfg, gateway.get_output_reservation(s04_model))
                    raw_resp = gateway.call_llm(
                        prompt=user_prompt,
                        model=s04_model,
                        system_prompt=system_prompt,
                        max_tokens=s04_max_tokens,
                        temperature=0.2,
                        timeout=s04_timeout,
                        fallback=s04_fallback,
                        reasoning_effort=s04_reasoning_effort,
                    )
                    try:
                        parsed_critic = parse_llm_json(raw_resp)
                    except ValueError as _parse_err1:
                        retry_s04_model = s04_fallback or s04_model
                        logger.warning(f"[S04_CRITIC] Primary LLM JSON parse failed ({_parse_err1}); retrying with {retry_s04_model}.")
                        parsed_critic = {}
                    if isinstance(parsed_critic, list):
                        parsed_critic = parsed_critic[0] if parsed_critic and isinstance(parsed_critic[0], dict) else {}
                    if not isinstance(parsed_critic, dict) or "verdict" not in parsed_critic:
                        retry_s04_model = s04_fallback or s04_model
                        retry_s04_fb = s04_model if s04_fallback else None
                        retry_s04_max_tokens = min(s04_max_tokens_cfg, gateway.get_output_reservation(retry_s04_model))
                        raw_resp_retry = gateway.call_llm(
                            prompt=user_prompt,
                            model=retry_s04_model,
                            system_prompt=system_prompt,
                            max_tokens=retry_s04_max_tokens,
                            temperature=0.1,
                            timeout=s04_timeout,
                            fallback=retry_s04_fb,
                            reasoning_effort=s04_reasoning_effort,
                        )
                        parsed_critic = parse_llm_json(raw_resp_retry)
                        if isinstance(parsed_critic, list):
                            parsed_critic = parsed_critic[0] if parsed_critic and isinstance(parsed_critic[0], dict) else {}
                    if not isinstance(parsed_critic, dict):
                        parsed_critic = {}

                    raw_verdict = str(parsed_critic.get("verdict", "")).strip().lower()
                    if raw_verdict in ("fail", "rejected"):
                        llm_verdict = "fail"
                    elif raw_verdict == "revise":
                        llm_verdict = "revise"
                    elif raw_verdict in ("pass", "approved"):
                        llm_verdict = "pass"

                    if parsed_critic.get("aggregate_score") is not None:
                        llm_score = float(parsed_critic["aggregate_score"])

                    all_lines_dict = {str(ln.get("line_id")): ln for ln in all_lines if isinstance(ln, dict)}
                    from stages.s03_script import _is_editorial_pattern_interrupt

                    raw_llm_viols = [v for v in (parsed_critic.get("violations") or []) if isinstance(v, dict) and v.get("gate")]
                    kept_llm_viols = []
                    for v in raw_llm_viols:
                        g_name = v.get("gate")
                        lid = str(v.get("line_id", ""))
                        if det_duration_ok and g_name == "duration_estimate_in_window":
                            continue
                        if det_hook_ok and g_name == "hook_within_20s":
                            if re.search(r"tts|실측|목표값|25초|25\s*sec|duration|measured|runtime", str(v.get("detail", "")), re.IGNORECASE):
                                continue
                        if det_legal_ok and lid.startswith("B1_") and g_name == "legal_language_matches_status":
                            if re.search(r"outlet|source_name|매체명|출처를 특정|without naming|does not identify|unspecified report", str(v.get("detail", "")), re.IGNORECASE):
                                continue
                        if det_watchability_ok and g_name == "watchability_hook_gate" and (lid.startswith("B5_") or lid == "B5"):
                            if re.search(r"subscribe|question|closing|ending|구독|질문|마무리", str(v.get("detail", "")), re.IGNORECASE):
                                continue
                        target_ln = all_lines_dict.get(lid)
                        if det_legal_ok and target_ln and g_name == "legal_language_matches_status" and lid.startswith(("B2_", "B3_", "B4_")):
                            ln_text = str(target_ln.get("text", "")).strip()
                            has_explicit_prefix = bool(re.match(
                                r"^(?:[^\s,.]+(?:의|에\s*따른)?\s*(?:확인되지\s*않은\s*(?:초기\s*)?|미확인\s*|일부\s*)?보도(?:에\s*따르면|에서는|가)|Initial\s+(?:unverified|preliminary)\s+reports\s+from\s+|Unverified\s+reports\s+from\s+)",
                                ln_text,
                                re.IGNORECASE,
                            ))
                            if has_explicit_prefix and re.search(
                                r"서술어|어미|종결|단정|전해졌|보도됐|알려졌|보도했다|stated\s+as|assertive|reported\s+verb|hedg",
                                str(v.get("detail", "")),
                                re.IGNORECASE,
                            ):
                                continue
                        if target_ln and _is_editorial_pattern_interrupt(target_ln, str(target_ln.get("text", "")), market=market):
                            if g_name in ("statement_claim_alignment_ok", "legal_language_matches_status", "every_factual_line_has_claim_id", "market_entity_appropriateness", "pattern_interrupt_gap_ok"):
                                continue
                        violations.append(v)
                        kept_llm_viols.append(v)

                    # If every violation raised by LLM was filtered as invalid (e.g. det_duration_ok=True or pattern interrupt), do not treat the discarded rejection as active
                    if raw_llm_viols and not kept_llm_viols and llm_verdict in ("fail", "revise"):
                        logger.info("[S04_CRITIC] Discarded %d spurious LLM violation(s) overridden by deterministic gates; clearing verdict override.", len(raw_llm_viols))
                        llm_verdict = "pass"

                    kept_llm_gates = {v.get("gate") for v in kept_llm_viols if isinstance(v, dict)}

                    if isinstance(parsed_critic.get("gates"), dict):
                        g_map = parsed_critic["gates"]
                        if not det_duration_ok and g_map.get("duration_estimate_in_window") is False:
                            duration_ok = False
                        if g_map.get("every_factual_line_has_claim_id") is False and "every_factual_line_has_claim_id" in kept_llm_gates:
                            claims_ok = False
                        if g_map.get("legal_language_matches_status") is False and "legal_language_matches_status" in kept_llm_gates:
                            legal_ok = False
                        if g_map.get("hook_within_20s") is False and (not det_hook_ok or "hook_within_20s" in kept_llm_gates):
                            hook_ok = False
                        if g_map.get("pattern_interrupt_gap_ok") is False and "pattern_interrupt_gap_ok" in kept_llm_gates:
                            pattern_ok = False
                        if g_map.get("target_market_language_compliance") is False:
                            language_ok = False
                        if g_map.get("market_entity_appropriateness") is False and "market_entity_appropriateness" in kept_llm_gates:
                            entity_fit_ok = False
                        if g_map.get("topic_specificity_gate") is False:
                            topic_specificity_ok = False
                        if (g_map.get("claim_coverage_gate") is False or g_map.get("statement_claim_alignment_ok") is False) and ("claim_coverage_gate" in kept_llm_gates or "statement_claim_alignment_ok" in kept_llm_gates):
                            claim_coverage_ok = False
                        if g_map.get("anti_audit_speak_gate") is False and "anti_audit_speak_gate" in kept_llm_gates:
                            audit_speak_ok = False
                        if g_map.get("anti_stage_direction_gate") is False and "anti_stage_direction_gate" in kept_llm_gates:
                            stage_dir_ok = False
                        if g_map.get("spoken_redundancy_gate") is False and "spoken_redundancy_gate" in kept_llm_gates:
                            spoken_redundancy_ok = False
                        if g_map.get("narrative_case_balance_gate") is False and "narrative_case_balance_gate" in kept_llm_gates:
                            narrative_balance_ok = False
                    for feed in parsed_critic.get("feedback", []):
                        llm_feedback.append(str(feed))
                    if llm_verdict in ("fail", "revise") and not kept_llm_viols:
                        violations.append({
                            "line_id": None,
                            "gate": "claim_coverage_gate",
                            "detail": f"LLM supervisor verdict '{llm_verdict}': {'; '.join(llm_feedback) if llm_feedback else 'Revision required by supervisor'}",
                        })
            except Exception as _llm_err:
                logger.warning(f"[S04_CRITIC] Live LLM critic evaluation unavailable: {_llm_err}")
                llm_verdict = None
                llm_score = None
            finally:
                try:
                    llm_telemetry = gateway.end_stage_telemetry()
                except Exception as _tel_err:
                    logger.debug(f"[S04_CRITIC] Telemetry finalization notice: {_tel_err}")

        programmatic_pass = bool(
            duration_ok
            and claims_ok
            and legal_ok
            and hook_ok
            and pattern_ok
            and language_ok
            and entity_fit_ok
            and topic_specificity_ok
            and claim_coverage_ok
            and double_hedging_ok
            and currency_sanity_ok
            and living_warning_ok
            and spoken_redundancy_ok
            and audit_speak_ok
            and stage_dir_ok
            and narrative_balance_ok
            and watchability_ok
            and bool(claim_audit["passed"])
        )

        gates_dict: Dict[str, bool] = {
            "duration_estimate_in_window": duration_ok,
            "every_factual_line_has_claim_id": claims_ok,
            "legal_language_matches_status": legal_ok,
            "hook_within_20s": hook_ok,
            "pattern_interrupt_gap_ok": pattern_ok,
            "target_market_language_compliance": language_ok,
            "market_entity_appropriateness": entity_fit_ok,
            "topic_specificity_gate": topic_specificity_ok,
            "claim_coverage_gate": claim_coverage_ok,
            "statement_claim_alignment_ok": bool(claim_audit["passed"]),
            "anti_double_hedging_gate": double_hedging_ok,
            "currency_sanity_gate": currency_sanity_ok,
            "living_warning_gate": living_warning_ok,
            "spoken_redundancy_gate": spoken_redundancy_ok,
            "anti_audit_speak_gate": audit_speak_ok,
            "anti_stage_direction_gate": stage_dir_ok,
            "narrative_case_balance_gate": narrative_balance_ok,
            "watchability_hook_gate": watchability_ok,
        }

        calibrated = compute_calibrated_script_score(
            gates=gates_dict,
            evidence_ledger=evidence_list,
            claim_audit=claim_audit,
            violations_count=len(violations),
            has_explainer_filler=has_explainer_filler,
        )
        rubric_score = float(calibrated["aggregate_score"])
        raw_rubric_sum = float(calibrated.get("raw_rubric_sum", rubric_score))

        if not programmatic_pass:
            verdict_str = "fail"
            if llm_score is not None:
                agg_score = round(min(rubric_score, float(llm_score), 6.5), 2)
                score_source = "llm_judge"
            else:
                agg_score = rubric_score
                score_source = "deterministic_calibrated_rubric"
        elif unverified_dossier_block:
            verdict_str = "revise"
            agg_score = min(rubric_score, 7.2)
            score_source = "deterministic_calibrated_rubric"
        elif llm_verdict in ("fail", "revise"):
            verdict_str = llm_verdict
            agg_score = round(min(float(llm_score) if llm_score is not None else rubric_score, 7.2), 2)
            score_source = "llm_judge"
        elif llm_score is not None:
            verdict_str = "pass"
            agg_score = round(min(float(llm_score), raw_rubric_sum), 2)
            score_source = "llm_judge"
        else:
            verdict_str = "pass"
            agg_score = rubric_score
            score_source = "deterministic_calibrated_rubric"

        all_gates_pass = verdict_str == "pass"

        critic_payload = StoryScriptCriticPayload(
            verdict=verdict_str,
            gates=StoryScriptCriticGates(**gates_dict),
            violations=[StoryCriticViolation(**v) for v in violations],
            aggregate_score=agg_score,
        )
        payload = critic_payload.model_dump()
        payload["round_number"] = 1
        payload["max_rounds"] = ctx.config.limits.critic_max_rounds
        payload["score_source"] = score_source
        payload["score_breakdown"] = calibrated["breakdown"]
        payload["measured_speech_duration_s"] = measured_dur
        payload["measured_spoken_units"] = measured_units
        payload["measured_unit_type"] = unit_type
        payload["statement_claim_audit"] = claim_audit
        payload["evidence_provenance_summary"] = summarize_evidence_provenance(evidence_list)
        payload["narrative_balance_summary"] = narrative_balance_summary
        payload["watchability_summary"] = watchability_summary
        payload["llm_feedback"] = llm_feedback

        bd = calibrated["breakdown"]
        legal_score = round(min(9.5, (bd.get("legal_procedural_precision", 0.0) / 1.5) * 9.0), 1) if (claims_ok and legal_ok) else 4.2
        retention_score = round(min(9.5, (bd.get("structure_pacing_and_tts", 0.0) / 2.0) * 8.8), 1) if (duration_ok and hook_ok and pattern_ok) else 4.5
        market_lang_score = round(min(9.5, (bd.get("language_and_market_fit", 0.0) / 1.5) * 9.0), 1) if (language_ok and entity_fit_ok) else 3.8
        topic_score = round(min(9.5, (bd.get("evidence_provenance_quality", 0.0) / 2.5) * 8.8), 1) if topic_specificity_ok else 3.8
        claim_cov_score = round(min(9.5, (bd.get("claim_coverage_alignment", 0.0) / 2.5) * 9.0), 1) if claim_coverage_ok else 3.8

        payload["verdicts"] = [
            {
                "critic_id": "Legal-Compliance-Gate",
                "role": "Legal & Provenance Verification",
                "score": legal_score,
                "verdict": "pass" if (claims_ok and legal_ok) else "fail",
                "feedback": ["All factual lines anchored with provenance-matched procedural qualifiers."]
                if (claims_ok and legal_ok)
                else ["Unanchored claims, missing procedural attribution, or unverified elevation detected."],
            },
            {
                "critic_id": "Retention-Pacing-Gate",
                "role": "TTS Pacing & Docudrama Structure",
                "score": retention_score,
                "verdict": "pass" if (duration_ok and hook_ok and pattern_ok and not has_explainer_filler) else "fail",
                "feedback": [f"TTS-normalized pacing verified ({measured_dur:.1f}s, {measured_units} {unit_type})."]
                if (duration_ok and hook_ok and pattern_ok and not has_explainer_filler)
                else ["TTS duration drift, oversized hook, pattern gap, or explainer filler detected."],
            },
            {
                "critic_id": "Market-Language-Gate",
                "role": "Target Market Script & Institutional Purity",
                "score": market_lang_score,
                "verdict": "pass" if (language_ok and entity_fit_ok) else "fail",
                "feedback": [f"Target script purity and institutional fit verified for {market}."]
                if (language_ok and entity_fit_ok)
                else (lang_issues + entity_fit_issues)[:3],
            },
            {
                "critic_id": "Topic-Specificity-Gate",
                "role": "Forensic Grounding & Topic Anchoring",
                "score": topic_score,
                "verdict": "pass" if topic_specificity_ok else "fail",
                "feedback": ["Concrete ledger entities, metrics, and dates verified in script."]
                if topic_specificity_ok
                else ["Script lacks required grounded entities or quantitative metrics from evidence ledger."],
            },
            {
                "critic_id": "Claim-Coverage-Gate",
                "role": "Causal Alignment & Proportional Claim Coverage",
                "score": claim_cov_score,
                "verdict": "pass" if claim_coverage_ok else "fail",
                "feedback": [
                    f"Substantive coverage {claim_audit['coverage_ratio']:.0%}; primary catalysts & alignment verified."
                ]
                if claim_coverage_ok
                else ["Insufficient claim coverage, missing primary catalyst/mechanism, or polarity mismatch."],
            },
            {
                "critic_id": "Narrative-Visualizability-Gate",
                "role": "Anti-Textbook Narrative Arc & Visualizability",
                "score": 8.8 if (narrative_balance_ok and audit_speak_ok and stage_dir_ok and spoken_redundancy_ok) else 4.2,
                "verdict": "pass" if (narrative_balance_ok and audit_speak_ok and stage_dir_ok and spoken_redundancy_ok) else "fail",
                "feedback": [
                    f"Case-driven narrative verified (statute_ratio={narrative_balance_summary['statute_ratio']:.0%}, zero audit/stage leaks)."
                ]
                if (narrative_balance_ok and audit_speak_ok and stage_dir_ok and spoken_redundancy_ok)
                else (narrative_balance_issues + audit_speak_issues + stage_dir_issues + within_red_issues)[:3],
            },
            {
                "critic_id": "Hook-Watchability-Gate",
                "role": "CTR Hook, Attribution Rhythm & Subscriber Close",
                "score": float(watchability_summary.get("watchability_score", 8.5)),
                "verdict": "pass" if watchability_ok else "fail",
                "feedback": [
                    f"Hook outlet leads={watchability_summary.get('hook_outlet_lead_count', 0)}, "
                    f"max consecutive unverified={watchability_summary.get('max_consecutive_unverified', 0)}, "
                    f"sub close={watchability_summary.get('b5_has_sub_or_series_close', False)}."
                ]
                if watchability_ok
                else watchability_issues[:3],
            },
        ]
        payload["score_arithmetic"] = {
            "rubric_sum": raw_rubric_sum,
            "deterministic_fallback_score": rubric_score,
            "llm_raw_score": llm_score,
            "sub_critic_mean": round(sum(float(v["score"]) for v in payload["verdicts"]) / max(1, len(payload["verdicts"])), 2),
            "capped_by_rubric": bool(llm_score is not None and float(llm_score) > raw_rubric_sum),
            "rubric_weights": {
                "evidence_provenance_quality": 0.25,
                "claim_coverage_alignment": 0.25,
                "legal_procedural_precision": 0.15,
                "language_and_market_fit": 0.15,
                "structure_pacing_and_tts": 0.20,
            },
        }

    # Non-story preset calibrated dry-run path
    elif ctx.dry_run or not scenes:
        scene_count = len(scenes)
        avg_words = round(sum(len(str(s.get("narration", "")).split()) for s in scenes) / max(1, scene_count), 1)
        calib_score = round(min(8.4, 5.5 + (0.4 * min(scene_count, 5)) + (0.9 if avg_words >= 8 else 0.2)), 2)
        decision = CouncilDecision(
            round_number=1,
            max_rounds=ctx.config.limits.critic_max_rounds,
            verdict="pass" if scene_count > 0 else "revise",
            aggregate_score=calib_score if scene_count > 0 else 4.0,
            verdicts=[
                CriticVerdict(
                    critic_id="Calibrated-DryRun-Audit",
                    role="Structural Dry-Run Gate",
                    score=calib_score if scene_count > 0 else 4.0,
                    verdict="pass" if scene_count > 0 else "revise",
                    feedback=[f"Dry-run calibration across {scene_count} scenes (avg {avg_words} words/scene)."],
                ),
            ],
            revision_directives=[] if scene_count > 0 else ["No scenes supplied to S04 critic."],
        )
        payload = decision.model_dump()
        payload["score_source"] = "dry_run_calibrated"
    else:
        # Live non-story preset path: fail-closed on exception instead of fake approval
        try:
            from app.services.vox_critic_council import run_dual_critic_review

            brief_scenes = [
                {
                    "scene_id": s.get("scene_id"),
                    "sentence": s.get("narration"),
                    "headline": s.get("headline"),
                    "visual_metaphor": s.get("visual_metaphor"),
                }
                for s in scenes
            ]
            review_res = run_dual_critic_review(brief_scenes, max_rounds=ctx.config.limits.critic_max_rounds)
            verdict_val = "pass" if review_res.get("verdict") == "PASS" else "revise"
            score_val = float(review_res["score"]) if review_res.get("score") is not None else 0.0
            decision = CouncilDecision(
                round_number=1,
                max_rounds=ctx.config.limits.critic_max_rounds,
                verdict=verdict_val,
                aggregate_score=score_val,
                verdicts=[
                    CriticVerdict(
                        critic_id="Critic-Council",
                        role="Audit Reviewer",
                        score=score_val,
                        verdict=verdict_val,
                        feedback=review_res.get("feedback", []),
                    )
                ],
                revision_directives=review_res.get("feedback", []),
            )
            score_src = "llm_critic"
        except Exception as exc:
            logger.error(f"[S04_CRITIC] Non-story dual critic council failed: {exc}")
            decision = CouncilDecision(
                round_number=1,
                max_rounds=ctx.config.limits.critic_max_rounds,
                verdict="revise",
                aggregate_score=0.0,
                verdicts=[],
                revision_directives=[f"Dual critic service error (fail-closed): {exc}"],
            )
            score_src = "critic_error"
        payload = decision.model_dump()
        payload["score_source"] = score_src

    prov = Provenance(
        generator="stages.s04_critic_script",
        model_name=llm_telemetry.get("model_name"),
        cost_usd=float(llm_telemetry.get("cost_usd", 0.0) or 0.0),
        total_tokens=int(llm_telemetry.get("total_tokens", 0) or 0),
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

    fb_path = ctx.paths.root / "s04_critic_feedback.json"
    if is_story and (not all_gates_pass or critic_payload.verdict in ("fail", "revise")) and violations:
        try:
            prior_draft = {
                "model_name": str(getattr(getattr(s3_art, "provenance", None), "model_name", "") or ""),
                "title": str(s3_art.payload.get("title", "") or ""),
                "beats": [
                    {
                        "beat_id": b.get("beat_id", ""),
                        "lines": [
                            {
                                "line_id": ln.get("line_id", ""),
                                "text": ln.get("text", ""),
                                "claim_ids": list(ln.get("claim_ids") or []),
                                "visual_hook": ln.get("visual_hook", "stamp"),
                            }
                            for ln in (b.get("lines") or [])
                            if isinstance(ln, dict)
                        ],
                    }
                    for b in (beats or [])
                    if isinstance(b, dict)
                ],
            }
            fb_path.write_text(
                json.dumps(
                    {"violations": violations[:20], "feedback": llm_feedback[:8], "prior_draft": prior_draft},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
        except OSError as _fb_werr:
            logger.debug(f"[S04_CRITIC] Could not write feedback file: {_fb_werr}")
    elif is_story and all_gates_pass and critic_payload.verdict == "pass":
        fb_path.unlink(missing_ok=True)

    if is_story and not all_gates_pass:
        from core.gates import GateError

        raise GateError(
            STAGE,
            f"Stage S04 Script Critic rejected script with {len(violations)} violation(s). Verdict='{critic_payload.verdict}'",
            details={"violations": violations, "gates": critic_payload.gates.model_dump()},
        )

    return artifact
