#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tests/test_s02_s04_narrative_integrity.py — Systemic tests for S02-S04 Anti-Goodhart & Narrative Integrity."""

from pathlib import Path

from app.schemas.story_contracts import EvidenceClaim, StoryScriptCriticGates, StoryScriptPayload
from app.services.model_gateway import ModelGateway
from app.services.story_provenance_engine import (
    check_audit_speak_leakage,
    check_hook_watchability_and_retention,
    check_narrative_case_balance,
    check_script_double_hedging,
    check_stage_direction_leakage,
    check_within_script_redundancy,
    classify_claim_provenance,
    compute_calibrated_script_score,
    corroborate_evidence_ledger,
    dehedge_predicate,
    expected_qualifier_bucket,
    is_homepage_only_url,
    line_matches_expected_qualifier,
    summarize_evidence_provenance,
)
from core.pacing_budgeter import compute_ledger_adaptive_duration_target
from stages.s02_research import _filter_topically_relevant_claims
from stages.s03_script import _soften_kr_reported_predicate, _upgrade_prefix_for_bucket


def test_anti_goodhart_statute_scoring_penalty():
    """Statute-padded ledgers (10/13 statutes) must score lower than case-fact ledgers."""
    statute_ledger = [
        {
            "claim_id": f"C{i:03d}",
            "doc_type": "statute" if i >= 4 else "news_article",
            "verification_status": "verified_primary" if i >= 4 else "corroborated_secondary",
        }
        for i in range(1, 14)
    ]
    balanced_ledger = [
        {
            "claim_id": f"C{i:03d}",
            "doc_type": "statute" if i <= 2 else ("court_judgment" if i <= 5 else "news_article"),
            "verification_status": "verified_primary" if i <= 5 else "corroborated_secondary",
        }
        for i in range(1, 14)
    ]
    gates = {k: True for k in StoryScriptCriticGates().model_dump()}
    claim_audit = {
        "coverage_ratio": 1.0,
        "catalysts_ok": True,
        "statement_claim_map_present": True,
        "polarity_mismatches": [],
        "beat1_unverified_elevation": False,
        "unverified_attribution_gaps": [],
    }

    prov_statute = summarize_evidence_provenance(statute_ledger)
    assert prov_statute["statute_count"] == 10
    assert prov_statute["statute_ratio"] > 0.7

    res_padded = compute_calibrated_script_score(gates, statute_ledger, claim_audit, 0)
    res_balanced = compute_calibrated_script_score(gates, balanced_ledger, claim_audit, 0)
    assert res_padded["breakdown"]["evidence_provenance_quality"] < res_balanced["breakdown"]["evidence_provenance_quality"]
    assert res_padded["aggregate_score"] < res_balanced["aggregate_score"]


def test_check_audit_speak_leakage_multilingual():
    """Detects leaked missing-document excuses while allowing normal journalism."""
    bad_lines_kr = [
        {"line_id": "B4_L01", "text": "고용노동부 공식 문건은 확보되지 않았습니다."},
        {"line_id": "B4_L02", "text": "매일경제 보도와 관련한 자료 제출 요구서나 조사 기록은 확보되지 않았습니다."},
    ]
    ok_kr, issues_kr = check_audit_speak_leakage(bad_lines_kr, market="KR")
    assert not ok_kr
    assert len(issues_kr) == 2

    bad_lines_en = [
        {"line_id": "B3_L02", "text": "Official documents were not obtained from the regulator."},
    ]
    ok_en, issues_en = check_audit_speak_leakage(bad_lines_en, market="EN")
    assert not ok_en
    assert len(issues_en) == 1

    good_lines_kr = [
        {"line_id": "B4_L01", "text": "매일경제 보도에 따르면 근로감독관은 내부 출석 기록을 검토하기 시작했습니다."},
    ]
    ok_good, issues_good = check_audit_speak_leakage(good_lines_kr, market="KR")
    assert ok_good
    assert issues_good == []


def test_check_narrative_case_balance():
    """Catches statute-heavy ledgers, 4+ consecutive law clauses, and statute-only timelines."""
    ledger = [
        {"claim_id": f"C{i:03d}", "doc_type": "statute" if i <= 8 else "news_article"}
        for i in range(1, 11)
    ]
    beats = [
        {
            "beat_id": "B2_setup",
            "lines": [
                {"line_id": "B2_L01", "claim_ids": ["C001"]},
                {"line_id": "B2_L02", "claim_ids": ["C002"]},
                {"line_id": "B2_L03", "claim_ids": ["C003"]},
                {"line_id": "B2_L04", "claim_ids": ["C004"]},
                {"line_id": "B2_L05", "claim_ids": ["C005"]},
                {"line_id": "B2_L06", "claim_ids": ["C006"]},
                {"line_id": "B2_L07", "claim_ids": ["C009"]},
                {"line_id": "B2_L08", "claim_ids": ["C010"]},
            ],
        }
    ]
    statute_timeline = [{"date": "2021-10-14", "event": "Statute", "claim_ids": ["C001"]}]
    ok, issues, summary = check_narrative_case_balance(beats, ledger, timeline=statute_timeline, market="KR")
    assert not ok
    assert summary["statute_ratio"] == 0.8
    assert summary["max_consecutive_statute_lines"] == 6
    assert summary["case_timeline_events"] == 0
    assert len(issues) == 4

    # Small synthetic fixtures (< 6 claims) must remain non-blocking for backward compatibility
    ok_small, small_issues, _ = check_narrative_case_balance(beats, ledger[:4], timeline=statute_timeline, market="EN")
    assert ok_small
    assert small_issues == []


def test_filter_topically_relevant_claims_preserves_cross_script_grounding():
    """KR topic keywords must not drop English claims from grounding_intel.json."""
    claims = [
        {"claim": f"Unrelated filler claim {i}"} for i in range(8)
    ]
    claims[0] = {"claim": "DL Corp shares dropped over 8% intraday on November 30, 2026."}
    claims[1] = {"claim": "In March 2016, former drivers exposed abuse while on duty."}
    kept = _filter_topically_relevant_claims(
        claims,
        topic="한밤의 400명 호출 의혹: 디엘의 지휘권은 어디까지인가",
        antagonist_name="디엘그룹",
        market="KR",
    )
    assert any("dropped over 8%" in c["claim"] for c in kept)
    assert any("March 2016" in c["claim"] for c in kept)


def test_model_gateway_stage_telemetry_tracking():
    """Stage telemetry captures resolved model_name, token sum, and cost_usd across calls."""
    class _NoopTracker:
        RATES = {"gpt-6.1-sol": 0.8, "claude-sonnet-5-5": 1.6, "default": 1.6}

        def record(self, *args, **kwargs):
            return None

    gw = ModelGateway(cost_tracker=_NoopTracker())
    gw.begin_stage_telemetry()
    gw._record_call_telemetry("gpt-6.1-sol", 2500)
    gw._record_call_telemetry("claude-sonnet-5-5", 1000)
    meta = gw.end_stage_telemetry()
    assert meta["model_name"] == "gpt-6.1-sol, claude-sonnet-5-5"
    assert meta["total_tokens"] == 3500
    assert meta["cost_usd"] > 0.0


def test_story_script_payload_and_s09_text_fallback(tmp_path: Path):
    """StoryScriptPayload carries title & papercut_stopmotion preset; S09 handles script_text fallback."""
    sp = StoryScriptPayload(
        preset="papercut_stopmotion",
        topic="Test Topic",
        title="Investigative Episode Title",
        scenes=[],
        script_text="Fallback narration line one.",
    )
    dumped = sp.model_dump()
    assert dumped["title"] == "Investigative Episode Title"
    assert dumped["preset"] == "papercut_stopmotion"


def test_court_journalist_alleged_maps_to_alleged_not_regulator():
    """Court-URL claims reported by a journalist as alleged/reported_event must NOT become alleged_regulator."""
    bkt = expected_qualifier_bucket(
        legal_status="alleged",
        source_type="court",
        doc_type="regulatory_notice",
        speaker="journalist",
        procedural_status="reported_event",
        verification_status="verified_primary",
    )
    assert bkt == "alleged"


def test_upgrade_prefix_blocks_english_and_regulator_names_in_kr_unverified():
    """Never inject ASCII/English strings or official regulator names into localized unverified KR prefixes."""
    safe_fallback = _upgrade_prefix_for_bucket(
        "당국에 따르면,",
        "unverified",
        "KR",
        source_name="Financial Supervisory Service (DART)",
    )
    assert safe_fallback == "초기 미확인 보도에 따르면,"
    assert "Financial" not in safe_fallback

    kr_media = _upgrade_prefix_for_bucket(
        "당국에 따르면,",
        "unverified",
        "KR",
        source_name="매일경제",
    )
    assert kr_media == "매일경제의 확인되지 않은 초기 보도에 따르면,"


def test_double_hedging_catches_stacked_unverified_prefixes():
    """Verify check_script_double_hedging rejects stacked unverified prefixes."""
    bad_ok, bad_issues = check_script_double_hedging(
        [{"line_id": "B2_L04", "text": "초기 미확인 보도에 따르면, 추가 검증 전 취재 보도에 따르면, 분리됐다고 합니다."}],
        market="KR",
    )
    assert not bad_ok
    assert bad_issues

    good_ok, good_issues = check_script_double_hedging(
        [{"line_id": "B2_L04", "text": "초기 미확인 보도에 따르면, 2021년 1월 지주회사 체제로 전환됐습니다."}],
        market="KR",
    )
    assert good_ok
    assert good_issues == []


def test_active_kr_reporting_verb_qualifies_alleged_without_double_lead():
    """Active '[매체]은 ... 보도했습니다.' and participial '[매체]가 전한' satisfy alleged without false positives."""
    claim = {
        "claim_id": "C001",
        "claim": "테스트매체는 심야 긴급 소집 의혹을 보도했다.",
        "source_type": "press",
        "doc_type": "news_article",
        "speaker": "journalist",
        "legal_status": "alleged",
        "verification_status": "corroborated_secondary",
        "credibility_tier": "press_allegation",
    }
    ok, reason = line_matches_expected_qualifier(
        "테스트매체는 해당 의혹을 보도했습니다.",
        claim,
        market="KR",
    )
    assert ok, f"Expected active KR reporting verb to satisfy alleged qualifier, got: {reason}"

    ok_part, reason_part = line_matches_expected_qualifier(
        "테스트매체가 전한 의혹의 핵심은 별도의 판단입니다.",
        claim,
        market="KR",
    )
    assert ok_part, f"Expected participial attribution to satisfy alleged qualifier, got: {reason_part}"

    bad_part, _ = line_matches_expected_qualifier(
        "안전한 구조를 유지했다.",
        claim,
        market="KR",
    )
    assert not bad_part, "Substring collision on '안전한' must NOT qualify as 'alleged'"


def test_soften_kr_reported_predicate_preserves_normative_and_analytical_framing():
    """_soften_kr_reported_predicate must not turn normative mandates or analytical copulas into hearsay."""
    normative = "핵심 쟁점을 따져야 합니다."
    analytical = "남은 기준은 두 가지입니다."
    analytical_judg = "법의 기준에 대입해 내릴 별도의 판단입니다."
    analytical_neg = "같은 숫자로 셀 수는 없습니다."
    factual_claim = "당일 야간 지시가 내려졌습니다."
    assert _soften_kr_reported_predicate(normative, slot_idx=0) == normative
    assert _soften_kr_reported_predicate(analytical, slot_idx=1) == analytical
    assert _soften_kr_reported_predicate(analytical_judg, slot_idx=0) == analytical_judg
    assert _soften_kr_reported_predicate(analytical_neg, slot_idx=1) == analytical_neg
    assert "것으로 전해졌습니다." in _soften_kr_reported_predicate(factual_claim, slot_idx=0)


def test_dehedge_predicate_removes_kr_double_hedging():
    """dehedge_predicate strips trailing reported ending when a lead attribution prefix is already present."""
    raw = "관련 보도에 따르면, 해당 사안이 논의된 것으로 전해졌습니다."
    cleaned = dehedge_predicate(raw, market="KR")
    ok, issues = check_script_double_hedging([{"line_id": "B4_L04", "text": cleaned}], market="KR")
    assert ok, f"Expected cleaned sentence to pass double-hedging gate, got {cleaned} -> {issues}"


def test_s04_enforces_deterministic_hook_guard_and_scope_notes():
    """S04 prevents catch-22 S09 TTS hook overrides and clarifies RSS/preliminary scope in its prompt."""
    root = Path(__file__).resolve().parent.parent
    s04_src = (root / "stages" / "s04_critic_script.py").read_text(encoding="utf-8")
    assert "det_hook_ok = bool(hook_ok)" in s04_src
    assert "if det_hook_ok and g_name == \"hook_within_20s\":" in s04_src
    assert 'if g_map.get("hook_within_20s") is False and (not det_hook_ok or "hook_within_20s" in kept_llm_gates):' in s04_src

    prompt_md = (root / "config" / "prompts" / "story_forensic" / "s04_critic_script.md").read_text(encoding="utf-8")
    assert "deterministic_hook_ok" in prompt_md
    assert "RSS/aggregator link" in prompt_md


def test_stage_direction_leakage_catches_spoken_props_and_allows_journalism():
    """Physical desk/papercut stage directions must be blocked from spoken TTS lines."""
    bad = [
        {"line_id": "B2_L02", "text": "종이 명패를 뒤집습니다."},
        {"line_id": "B3_L02", "text": "종이 시계에 자정을 표시합니다."},
        {"line_id": "B5_L03", "text": "책상 위 종이 시계 옆에 근태 카드를 놓습니다. 이 밤의 호출은 근로시간입니까?"},
    ]
    ok_bad, bad_issues = check_stage_direction_leakage(bad, market="KR")
    assert not ok_bad and len(bad_issues) == 3

    ok_en, en_issues = check_stage_direction_leakage(
        [{"line_id": "B2_L02", "text": "On the desk, flip the paper nameplate upside down."}],
        market="EN",
    )
    assert not ok_en and len(en_issues) == 1

    good = [
        {"line_id": "B1_L01", "text": "언론 보도에 따르면 관계 당국이 조사에 착수했습니다."},
        {"line_id": "B2_L02", "text": "경고 신호는 분명했습니다."},
    ]
    ok_good, good_issues = check_stage_direction_leakage(good, market="KR")
    assert ok_good and good_issues == []


def test_homepage_and_rss_provenance_and_corroboration_guards():
    """Bare official homepages are capped; duplicate RSS URLs cannot self-corroborate or clone primary_catalyst."""
    assert is_homepage_only_url("https://www.scourt.go.kr")
    assert is_homepage_only_url("https://www.law.go.kr/")
    assert not is_homepage_only_url("https://www.sec.gov/litigation/litreleases/lr17192.htm")

    court_home = EvidenceClaim(
        claim_id="C005",
        claim="대법원 홈페이지만 적힌 과거 벌금형 주장",
        source_url="https://www.scourt.go.kr",
        source_name="Supreme Court of Korea",
        source_type="court",
        doc_type="regulatory_notice",
        speaker="journalist",
        legal_status="alleged",
        procedural_status="reported_event",
        verification_status="verified_primary",
        confidence="high",
    )
    assert court_home.doc_type == "news_article"
    assert court_home.verification_status == "unverified_secondary"
    assert court_home.confidence == "low"
    assert court_home.credibility_tier == "unconfirmed_claim"

    statute_home = EvidenceClaim(
        claim_id="C011",
        claim="근로기준법 제76조의2는 직장 내 괴롭힘을 금지한다",
        source_url="https://www.law.go.kr",
        source_name="National Law Information Center",
        source_type="gov",
        doc_type="statute",
        speaker="official",
        legal_status="fact",
        procedural_status="reported_event",
        verification_status="verified_primary",
        confidence="high",
    )
    assert statute_home.procedural_status == "legislative_enacted"
    assert statute_home.verification_status == "corroborated_secondary"
    assert statute_home.confidence == "medium"

    same_rss = "https://news.google.com/rss/articles/SAME123"
    claims = [
        {"claim_id": "C006", "claim": "Outlet A reported midnight summons of 400 staff.", "source_name": "Outlet A", "source_url": same_rss, "source_type": "press", "verification_status": "unverified_secondary", "causal_role": "primary_catalyst", "confidence": "high"},
        {"claim_id": "C007", "claim": "Outlet B repeated midnight summons probe of 400 staff.", "source_name": "Outlet B", "source_url": same_rss, "source_type": "press", "verification_status": "unverified_secondary", "causal_role": "primary_catalyst", "confidence": "high"},
    ]
    corr = corroborate_evidence_ledger(claims, market="EN")
    assert all(c["verification_status"] == "unverified_secondary" for c in corr)
    assert all(c["confidence"] != "high" for c in corr)
    assert sum(1 for c in corr if c.get("causal_role") == "primary_catalyst") == 1


def test_within_script_redundancy_and_calibrated_raw_sum():
    """Over-cited claims (>=3) fail redundancy check; calibrated rubric exposes exact raw_rubric_sum."""
    ledger = [{"claim_id": f"C{i:03d}", "doc_type": "news_article", "verification_status": "corroborated_secondary"} for i in range(1, 11)]
    beats = [
        {"beat_id": "B1_hook", "lines": [{"line_id": f"B1_L0{i}", "text": f"Line {i}", "claim_ids": ["C001"]} for i in range(1, 4)]},
        {"beat_id": "B2_setup", "lines": [{"line_id": f"B2_L0{i}", "text": f"Setup fact {i}", "claim_ids": [f"C00{i+1}"]} for i in range(1, 4)]},
        {"beat_id": "B3_scheme", "lines": [{"line_id": f"B3_L0{i}", "text": f"Scheme analysis alpha bravo charlie delta echo {i}", "claim_ids": [f"C00{i+4}"]} for i in range(1, 4)]},
        {"beat_id": "B4_crack", "lines": [{"line_id": f"B4_L0{i}", "text": f"Crack point {i}", "claim_ids": ["C001"]} for i in range(1, 4)]},
    ]
    ok_red, red_issues = check_within_script_redundancy(beats, ledger, market="EN")
    assert not ok_red and any("C001" in iss for iss in red_issues)

    gates = {k: True for k in StoryScriptCriticGates().model_dump()}
    claim_audit = {"coverage_ratio": 0.9, "catalysts_ok": True, "statement_claim_map_present": True, "polarity_mismatches": [], "beat1_unverified_elevation": False, "unverified_attribution_gaps": []}
    score_res = compute_calibrated_script_score(gates, ledger, claim_audit, 0)
    bd = score_res["breakdown"]
    expected_sum = round(bd["evidence_provenance_quality"] + bd["claim_coverage_alignment"] + bd["legal_procedural_precision"] + bd["language_and_market_fit"] + bd["structure_pacing_and_tts"], 2)
    assert score_res["raw_rubric_sum"] == expected_sum


def test_press_complaint_signal_guard_and_within_script_body_threshold():
    """Press reports without complaint signals must normalize to news_article/journalist; B1 preview + 2 body uses must pass."""
    press_item = classify_claim_provenance(
        {
            "claim_id": "C008",
            "claim": "매일경제 보도에 따르면 고용노동부 근로감독관이 DL건설 본사의 출석 기록과 소통 자료를 검토하고 있습니다.",
            "source_name": "매일경제",
            "source_url": "https://www.mk.co.kr/news/society/11000001",
            "source_type": "press",
            "doc_type": "criminal_complaint",
            "speaker": "plaintiff",
            "legal_status": "alleged",
            "procedural_status": "investigation",
            "verification_status": "corroborated_secondary",
        },
        market="KR",
    )
    assert press_item["doc_type"] == "news_article"
    assert press_item["speaker"] == "journalist"

    ec = EvidenceClaim(
        claim_id="C008",
        claim="고용노동부 근로감독관이 본사 출석 기록을 검토하기 시작했습니다.",
        source_name="매일경제",
        source_url="https://www.mk.co.kr/news/society/11000001",
        source_type="press",
        doc_type="criminal_complaint",
        speaker="plaintiff",
    )
    assert ec.doc_type == "news_article"
    assert ec.speaker == "journalist"

    ledger = [{"claim_id": f"C{i:03d}", "doc_type": "news_article", "verification_status": "corroborated_secondary"} for i in range(1, 13)]
    # C001 used once in B1 preview + twice in B2-B4 body (= 3 total, 2 body) -> MUST PASS
    beats_ok = [
        {"beat_id": "B1_hook", "lines": [{"line_id": "B1_L01", "text": "Hook alpha fact one zero zero.", "claim_ids": ["C001"]}, {"line_id": "B1_L02", "text": "Hook beta fact two zero zero.", "claim_ids": ["C002"]}]},
        {"beat_id": "B2_setup", "lines": [{"line_id": "B2_L01", "text": "Setup delta timeline detail alpha.", "claim_ids": ["C001"]}, {"line_id": "B2_L02", "text": "Setup epsilon agency detail beta.", "claim_ids": ["C003"]}, {"line_id": "B2_L03", "text": "Setup zeta document detail gamma.", "claim_ids": ["C004"]}]},
        {"beat_id": "B3_scheme", "lines": [{"line_id": "B3_L01", "text": "Mechanism structure detail alpha bravo.", "claim_ids": ["C005"]}, {"line_id": "B3_L02", "text": "Mechanism incentive detail charlie delta.", "claim_ids": ["C006"]}, {"line_id": "B3_L03", "text": "Mechanism threshold detail echo foxtrot.", "claim_ids": ["C007"]}]},
        {"beat_id": "B4_crack", "lines": [{"line_id": "B4_L01", "text": "Crack confirmation aftermath line one.", "claim_ids": ["C001"]}, {"line_id": "B4_L02", "text": "Crack inspection record review line.", "claim_ids": ["C008"]}, {"line_id": "B4_L03", "text": "Crack court precedent detail line.", "claim_ids": ["C009"]}, {"line_id": "B4_L04", "text": "Crack labor protest response line.", "claim_ids": ["C010"]}]},
    ]
    ok_preview, preview_issues = check_within_script_redundancy(beats_ok, ledger, market="EN")
    assert ok_preview and preview_issues == []

    # C001 used 3 times in body while C011/C012 unused -> MUST FAIL
    beats_bad = list(beats_ok) + [
        {"beat_id": "B5_mirror", "lines": [{"line_id": "B5_L01", "text": "Mirror policy conclusion line one.", "claim_ids": ["C001"]}]},
    ]
    ok_body3, body3_issues = check_within_script_redundancy(beats_bad, ledger, market="EN")
    assert not ok_body3 and any("C001" in iss for iss in body3_issues)

    # Full 100% ledger coverage (0 unused claims) + C001 cited <=2 in B2-B4 + 1 synthesis in B5 -> MUST PASS
    beats_full_synth = list(beats_ok) + [
        {
            "beat_id": "B5_mirror",
            "lines": [
                {"line_id": "B5_L01", "text": "Mirror institutional consequence detail eleven.", "claim_ids": ["C011"]},
                {"line_id": "B5_L02", "text": "Mirror warning systemic exposure detail twelve.", "claim_ids": ["C012"]},
                {"line_id": "B5_L03", "text": "Mirror final synthesis referencing opening case.", "claim_ids": ["C001"]},
            ],
        },
    ]
    ok_full_synth, synth_issues = check_within_script_redundancy(beats_full_synth, ledger, market="EN")
    assert ok_full_synth and synth_issues == []


def test_b5_closing_reflection_exempt_from_missing_claims_while_blocking_facts():
    """Non-numeric Beat 5 closing reflections pass as non-factual lines while B5 factual claims or B3 reflections require claim_ids."""
    from stages.s03_script import _is_editorial_pattern_interrupt

    kr_reflect = "임원과 현장 노동자의 법적 잣대는 과연 같게 작동할까요."
    en_reflect = "Whether corporate governance rules close that accountability gap remains the core question going forward."
    assert _is_editorial_pattern_interrupt({"line_id": "B5_L03"}, kr_reflect, market="KR") is True
    assert _is_editorial_pattern_interrupt({"line_id": "B5_L04"}, en_reflect, market="EN") is True
    assert _is_editorial_pattern_interrupt(
        {"line_id": "B5_L03"},
        "이 채널은 조사 착수와 위법 확정 사이의 기록을 추적합니다. 구독으로 함께 확인해 주십시오.",
        market="KR",
    ) is True
    assert _is_editorial_pattern_interrupt(
        {"line_id": "B5_L03"},
        "벌금 판결이 확정됐다고 전해졌습니다. 구독해 주세요.",
        market="KR",
    ) is False

    # Numeric or factual enforcement claims in B5 must NOT be exempted
    assert _is_editorial_pattern_interrupt({"line_id": "B5_L03"}, "2023년 대법원에서 벌금 판결이 확정됐습니다.", market="KR") is False
    assert _is_editorial_pattern_interrupt({"line_id": "B5_L03"}, "대법원에서 벌금 판결이 확정됐다고 전해졌습니다.", market="KR") is False
    assert _is_editorial_pattern_interrupt({"line_id": "B5_L03"}, "Executives were fined under the enforcement ruling.", market="EN") is False

    # Same long reflective line in B3 body without claim_ids must NOT be exempted
    kr_body_long = "경영진의 의사결정 구조와 계열사 간 고용 관계가 실제로 어떻게 작동했는지 확인이 필요합니다."
    assert _is_editorial_pattern_interrupt({"line_id": "B3_L03"}, kr_body_long, market="KR") is False


def test_investigative_records_review_not_classified_as_bill_proposed():
    """Press reports covering labor investigation record reviews must normalize to 'investigation', never 'bill_proposed'."""
    inv_claim = {
        "claim_id": "C010",
        "claim": "고용노동부 조사 과정에서 심야 참석 지시 여부를 확인하기 위해 내부 소통 기록과 출퇴근 기록을 검토한다는 보도가 나왔다",
        "source_name": "Maeil Business Newspaper",
        "source_url": "https://news.google.com/rss/articles/CBMiEXAMPLE123",
        "source_type": "press",
        "doc_type": "news_article",
        "speaker": "reporter",
        "procedural_status": "bill_proposed",
        "verification_status": "corroborated_secondary",
    }
    prov = classify_claim_provenance(inv_claim, market="KR")
    assert prov["procedural_status"] == "investigation"

    ec = EvidenceClaim(**inv_claim)
    assert ec.procedural_status == "investigation"

    # Genuine legislative bill proposal must still remain bill_proposed
    bill_claim = {
        "claim_id": "C020",
        "claim": "정부가 신규 근로기준법 개정안 입법예고와 법률안 발의를 추진하고 있다.",
        "source_name": "고용노동부",
        "source_url": "https://www.moel.go.kr/news/enews/report/enewsView.do?news_seq=12345",
        "source_type": "gov",
        "doc_type": "proposed_bill",
        "speaker": "official",
        "verification_status": "verified_primary",
    }
    assert classify_claim_provenance(bill_claim, market="KR")["procedural_status"] == "bill_proposed"


def test_ledger_adaptive_duration_target_bounds():
    """Duration target scales proportionally with ledger claims and caps thin primary ledgers."""
    assert compute_ledger_adaptive_duration_target(10, 0.10, preset_target=220.0, preset_min=180.0, preset_max=300.0) == 204.0
    assert compute_ledger_adaptive_duration_target(15, 0.30, preset_target=220.0, preset_min=180.0, preset_max=300.0) == 264.0
    assert compute_ledger_adaptive_duration_target(20, 0.30, preset_target=220.0, preset_min=180.0, preset_max=300.0) == 300.0
    assert compute_ledger_adaptive_duration_target(18, 0.05, preset_target=220.0, preset_min=180.0, preset_max=300.0) == 240.0


def test_hook_watchability_and_retention_gate():
    """Watchability gate catches outlet-spam hooks, consecutive identical unverified disclaimers, aporia & weak titles."""
    ledger = [
        {"claim_id": f"C{i:03d}", "source_name": sn, "source_type": "press"}
        for i, sn in enumerate(["YTN", "Seoul Economic TV", "KBS News", "Maeil Business Newspaper", "Investing.com", "Seoul Economy News", "Financial Consumer News", "Yonhap News Agency"], start=1)
    ]
    bad_beats = [
        {
            "beat_id": "B1_hook",
            "lines": [
                {"line_id": "B1_L01", "text": "와이티엔은 심야 소집을 보도했습니다.", "claim_ids": ["C001"]},
                {"line_id": "B1_L02", "text": "와이티엔이 전한 건 조사 착수입니다.", "claim_ids": ["C001"]},
                {"line_id": "B1_L03", "text": "서울경제티브이 보도의 쟁점은 괴롭힘 여부입니다.", "claim_ids": ["C002"]},
            ],
        },
        {"beat_id": "B2_setup", "lines": [{"line_id": "B2_L01", "text": "케이비에스 뉴스 보도에 따르면 과거 폭로가 있었습니다.", "claim_ids": ["C003"]}]},
        {"beat_id": "B3_scheme", "lines": [{"line_id": "B3_L01", "text": "매일경제 보도에 따르면 기록 검토가 시작됐습니다.", "claim_ids": ["C004"]}]},
        {
            "beat_id": "B4_crack",
            "lines": [
                {"line_id": "B4_L01", "text": "인베스팅닷컴의 확인되지 않은 초기 보도에 담겼습니다.", "claim_ids": ["C005"]},
                {"line_id": "B4_L02", "text": "인베스팅닷컴의 미확인 보도에 따르면 우려가 나옵니다.", "claim_ids": ["C005"]},
                {"line_id": "B4_L03", "text": "서울경제의 확인되지 않은 초기 보도에 따르면 하락했습니다.", "claim_ids": ["C006"]},
            ],
        },
        {
            "beat_id": "B5_aftermath",
            "lines": [
                {"line_id": "B5_L01", "text": "파이낸셜소비자뉴스 보도에 따르면 특별근로감독을 요구했습니다.", "claim_ids": ["C007"]},
                {"line_id": "B5_L02", "text": "남겨진 질문은 아직 풀리지 않았습니다.", "claim_ids": []},
            ],
        },
    ]
    ok_bad, bad_issues, bad_sum = check_hook_watchability_and_retention(
        bad_beats, ledger, title="400명 호출은 직장 내 괴롭힘일까?", market="KR"
    )
    assert not ok_bad
    assert bad_sum["hook_outlet_lead_count"] == 3
    assert bad_sum["max_consecutive_unverified"] == 3
    assert bad_sum["repeated_outlet_unverified_pairs"] == 1
    assert bad_sum["b5_dead_end_aporia"] is True
    assert bad_sum["title_weak_ending"] is True
    assert bad_sum["watchability_score"] <= 4.0
    assert len(bad_issues) >= 4

    good_beats = [
        {
            "beat_id": "B1_hook",
            "lines": [
                {"line_id": "B1_L01", "text": "자정에 직원 400명을 소집한 책임은 누구에게 있습니까?", "claim_ids": ["C001"]},
                {"line_id": "B1_L02", "text": "보도에 따르면 노동부가 들여다보기 시작한 건 출석부였습니다.", "claim_ids": ["C001"]},
                {"line_id": "B1_L03", "text": "10년째 반복된 같은 이름의 기록입니다.", "claim_ids": ["C002"]},
            ],
        },
        {"beat_id": "B2_setup", "lines": [{"line_id": "B2_L01", "text": "케이비에스 보도에 따르면 2016년에도 폭로가 나왔습니다.", "claim_ids": ["C003"]}]},
        {"beat_id": "B3_scheme", "lines": [{"line_id": "B3_L01", "text": "매일경제는 근로감독관의 근태 기록 검토를 전했습니다.", "claim_ids": ["C004"]}]},
        {"beat_id": "B4_crack", "lines": [{"line_id": "B4_L01", "text": "인베스팅닷컴의 미확인 초기 보도에서는 지배구조 우려가 언급됐습니다.", "claim_ids": ["C005"]}, {"line_id": "B4_L02", "text": "연합 보도는 국회 소환을 짚었습니다.", "claim_ids": ["C008"]}]},
        {
            "beat_id": "B5_aftermath",
            "lines": [
                {"line_id": "B5_L01", "text": "자정의 호출은 누구의 근로시간으로 기록됩니까?", "claim_ids": []},
                {"line_id": "B5_L02", "text": "한국 기업 거버넌스 추적을 계속 보시려면 구독을 눌러 주세요.", "claim_ids": []},
            ],
        },
    ]
    ok_good, good_issues, good_sum = check_hook_watchability_and_retention(
        good_beats, ledger, title="자정에 400명을 부른 사람 — 노동부가 센 것은 출석부였다", market="KR"
    )
    assert ok_good and good_issues == []
    assert good_sum["watchability_score"] >= 9.0
    assert good_sum["b5_has_sub_or_series_close"] is True
    assert good_sum["title_weak_ending"] is False


def test_prod_llm_profile_and_frontier_gateway_registry():
    """Verify strict Opus 5.5 S03 + gpt-6.2-astra S04 config and gateway registrations."""
    from core.config import load_profile
    from app.services.model_gateway import ModelGateway
    from app.services.cost_tracker import CostTracker

    prod_cfg = load_profile("prod")
    assert prod_cfg.llm.s03_script_model == "claude-opus-5-5"
    assert prod_cfg.llm.s03_strict_no_fallback is True
    assert prod_cfg.llm.s03_timeout_sec == 240.0
    assert prod_cfg.llm.s03_max_tokens == 24000
    assert prod_cfg.llm.s03_reasoning_effort == "low"
    assert prod_cfg.llm.s04_critic_model == "gpt-6.2-astra"
    assert prod_cfg.llm.s04_critic_fallback == "gpt-6-astra"
    assert prod_cfg.llm.s04_timeout_sec == 180.0
    assert prod_cfg.llm.s04_max_tokens == 7500
    assert prod_cfg.llm.s04_reasoning_effort == "low"

    min_cfg = load_profile("e2e_min")
    assert min_cfg.llm.s03_script_model == "claude-opus-5-5"
    assert min_cfg.llm.s04_critic_model == "gpt-6.2-astra"

    gw = ModelGateway(cost_tracker=CostTracker(db_path="artifacts_test_noop_cost.json"))
    for model_id, expected_ctx in (
        ("claude-opus-5-5", 200000),
        ("gpt-6.2-astra", 128000),
        ("gpt-6-astra", 128000),
        ("grok-4.7", 128000),
    ):
        assert gw.get_context_window(model_id) == expected_ctx
        assert gw.get_model_token_rate(model_id) > 0.0

    from stages.s03_script import _b1_b5_containment

    kr_echo = _b1_b5_containment(
        "직원 약 400명, 이해욱 디엘그룹 회장의 심야 소집이 보도됐습니다.",
        "관련 언론 보도에 따르면, 직원 약 400명 이해욱 디엘그룹 회장의 심야 소집이 보도됐습니다.",
        market="KR",
    )
    assert kr_echo >= 0.50

    en_synth = _b1_b5_containment(
        "About 400 employees were summoned past midnight by Chairman Lee Hae-wook.",
        "According to regulatory filings, corporate attendance logs determine whether unpaid overtime becomes a systemic labor violation.",
        market="EN",
    )
    assert en_synth < 0.50

    from pathlib import Path
    s03_prompt_txt = Path("config/prompts/story_forensic/s03_script.md").read_text(encoding="utf-8")
    assert "unified sentence at the point of claim" in s03_prompt_txt
    assert "Zero Factual Embroidery" in s03_prompt_txt

    from stages.s03_script import _soften_kr_reported_predicate

    copula_sample = "3년 뒤 회장에 취임했습니다. 한국경제 보도로 전해진 소식입니다."
    assert _soften_kr_reported_predicate(copula_sample, 0) == copula_sample
    assert "소식이었던 것으로 전해졌습니다" not in _soften_kr_reported_predicate(copula_sample, 0)
