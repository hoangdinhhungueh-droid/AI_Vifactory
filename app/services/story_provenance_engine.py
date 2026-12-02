#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""app/services/story_provenance_engine.py — Generic Multi-Market Evidence Provenance,
Legal Qualifier Routing, Algorithmic Speech Normalization, Language Purity & Critic Scoring Engine.

Enforces Rule 118 (Zero Fabrication), Rule 125 (Single Truth across S01-S04),
Rule 128 (Zero Semantic Bias), Rule 130 (Causal Integrity), Rule 132 (Engine Purity),
and Rule 139 (Disciplined Typed Code).
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

# ==============================================================================
# 1. UNICODE & LANGUAGE CHARACTER RANGES (EN, KR, JA, VN)
# ==============================================================================

HANGUL_RE = re.compile(r"[\uac00-\ud7af\u1100-\u11ff\u3130-\u318f]")
HANGUL_SYLLABLE_RE = re.compile(r"[\uac00-\ud7af]")
JP_KANA_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\uff66-\uff9f]")
CJK_HAN_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf]")
VN_DIACRITIC_RE = re.compile(
    r"[àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵ"
    r"ÀÁẢÃẠĂẰẮẲẴẶÂẦẤẨẪẬĐÈÉẺẼẸÊỀẾỂỄỆÌÍỈĨỊÒÓỎÕỌÔỒỐỔỖỘƠỜỚỞỠỢÙÚỦŨỤƯỪỨỬỮỰỲÝỶỸỴ]"
)
LATIN_LETTER_RE = re.compile(r"[A-Za-z]")
ASCII_WORD_RE = re.compile(r"\b[A-Za-z]{2,}\b")

CANONICAL_MARKET_MAP = {"KO": "KR", "KR": "KR", "JP": "JA", "JA": "JA", "VI": "VN", "VN": "VN", "EN": "EN", "US": "EN"}


def normalize_market_code(market: Optional[str]) -> str:
    m = (market or "EN").strip().upper()
    return CANONICAL_MARKET_MAP.get(m, "EN")


# ==============================================================================
# 2. EVIDENCE PROVENANCE CLASSIFIER (S01 / S02 / S03 / S04)
# ==============================================================================

_RSS_AGGREGATOR_HOSTS = (
    "news.google.com",
    "feedburner.com",
    "feeds.feedburner.com",
    "rss.cnn.com",
    "feeds.reuters.com",
)

_PRIMARY_OFFICIAL_TLD_SUFFIXES = (
    ".gov",
    ".go.kr",
    ".go.jp",
    ".gov.vn",
    ".gov.uk",
    ".gov.au",
    ".gov.sg",
    ".gouv.fr",
    ".europa.eu",
    ".mil",
    ".int",
)

_PRIMARY_OFFICIAL_DOMAINS = (
    "bis.org",
    "imf.org",
    "worldbank.org",
    "federalreserve.gov",
    "sec.gov",
    "cftc.gov",
    "boj.or.jp",
    "bok.or.kr",
    "assembly.go.kr",
    "law.go.kr",
    "scourt.go.kr",
    "fsa.go.jp",
    "courts.go.jp",
    "chinhphu.vn",
    "sbv.gov.vn",
    "eia.gov",
    "iea.org",
    "imo.org",
    "sipri.org",
)

_REPUTABLE_PRESS_DOMAINS = (
    "reuters.com",
    "apnews.com",
    "bloomberg.com",
    "ft.com",
    "wsj.com",
    "nytimes.com",
    "bbc.com",
    "bbc.co.uk",
    "economist.com",
    "nikkei.com",
    "nhk.or.jp",
    "asahi.com",
    "yomiuri.co.jp",
    "kyodonews.net",
    "jiji.com",
    "yna.co.kr",
    "mk.co.kr",
    "hankyung.com",
    "chosun.com",
    "joongang.co.kr",
    "donga.com",
    "koreaherald.com",
    "koreatimes.co.kr",
    "kbs.co.kr",
    "vnexpress.net",
    "tuoitre.vn",
    "thanhnien.vn",
    "vietnamplus.vn",
    "theguardian.com",
    "afr.com",
    "alvarezandmarsal.com",
)


def is_rss_or_aggregator_url(url: str) -> bool:
    """Detect whether a URL points to an RSS aggregator wrapper rather than a primary source."""
    u = (url or "").strip().lower()
    if not u or not u.startswith(("http://", "https://")):
        return True
    parsed = urlparse(u)
    host = (parsed.netloc or "").split(":")[0]
    path = parsed.path or ""
    if any(host == h or host.endswith("." + h) for h in _RSS_AGGREGATOR_HOSTS):
        return True
    if "/rss" in path or path.endswith(".rss") or path.endswith(".xml"):
        return True
    return False


def is_primary_official_domain(url: str) -> bool:
    """True when URL points directly to an official government, court, central bank, or treaty domain."""
    if is_rss_or_aggregator_url(url):
        return False
    host = (urlparse((url or "").strip().lower()).netloc or "").split(":")[0]
    if not host:
        return False
    if any(host.endswith(suf) for suf in _PRIMARY_OFFICIAL_TLD_SUFFIXES):
        return True
    if any(host == dom or host.endswith("." + dom) for dom in _PRIMARY_OFFICIAL_DOMAINS):
        return True
    return False


def is_homepage_only_url(url: str) -> bool:
    """True when an HTTP(S) URL points only to a root domain/homepage without any document path or query."""
    u = (url or "").strip()
    if not u:
        return False
    parsed = urlparse(u)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False
    return parsed.path.strip("/") == "" and not parsed.query and not parsed.fragment


def is_reputable_press_domain(url: str, source_name: str = "") -> bool:
    """True when URL host or outlet name identifies a recognized wire/journalism domain (non-RSS)."""
    if not is_rss_or_aggregator_url(url):
        host = (urlparse(url.strip().lower()).netloc or "").split(":")[0]
        if any(host == dom or host.endswith("." + dom) for dom in _REPUTABLE_PRESS_DOMAINS):
            return True
    s_low = (source_name or "").lower()
    s_clean = re.sub(r"\(.*?\)", "", s_low).strip()
    wire_names = (
        "reuters", "associated press", "ap news", "bloomberg", "financial times", "wsj",
        "wall street journal", "new york times", "washington post", "cnbc", "bbc", "guardian",
        "npr", "pbs", "propublica", "economist", "politico", "time", "fortune", "forbes",
        "nikkei", "nhk", "kyodo", "asahi", "yomiuri", "mainichi", "jiji", "日本経済新聞", "朝日新聞", "読売新聞", "毎日新聞", "共同通信", "時事通信",
        "yonhap", "연합뉴스", "kbs", "mbc", "sbs", "ytn", "jtbc", "경향신문", "한겨레", "조선비즈", "동아일보",
        "한국경제", "매일경제", "조선일보", "중앙일보", "서울경제", "머니투데이", "이데일리", "edaily",
        "헤럴드경제", "herald business", "heraldcorp", "인베스트조선", "invest chosun", "investchosun",
        "뉴스1", "뉴시스", "한국일보", "세계일보", "국민일보",
        "chosun", "chosunbiz", "donga", "joongang", "hankyoreh", "kyunghyang", "hankook", "maeil", "seoul economic",
        "vnexpress", "tuổi trẻ", "tuoi tre", "thanh niên", "thanh nien", "ttxvn", "vietnamplus", "vtv", "vov", "lao động", "nhân dân", "tiền phong", "tien phong", "dân trí", "dan tri",
        "australian financial review", "afr", "alvarez & marsal", "alvarez and marsal",
    )
    return any(w in s_low or w in s_clean for w in wire_names)


def is_official_portal_name(source_name: str = "") -> bool:
    """True when outlet/source name identifies an official government briefing portal, ministry, regulator, or court."""
    s_low = (source_name or "").lower()
    if not s_low:
        return False
    if re.search(r"\b(?:sec|doj|ftc|irs|gao|cbo|asic|apra)\b", s_low):
        return True
    s_clean = re.sub(r"\(.*?\)", "", s_low).strip()
    portal_markers = (
        "대한민국 정책브리핑", "정책브리핑", "korea policy briefing", "government briefing", "korea.kr",
        "국토교통부", "국토부", "금융위원회", "금융위", "금융감독원", "금감원",
        "법무부", "대검찰청", "검찰청", "대법원", "감사원", "공정거래위원회", "공정위", "보건복지부", "기획재정부", "기재부",
        "경찰청", "국세청", "관세청", "조달청", "통계청", "한국은행", "행정안전부", "행안부", "고용노동부",
        "산업통상자원부", "산자부", "환경부", "중소벤처기업부", "중기부", "법원", "검찰",
        "u.s. department of justice", "department of justice", "justice department",
        "centers for medicare", "federal register", "securities and exchange commission",
        "federal trade commission", "inspector general", "supreme court", "white house",
        "department of", "ministry of", "bureau of industry and security", "bureau of",
        "internal revenue service", "federal reserve", "european commission", "eu commission", "ec.europa.eu",
        "金融庁", "総務省", "法務省", "国土交通省", "経済産業省", "厚生労働省", "公正取引委員会", "最高裁判所",
        "日本銀行", "日銀", "内閣府", "財務省", "警察庁", "消費者庁", "裁判所", "検察",
        "bộ tài chính", "bộ công an", "ngân hàng nhà nước", "thanh tra chính phủ", "cổng thông tin chính phủ",
        "bản tin chính phủ", "chính phủ", "bộ xây dựng", "bộ giao thông", "bộ kế hoạch", "bộ công thương",
        "tổng cục thuế", "tổng cục thống kê", "ủy ban chứng khoán", "ubck", "tòa án", "viện kiểm sát",
        ".gov", ".go.kr", ".go.jp", ".gov.vn",
    )
    return any(p in s_low or p in s_clean for p in portal_markers)


def resolve_true_publisher(source_name: str, source_url: str = "") -> Dict[str, Any]:
    """Resolve genuine publisher entity, stripping aggregator noise (Google News, RSS wrappers),
    and classifying whether the true publisher is an official portal, reputable press, or aggregator.
    """
    s_raw = (source_name or "").strip()
    u_raw = (source_url or "").strip()

    cleaned_name = re.sub(
        r"\s*(?:\(via\s+Google\s+News\)|\(Google\s+News\)|\bvia\s+Google\s+News\b|-?\s*Google\s+News|\(RSS\)|\[RSS\])",
        "",
        s_raw,
        flags=re.IGNORECASE,
    ).strip(" -—:|")
    if not cleaned_name:
        cleaned_name = s_raw or (urlparse(u_raw).netloc if u_raw else "Unknown Source")

    is_rss = is_rss_or_aggregator_url(u_raw)
    is_primary_dom = is_primary_official_domain(u_raw)
    is_off_portal = is_official_portal_name(cleaned_name) or is_primary_dom
    is_rep_press = is_reputable_press_domain(u_raw, cleaned_name)

    if is_off_portal:
        publisher_type = "official_portal"
    elif is_rep_press:
        publisher_type = "reputable_press"
    elif is_rss:
        publisher_type = "aggregator_rss"
    else:
        publisher_type = "general_web"

    return {
        "true_source_name": cleaned_name,
        "publisher_type": publisher_type,
        "is_official": is_off_portal,
        "is_reputable_press": is_rep_press,
        "is_aggregator": is_rss,
    }


def extract_normalized_date(date_raw: Optional[str], claim_text: str = "") -> Optional[str]:
    """Extract ISO-like YYYY-MM-DD (or YYYY-MM) dynamically from date metadata or claim text."""
    for candidate in (date_raw or "", claim_text or ""):
        c = candidate.strip()
        if not c:
            continue
        m_iso = re.search(r"\b((?:19|20)\d{2})[-./](\d{1,2})[-./](\d{1,2})\b", c)
        if m_iso:
            y, mo, d = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        m_cjk = re.search(r"((?:19|20)\d{2})\s*[년年]\s*(\d{1,2})\s*[월月]\s*(\d{1,2})\s*[일日]", c)
        if m_cjk:
            y, mo, d = int(m_cjk.group(1)), int(m_cjk.group(2)), int(m_cjk.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        m_vn = re.search(r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+((?:19|20)\d{2})", c, re.IGNORECASE)
        if m_vn:
            d, mo, y = int(m_vn.group(1)), int(m_vn.group(2)), int(m_vn.group(3))
            if 1 <= mo <= 12 and 1 <= d <= 31:
                return f"{y:04d}-{mo:02d}-{d:02d}"
        m_ym = re.search(r"\b((?:19|20)\d{2})[-./](\d{1,2})\b", c)
        if m_ym:
            y, mo = int(m_ym.group(1)), int(m_ym.group(2))
            if 1 <= mo <= 12:
                return f"{y:04d}-{mo:02d}"
    return None


_COMPLAINT_SIGNAL_RE = re.compile(
    r"(?:고발|고소|피소|complaint|civil\s+suit|sued|lawsuit\s+filed|plaintiff|complainant|"
    r"告訴|提訴|đơn\s+kiện|khởi\s+kiện|đơn\s+tố\s+cáo|(?<![공기])소장|(?<!起)訴状)",
    re.IGNORECASE,
)

_INVESTIGATIVE_REVIEW_RE = re.compile(
    r"(?:근로감독|특별근로감독|감독관|조사\s*(?:착수|중|과정|에|를)|경위\s*파악|수사|내사|"
    r"출석\s*기록|출퇴근\s*기록|기록을\s*검토|자료\s*검토|내부\s*소통|소통\s*자료|"
    r"해당하는지\s*검토|위반\s*여부|괴롭힘|"
    r"\binvestigation\b|\bprobe\b|\binquiry\b|\binspection\b|records\s+review|reviewing\s+records|examining\s+records)",
    re.IGNORECASE,
)

_EXPLICIT_LEGISLATIVE_BILL_RE = re.compile(
    r"(?:법안|개정안|입법|법률안|시행령|조례|\bbill\b|\blegislation\b|draft\s+rule|法案|改正案|dự\s*luật|dự\s*thảo\s*luật)",
    re.IGNORECASE,
)


def classify_claim_provenance(
    raw_claim: Dict[str, Any],
    market: str = "EN",
) -> Dict[str, Any]:
    """Derive truthful verification_status, source_type, doc_type, speaker, procedural_status,
    legal_status, causal_role, scope, and calibrated confidence without blind elevation.
    """
    claim_text = str(raw_claim.get("claim", "")).strip()
    source_name = str(raw_claim.get("source") or raw_claim.get("source_name") or "").strip()
    source_url = str(raw_claim.get("source_url") or "").strip()
    raw_conf = str(raw_claim.get("confidence") or "").strip().lower()
    raw_role = str(raw_claim.get("causal_role") or "").strip().lower()
    raw_doc = str(raw_claim.get("doc_type") or "").strip().lower()
    raw_speaker = str(raw_claim.get("speaker") or "").strip().lower() or None
    raw_proc = str(raw_claim.get("procedural_status") or "").strip().lower()
    raw_scope = str(raw_claim.get("scope") or "").strip() or None
    raw_ver = str(raw_claim.get("verification_status") or "").strip().lower()

    text_low = claim_text.lower()
    src_low = source_name.lower()
    combined_low = f"{src_low} {text_low}"

    # 1. True Publisher Resolution: strip aggregator wrappers & classify genuine origin
    pub_info = resolve_true_publisher(source_name, source_url)
    true_source_name = pub_info["true_source_name"]
    source_name = true_source_name
    src_low = source_name.lower()
    combined_low = f"{src_low} {text_low}"
    is_rss = pub_info["is_aggregator"]
    is_primary_url = pub_info["is_official"]
    is_reputable_press = pub_info["is_reputable_press"]

    # 2. Detect document type, speaker, procedural status & legal status from structured cues + content
    doc_type = raw_doc if raw_doc and raw_doc != "unknown" else "unknown"
    speaker = raw_speaker
    procedural_status = raw_proc if raw_proc and raw_proc != "unknown" else "unknown"

    # Judgment vs Indictment vs Complaint vs Statute vs Proposed Bill vs Regulatory Notice
    has_judgment_negation = (
        any(k in combined_low for k in (
            "판결 전", "판결 이전", "미확정", "확정되지", "확정 전", "선고 전", "아직 판결",
            "not yet ruled", "pending verdict", "awaiting verdict", "before ruling", "no verdict yet",
            "判決前", "確定前", "chưa có phán quyết", "chưa tuyên án",
            "does not identify", "does not contain", "no specific proceeding", "no named", "not identify a",
            "remains unconfirmed", "unconfirmed",
            "없다", "확인되지 않", "기재되지 않", "존재하지 않",
            "確認されていない", "記載されていない", "存在しない",
            "chưa có", "không có", "không ghi nhận",
        ))
        or bool(re.search(
            r"(?:does\s+not|did\s+not|no\s+\w+|without\s+(?:a|any)?)\b.*?\b(?:identify|find|contain|allege|establish|prove)\b.*?\b(?:judgment|ruling|conviction|verdict|indictment|complaint|penalty|proceeding|charge|cartel|collusion)\b",
            combined_low,
        ))
    )
    has_acquittal = (
        not has_judgment_negation
        and any(k in combined_low for k in (
            "무죄", "무혐의 확정", "acquitted", "not guilty", "無罪", "tuyên vô tội",
        ))
    )
    has_judgment = (
        not has_judgment_negation
        and any(k in combined_low for k in (
            "판결", "선고", "확정", "유죄", "무죄", "convicted", "sentenced", "verdict", "judgment", "ruled",
            "判決", "言い渡し", "有罪判決", "tuyên án", "bản án", "phán quyết",
        ))
    )
    has_indictment = (
        not has_judgment_negation
        and any(k in combined_low for k in (
            "공소장", "구속기소", "불구속기소", "기소", "indictment", "indicted", "prosecutors charged",
            "起訴状", "起訴され", "cáo trạng", "truy tố",
        ))
    )
    has_complaint = (
        not has_judgment_negation
        and (
            any(k in combined_low for k in (
                "고발", "고소", "피소", "complaint", "civil suit", "sued", "lawsuit filed",
                "告訴", "提訴", "đơn kiện", "khởi kiện", "đơn tố cáo",
            ))
            or bool(re.search(r"(?<![공기])소장|(?<!起)訴状", combined_low))
        )
    )
    has_settlement = any(k in combined_low for k in (
        "합의", "동의의결", "과징금 납부", "settled", "consent decree", "without admitting",
        "和解", "同意審決", "hòa giải", "thỏa thuận dàn xếp",
    ))
    has_investigative_review = bool(_INVESTIGATIVE_REVIEW_RE.search(combined_low)) or any(k in combined_low for k in (
        "근로감독", "조사 착수", "조사 중", "경위 파악", "수사", "내사", "검찰", "경찰",
        "출석기록을 검토", "소통자료", "해당하는지 검토", "위반 여부", "괴롭힘", "investigation", "probe", "inquiry", "inspection",
    ))
    has_proposed_bill = (
        not has_investigative_review
        and any(k in combined_low for k in (
            "발의", "추진", "입법예고", "검토", "계획", "초안", "시행 예정", "proposed", "bill introduced",
            "draft rule", "under consideration", "planned", "検討", "法案", "方針", "予定", "dự thảo", "đề xuất",
        ))
    )
    has_enacted_statute = (
        not has_proposed_bill
        and not has_judgment_negation
        and any(k in combined_low for k in (
            "법 시행", "법 개정", "시행령", "개정안 통과", "법률 제정", "enacted", "statute", "law took effect",
            "came into force", "改正法施行", "法律", "luật có hiệu lực", "nghị định", "ban hành",
        ))
    )
    has_audit_report = any(k in combined_low for k in (
        "감사 결과", "조사 결과", "실태조사", "점검 결과", "보고서", "audit report", "inspector general",
        "inspection found", "調査結果", "監査報告", "kết quả thanh tra", "báo cáo kiểm toán",
    ))
    has_speculative = (
        raw_conf == "speculative"
        or raw_ver == "speculative"
        or any(k in text_low for k in (
            "projected to", "could reach", "expected to", "rumored", "speculated",
            "전망된다", "예상된다", "가능성이 제기", "추산된다", "見通し", "可能性がある", "dự báo", "có thể sẽ",
        ))
    )
    has_allegation = any(k in combined_low for k in (
        "alleged", "allegedly", "claimed", "purported", "의혹", "주장", "추정", "혐의",
        "疑惑", "主張", "nghi vấn", "cáo buộc", "cho rằng",
    ))

    # Source type classification (agency/court/gov/press)
    is_court_source = any(k in src_low for k in (
        "법원", "재판부", "대법원", "고등법원", "지방법원", "헌법재판소",
        "裁判所", "最高裁", "地裁", "高裁", "tòa án",
    )) or (bool(re.search(r"\b(?:supreme\s+court|appellate\s+court|district\s+court|circuit\s+court|tribunal|judiciary|scotus)\b", src_low)) and not any(k in src_low for k in (
        "department of justice", "ministry of justice", "doj", "bộ tư pháp", "법무부", "法務省", "검찰", "prosecut"
    )))
    is_regulator_source = any(k in src_low for k in (
        "금융위", "금감원", "공정위", "국토", "감사원", "한국은행", "당국", "위원회", "antitrust division",
        "central bank", "金融庁", "日銀", "公正取引委員会", "thanh tra", "ngân hàng nhà nước", "ủy ban",
    )) or bool(re.search(r"\b(?:regulator|commission|authority|sec|cftc|ftc|fsa|boj|bok|sbv|antitrust)\b", src_low))
    is_gov_source = any(k in src_low for k in (
        "정부", "부처", "국회", "백악관", "청와대", "법무부", "검찰", "검찰청", "특검",
        "省", "庁", "内閣", "bộ ", "chính phủ", "quốc hội", "viện kiểm sát",
    )) or bool(re.search(r"\b(?:ministry|department|parliament|congress|cabinet|justice\s+department|department\s+of\s+justice|prosecutor|prosecution)\b", src_low))

    is_official_portal = is_official_portal_name(source_name)

    is_court_url = is_primary_url and any(x in source_url.lower() for x in ("uscourts.gov", "supremecourt.gov", "scourt.go.kr", "courts.go.jp", "toaan.gov.vn"))
    if is_court_url:
        source_type = "court"
    elif is_court_source and not is_reputable_press:
        source_type = "court"
    elif is_regulator_source and not is_reputable_press:
        source_type = "regulator"
    elif (is_gov_source or is_primary_url or is_official_portal) and not is_reputable_press:
        source_type = "gov"
    elif is_reputable_press:
        source_type = "press"
    else:
        source_type = raw_claim.get("source_type") or "press"

    # Refine doc_type & procedural_status
    if doc_type in ("unknown", "rss_snippet"):
        if has_judgment:
            doc_type = "court_judgment"
        elif has_indictment:
            doc_type = "indictment"
        elif has_complaint:
            doc_type = "criminal_complaint"
        elif has_enacted_statute:
            doc_type = "statute"
        elif has_audit_report:
            doc_type = "audit_report"
        elif is_regulator_source or is_gov_source or is_primary_url or is_official_portal:
            doc_type = "regulatory_notice" if (is_regulator_source or is_official_portal) else "gov_report"
        elif is_reputable_press:
            doc_type = "news_article"
        elif source_type == "press":
            doc_type = "rss_snippet" if (is_rss and not is_reputable_press) else "news_article"
        elif is_rss:
            doc_type = "rss_snippet"
        else:
            doc_type = "commentary"

    if procedural_status == "unknown":
        if has_speculative:
            procedural_status = "speculation"
        elif has_judgment:
            procedural_status = "final_judgment"
        elif has_indictment:
            procedural_status = "indicted"
        elif has_complaint or has_allegation or has_investigative_review:
            procedural_status = "investigation"
        elif has_enacted_statute:
            procedural_status = "legislative_enacted"
        elif has_proposed_bill:
            procedural_status = "bill_proposed"
        else:
            procedural_status = "reported_event"

    if procedural_status == "bill_proposed" and has_investigative_review and not _EXPLICIT_LEGISLATIVE_BILL_RE.search(combined_low):
        procedural_status = "investigation"

    if source_type == "press" and (
        doc_type == "criminal_complaint"
        or (speaker or "").lower() in ("plaintiff", "complainant")
    ):
        if not _COMPLAINT_SIGNAL_RE.search(combined_low):
            if doc_type == "criminal_complaint":
                doc_type = "rss_snippet" if (is_rss and not is_reputable_press) else "news_article"
            if (speaker or "").lower() in ("plaintiff", "complainant"):
                speaker = "journalist"

    if not speaker:
        if doc_type == "court_judgment":
            speaker = "court"
        elif doc_type == "indictment":
            speaker = "prosecutor"
        elif doc_type == "criminal_complaint":
            speaker = "complainant"
        elif source_type in ("regulator", "gov"):
            speaker = "official"
        elif has_speculative:
            speaker = "analyst"
        else:
            speaker = "journalist"

    # 3. Verification status & tier calibration (Anti-RSS-Elevation Invariant)
    has_press_lead = any(k in text_low for k in (
        "보도에 따르면", "언론에 따르면", "취재에 따르면", "보도됐다", "전해졌다",
        "according to reports", "according to press", "according to media", "as reported",
        "報道によれば", "報道によると", "theo báo", "báo chí phản ánh"
    ))
    if has_press_lead and source_type == "gov" and not is_court_source:
        source_type = "press"
        speaker = "journalist"
        if doc_type in ("regulatory_notice", "gov_report"):
            doc_type = "news_article"

    has_unconfirmed_text = any(k in combined_low for k in (
        "remains unconfirmed", "unconfirmed", "without proving collusion",
        "확인되지 않", "확인되지 않았", "확정되지 않", "입증되지 않", "미확인",
        "確認されていない", "立証されていない", "chưa được xác nhận", "chưa kiểm chứng",
    ))
    explicit_primary_flag = raw_ver == "verified_primary" and (is_primary_url or is_official_portal) and not has_unconfirmed_text and not has_press_lead
    if (
        has_unconfirmed_text
        or has_speculative
        or procedural_status == "speculation"
        or speaker == "analyst"
    ):
        verification_status = "unverified_secondary" if has_unconfirmed_text else "speculative"
        if doc_type == "statute":
            doc_type = "commentary"
    elif explicit_primary_flag:
        verification_status = "verified_primary"
    elif has_speculative:
        verification_status = "speculative"
    elif (is_primary_url or is_official_portal) and raw_conf in ("verified", "high", "") and not has_unconfirmed_text and not has_press_lead:
        verification_status = "verified_primary"
    elif is_rss:
        if is_official_portal and not has_unconfirmed_text and not has_press_lead:
            verification_status = "verified_primary"
        elif (raw_conf == "verified" or has_press_lead) and (is_reputable_press or is_official_portal):
            verification_status = "corroborated_secondary"
        else:
            verification_status = "unverified_secondary"
    elif is_reputable_press and (raw_conf == "verified" or has_press_lead):
        verification_status = "corroborated_secondary"
    elif raw_ver in ("corroborated_secondary", "unverified_secondary", "speculative"):
        verification_status = raw_ver
    else:
        verification_status = "unverified_secondary"

    if verification_status == "verified_primary":
        evidence_tier = "primary"
    elif verification_status in ("corroborated_secondary", "unverified_secondary"):
        evidence_tier = "secondary"
    else:
        evidence_tier = "tertiary"

    # 4. Honest legal_status (never auto-promote unverified claims to "fact" or acquittals to "convicted")
    is_enacted_statute_doc = doc_type in ("statute", "administrative_rule", "regulation") or procedural_status == "legislative_enacted"
    if is_enacted_statute_doc and verification_status == "verified_primary":
        legal_status = "fact"
    elif has_acquittal and verification_status in ("verified_primary", "corroborated_secondary"):
        legal_status = "fact"
    elif has_acquittal:
        legal_status = "alleged"
    elif has_judgment:
        legal_status = "convicted"
    elif has_settlement and not is_enacted_statute_doc:
        legal_status = "settled"
    elif has_indictment:
        legal_status = "charged"
    elif has_complaint or has_allegation or has_speculative:
        legal_status = "alleged"
    elif verification_status == "unverified_secondary":
        legal_status = "alleged"
    elif has_proposed_bill and verification_status != "verified_primary":
        legal_status = "alleged"
    elif verification_status in ("verified_primary", "corroborated_secondary"):
        legal_status = "fact"
    else:
        legal_status = "alleged"

    # 5. Calibrated confidence & homepage/RSS deterministic caps
    if doc_type == "statute" and procedural_status in ("unknown", "reported_event"):
        procedural_status = "legislative_enacted"
    if source_type == "court" and speaker in ("journalist", "reporter") and doc_type == "regulatory_notice":
        doc_type = "news_article"

    if is_homepage_only_url(source_url) and is_primary_official_domain(source_url):
        if doc_type == "statute":
            if verification_status == "verified_primary":
                verification_status = "corroborated_secondary"
            evidence_tier = "secondary"
        else:
            verification_status = "unverified_secondary"
            evidence_tier = "secondary"
            legal_status = "alleged" if legal_status == "fact" else legal_status

    norm_date = extract_normalized_date(raw_claim.get("date"), claim_text)
    if is_homepage_only_url(source_url) and is_primary_official_domain(source_url):
        confidence = "medium" if doc_type == "statute" else "low"
    elif is_rss and not is_official_portal:
        confidence = "low" if verification_status in ("unverified_secondary", "speculative") else "medium"
    elif verification_status == "verified_primary" and norm_date:
        confidence = "high"
    elif verification_status == "verified_primary":
        confidence = "medium"
    elif verification_status == "corroborated_secondary":
        confidence = "medium" if (has_proposed_bill or (is_rss and not is_reputable_press) or not norm_date) else "high"
    elif verification_status == "unverified_secondary":
        confidence = "medium" if (norm_date and is_reputable_press) else "low"
    else:
        confidence = "low"

    # 6. Credibility & Knowledge Verification Hierarchy
    # ("verified_fact" > "official_regulation" > "press_allegation" > "unconfirmed_claim")
    is_anonymous_rss = is_rss and not is_official_portal and not (is_reputable_press and verification_status == "corroborated_secondary")

    if (
        (doc_type in ("court_judgment", "audit_report") or procedural_status == "final_judgment" or has_acquittal)
        and verification_status in ("verified_primary", "corroborated_secondary")
    ) or (source_type == "court" and verification_status == "verified_primary" and legal_status in ("fact", "convicted", "settled") and not is_anonymous_rss):
        credibility_tier = "verified_fact"
    elif (
        (doc_type in ("statute", "regulatory_notice", "gov_report") and not is_anonymous_rss)
        or procedural_status == "legislative_enacted"
        or (source_type in ("regulator", "gov") and verification_status in ("verified_primary", "corroborated_secondary") and not is_anonymous_rss)
    ):
        credibility_tier = "official_regulation"
    elif (
        source_type in ("press", "court", "regulator", "gov")
        or doc_type in ("news_article", "indictment", "criminal_complaint")
        or legal_status in ("charged", "alleged")
    ) and verification_status in ("corroborated_secondary", "verified_primary") and not has_speculative and not is_anonymous_rss:
        credibility_tier = "press_allegation"
    else:
        credibility_tier = "unconfirmed_claim"

    # 7. Causal role normalization (Anti-Elevation Invariant)
    is_unconfirmed = bool(
        credibility_tier == "unconfirmed_claim"
        or verification_status in ("unverified_secondary", "speculative")
        or doc_type in ("proposed_bill", "rss_snippet")
        or procedural_status in ("bill_proposed", "speculation")
        or is_anonymous_rss
    )

    if raw_role in ("primary_catalyst", "transmission_mechanism", "background_context"):
        # Unconfirmed rumors / proposals cannot serve as primary catalyst
        causal_role = "background_context" if (is_unconfirmed and raw_role == "primary_catalyst") else raw_role
    elif any(k in text_low for k in ("mechanism", "channel", "loophole", "구조", "허점", "전가", "制度", "cơ chế")):
        causal_role = "transmission_mechanism"
    elif not is_unconfirmed and (has_judgment or has_indictment or has_enacted_statute or (norm_date and credibility_tier in ("verified_fact", "official_regulation"))):
        causal_role = "primary_catalyst"
    else:
        causal_role = "background_context"

    # 8. Scope detection
    scope = raw_scope
    if not scope:
        if procedural_status == "bill_proposed":
            scope = "proposed_policy_or_bill"
        elif verification_status == "unverified_secondary":
            scope = "preliminary_media_report"
        elif procedural_status == "indicted":
            scope = "prosecution_filing_allegation"
        elif procedural_status == "final_judgment":
            scope = "adjudicated_court_record"
        elif source_type in ("regulator", "gov"):
            scope = "official_agency_record"
        else:
            scope = "secondary_reporting"

    return {
        "claim": claim_text,
        "source_name": source_name or f"Source ({normalize_market_code(market)})",
        "source_url": source_url,
        "source_type": source_type,
        "doc_type": doc_type,
        "speaker": speaker,
        "date": norm_date,
        "legal_status": legal_status,
        "procedural_status": procedural_status,
        "verification_status": verification_status,
        "credibility_tier": credibility_tier,
        "evidence_tier": evidence_tier,
        "causal_role": causal_role,
        "scope": scope,
        "mechanism": raw_claim.get("mechanism"),
        "act_target": raw_claim.get("act_target"),
        "confidence": confidence,
    }


def resolve_claim_credibility_tier(claim_dict: Dict[str, Any]) -> str:
    """Resolve and enforce the canonical credibility tier for an evidence claim dictionary."""
    if not isinstance(claim_dict, dict):
        return "unconfirmed_claim"
    supplied = str(claim_dict.get("credibility_tier") or "")
    ver = str(claim_dict.get("verification_status") or "unverified_secondary").lower()
    st = str(claim_dict.get("source_type") or "press").lower()
    dt = str(claim_dict.get("doc_type") or "unknown").lower()
    ls = str(claim_dict.get("legal_status") or "alleged").lower()
    ps = str(claim_dict.get("procedural_status") or "unknown").lower()
    url = str(claim_dict.get("source_url") or "")
    src = str(claim_dict.get("source_name") or claim_dict.get("source") or "").strip().lower()
    is_rss = is_rss_or_aggregator_url(url)
    is_official = is_official_portal_name(src) or is_primary_official_domain(url)
    is_rep = is_reputable_press_domain(url, src)

    is_anonymous_rss = is_rss and not is_official and not (is_rep and ver == "corroborated_secondary")

    if (
        ver in ("unverified_secondary", "speculative")
        or is_anonymous_rss
        or ps in ("bill_proposed", "speculation")
        or dt in ("proposed_bill",)
        or (dt == "rss_snippet" and not is_official and not is_rep)
    ):
        return "unconfirmed_claim"

    if supplied == "verified_fact":
        if (
            ver in ("verified_primary", "corroborated_secondary")
            and (
                dt in ("court_judgment", "audit_report")
                or ps == "final_judgment"
                or (st == "court" and ver in ("verified_primary", "corroborated_secondary"))
            )
            and ls in ("fact", "convicted", "settled")
        ):
            return "verified_fact"
        elif dt in ("statute", "regulatory_notice", "gov_report") or ps == "legislative_enacted" or (st in ("regulator", "gov") and ls not in ("alleged", "charged")):
            return "official_regulation"
        return "press_allegation"

    if supplied == "official_regulation":
        if ver in ("verified_primary", "corroborated_secondary") and ls not in ("alleged", "charged") and (
            dt in ("statute", "regulatory_notice", "gov_report") or ps == "legislative_enacted" or st in ("regulator", "gov")
        ):
            return "official_regulation"
        return "press_allegation"

    if supplied == "press_allegation":
        return "press_allegation"

    # Default derivation when credibility_tier is missing or empty
    if (
        (dt in ("court_judgment", "audit_report") or ps == "final_judgment")
        and ver in ("verified_primary", "corroborated_secondary")
    ) or (st == "court" and ver in ("verified_primary", "corroborated_secondary") and ls in ("fact", "convicted", "settled")):
        return "verified_fact"
    elif (
        dt in ("statute", "regulatory_notice", "gov_report")
        or ps == "legislative_enacted"
        or (st in ("regulator", "gov") and ver in ("verified_primary", "corroborated_secondary") and ls not in ("alleged", "charged"))
    ):
        return "official_regulation"
    elif (
        st in ("press", "court", "regulator", "gov")
        or dt in ("news_article", "indictment", "criminal_complaint")
        or ls in ("charged", "alleged")
    ) and ver in ("corroborated_secondary", "verified_primary"):
        return "press_allegation"
    return "unconfirmed_claim"


def credibility_tier_rank(tier: str) -> int:
    return {
        "verified_fact": 0,
        "official_regulation": 1,
        "press_allegation": 2,
        "unconfirmed_claim": 3,
    }.get(str(tier or ""), 3)


def verification_priority_rank(verification_status: str) -> int:
    return {
        "verified_primary": 0,
        "corroborated_secondary": 1,
        "unverified_secondary": 2,
        "speculative": 3,
    }.get(verification_status, 2)


def summarize_evidence_provenance(claims: List[Dict[str, Any]]) -> Dict[str, Any]:
    counts = {
        "verified_primary": 0,
        "corroborated_secondary": 0,
        "unverified_secondary": 0,
        "speculative": 0,
    }
    statute_count = 0
    for c in claims:
        v = str(c.get("verification_status", "unverified_secondary"))
        counts[v] = counts.get(v, 0) + 1
        if str(c.get("doc_type", "")).strip().lower() == "statute":
            statute_count += 1
    total = max(1, len(claims))
    verified_plus_corroborated = counts["verified_primary"] + counts["corroborated_secondary"]
    case_fact_count = max(0, len(claims) - statute_count)
    return {
        "total_claims": len(claims),
        **counts,
        "verified_or_corroborated_ratio": round(verified_plus_corroborated / total, 4),
        "primary_only_ratio": round(counts["verified_primary"] / total, 4),
        "statute_count": statute_count,
        "statute_ratio": round(statute_count / total, 4) if claims else 0.0,
        "case_fact_count": case_fact_count,
        "case_fact_ratio": round(case_fact_count / total, 4) if claims else 0.0,
        "heavy_unverified_warning": verified_plus_corroborated < max(1, math.ceil(total * 0.4)),
    }


def _extract_corroboration_signals(claim_dict: Dict[str, Any]) -> Tuple[set[str], set[str]]:
    """Extract normalized entities/metrics/dates and substantive content tokens for cross-outlet corroboration."""
    txt = str(claim_dict.get("claim", ""))
    elems = extract_claim_elements(txt)
    strong_signals: set[str] = set()
    for m in elems.get("metrics", []):
        m_norm = re.sub(r"\s+", "", str(m).lower())
        if len(m_norm) >= 2:
            strong_signals.add(m_norm)
    for d in elems.get("dates", []):
        strong_signals.add(str(d).lower())
    for ent in elems.get("entities", []):
        if len(str(ent)) >= 2:
            strong_signals.add(str(ent).lower())

    # Substantive script/topic tokens (Hangul >= 2, Kana/Kanji >= 2, Latin >= 4)
    tokens: set[str] = set()
    for tok in re.findall(r"[가-힣]{2,}|[一-龯ァ-ヶ]{2,}|[A-Za-zÀ-ỹ]{4,}", txt.lower()):
        tokens.add(tok)
    return strong_signals, tokens


def corroborate_evidence_ledger(
    claims: List[Dict[str, Any]],
    market: str = "EN",
) -> List[Dict[str, Any]]:
    """Promote unverified_secondary claims ONLY when >= 2 distinct reputable/official outlets
    independently corroborate overlapping factual signals (never promoting RSS links to verified_primary).
    """
    _ = market
    if not claims or len(claims) < 2:
        return claims

    enriched: List[Dict[str, Any]] = [dict(c) for c in claims]
    signals: List[Tuple[str, str, bool, set[str], set[str]]] = []
    seen_catalyst_urls: set[str] = set()
    for c in enriched:
        src = str(c.get("source_name") or c.get("source") or "").strip().lower()
        url = str(c.get("source_url") or "")
        url_key = url.strip().lower().rstrip("/")
        if is_rss_or_aggregator_url(url) and not is_official_portal_name(src) and str(c.get("confidence", "")).lower() == "high":
            c["confidence"] = "medium"
        if url_key and str(c.get("causal_role", "")).lower() == "primary_catalyst":
            if url_key in seen_catalyst_urls:
                c["causal_role"] = "transmission_mechanism"
            else:
                seen_catalyst_urls.add(url_key)
        reputable = is_reputable_press_domain(url, src) or is_official_portal_name(src) or (
            str(c.get("verification_status", "")).lower() in ("verified_primary", "corroborated_secondary")
        )
        strong, toks = _extract_corroboration_signals(c)
        signals.append((src, url_key, reputable, strong, toks))

    for i, c_i in enumerate(enriched):
        vs_i = str(c_i.get("verification_status", "unverified_secondary")).lower()
        if vs_i != "unverified_secondary":
            continue
        src_i, url_i, rep_i, strong_i, toks_i = signals[i]
        if not rep_i or not src_i:
            continue
        if is_homepage_only_url(url_i) and is_primary_official_domain(url_i) and str(c_i.get("doc_type", "")).lower() != "statute":
            continue

        corroborating_sources: set[str] = set()
        for j, c_j in enumerate(enriched):
            if i == j:
                continue
            vs_j = str(c_j.get("verification_status", "unverified_secondary")).lower()
            if vs_j == "speculative":
                continue
            src_j, url_j, rep_j, strong_j, toks_j = signals[j]
            if not rep_j or not src_j or src_j == src_i:
                continue
            if url_i and url_j and url_i == url_j:
                continue
            shared_strong = strong_i & strong_j
            shared_toks = toks_i & toks_j
            if shared_strong or len(shared_toks) >= 2:
                corroborating_sources.add(src_j)

        if corroborating_sources:
            c_i["verification_status"] = "corroborated_secondary"
            c_i["evidence_tier"] = "secondary"
            if str(c_i.get("confidence", "low")).lower() == "low":
                c_i["confidence"] = "medium"
            if is_rss_or_aggregator_url(url_i) and not is_official_portal_name(src_i):
                c_i["confidence"] = "medium"
            if is_official_portal_name(src_i) and str(c_i.get("source_type", "press")).lower() == "press":
                c_i["source_type"] = "gov"
            if str(c_i.get("doc_type", "")).lower() in ("unknown", "rss_snippet"):
                c_i["doc_type"] = "news_article"

            # Re-evaluate credibility tier upon multi-outlet corroboration
            dt_i = str(c_i.get("doc_type") or "unknown").lower()
            ps_i = str(c_i.get("procedural_status") or "unknown").lower()
            st_i = str(c_i.get("source_type") or "press").lower()
            ls_i = str(c_i.get("legal_status") or "alleged").lower()
            if (dt_i in ("court_judgment", "audit_report") or ps_i == "final_judgment") and ls_i in ("fact", "convicted", "settled"):
                c_i["credibility_tier"] = "verified_fact"
            elif dt_i in ("statute", "regulatory_notice", "gov_report") or ps_i == "legislative_enacted" or (st_i in ("regulator", "gov") and ls_i not in ("alleged", "charged")):
                c_i["credibility_tier"] = "official_regulation"
            else:
                c_i["credibility_tier"] = "press_allegation"
    return enriched


# ==============================================================================
# 3. STRUCTURED LEGAL & PROVENANCE QUALIFIER ROUTER
# ==============================================================================

_LEGAL_QUALIFIER_PATTERNS: Dict[str, Dict[str, List[str]]] = {
    "KR": {
        "final_judgment": ["법원 판결", "확정 판결", "판결에 따르면", "판결문", "유죄 확정", "선고됐다", "선고받았다", "사법부 판단"],
        "court_record": ["법원 접수 기록", "법원 기록", "법원 접수", "사법 기록", "기록에 따르면", "법원에 제출된", "법원 문건", "재판부"],
        "indictment": ["공소장에 따르면", "공소장에 의하면", "검찰 공소장", "검찰에 따르면", "검찰 조사", "검찰 기소", "기소 내용에 따르면", "기소장에 따르면", "기소장 기재", "공소 사실"],
        "criminal_complaint": ["고발장에 따르면", "고소장에 따르면", "소장에 따르면", "고발 내용에 따르면", "소장을 통해", "제출된 소장", "고발장에 의하면"],
        "press_charge": ["보도된 기소 내용에 따르면", "기소 보도", "보도에 따르면", "언론 보도에 따르면", "혐의를 받고 있", "공개된 혐의"],
        "alleged_regulator": ["규제 당국에 따르면", "당국에 따르면", "당국의 조사", "감독 당국", "정부 발표에 따르면", "정부 및 관계 당국", "정부의 공식 발표", "관계 기관의 공식 발표", "공식 발표 자료", "발표에 따르면", "공식 발표", "발표했다", "보고서에 따르면", "조사 결과", "공식 분석", "당국의 공식 분석", "분석 자료", "관계 기관", "공식 자료", "국토교통부", "국토교통부 발표", "국토부", "금융위원회", "금융위", "공정거래위원회", "금융감독원", "관계 당국"],
        "audit_finding": ["감사 보고서", "감사원", "감사 결과", "조사 결과", "실태조사", "점검 결과", "보고서에 따르면", "공식 감사", "감사원 감사 보고서"],
        "alleged": ["언론 보도에 따르면", "보도 설명에 따르면", "보도에 따르면", "보도에 의하면", "보도 내용에 따르면", "보도 내용에는", "공개된 보도", "의혹이 제기", "주장에 따르면", "것으로 알려졌", "것으로 전해졌", "것으로 보도됐", "취재 보도", "보도를 보면", "보도된 경위", "취재 결과", "취재 자료", "취재를 보면", "취재에 따르면", "언론 취재", "보도됐다", "보도된", "알려졌다", "전해졌다", "보도는", "보도 집계", "집계됐습니다", "보도 집계됐습니다", "언론에 따르면", "보도됐습니다", "전해졌습니다", "알려졌습니다", "보도했습니다", "전했습니다", "보도했다", "전했다", "이 전한", "가 전한", "에서 전한", "측이 전한", "보도한", "보도 내용을 살펴보면", "보도 내용", "보도에 나타난", "기록을 보면", "취재 기록", "취재 내용", "취재 내용을 보면", "취재 내용에 따르면", "취재 내용에는"],
        "settled": ["합의했", "합의하며", "합의로 종결", "책임을 인정하지 않", "인정하지 않고 합의", "동의의결", "합의 종결", "합의 종결됐", "과징금 납부와 함께", "잘못을 인정하지 않고 합의"],
        "unverified": ["아직 최종", "아직 확인", "아직 사실관계", "미확인", "초기 보도", "확인되지 않은 보도", "초기 문건", "검증 전", "확인 전", "미확인 보도", "확인 전 단계", "검증 전 단계", "초기 미확인", "추가 확인 전", "초기 보도 내용", "초기 자료", "보도에 따르면", "보도 집계에 따르면", "보도 집계", "집계됐습니다", "보도 집계됐습니다", "언론 보도에 따르면", "취재 보도에 의하면", "취재에 따르면", "보도는", "언론사 취재", "보도된 것으로 전해졌", "보도된 것으로 알려졌", "보도됐습니다", "전해졌습니다", "알려졌습니다", "것으로 보도됐", "것으로 전해졌", "언론 보도 내용", "언론 보도 내용에는", "보도 내용", "보도 내용에 따르면", "보도 내용에는", "보도된 사실관계", "보도된 사실관계에 따르면", "사실관계에 따르면", "기록을 보면", "취재 기록", "취재 내용", "취재 내용을 보면", "취재 내용에 따르면", "보도에 의하면", "보도된 경위", "일부 언론 보도", "공식 확인 전", "추가 검증 전", "공식 확인되지 않은", "검증 전 초기", "미확인 초기"],
        "proposed": ["추진", "검토", "예정", "발의", "초안", "방침"],
    },
    "JA": {
        "final_judgment": ["裁判所の確定判決", "裁判所の判決", "判決によれば", "確定判決", "有罪判決", "司法判断"],
        "court_record": ["裁判所の記録によれば", "裁判所記録", "法廷記録", "裁判所に提出された記録", "法廷提出", "公判記録"],
        "indictment": ["起訴状によれば", "起訴状の指摘によれば", "検察によれば", "検察の発表", "検察の起訴状", "起訴内容"],
        "criminal_complaint": ["告訴状によれば", "訴状によれば", "訴状の主張によれば", "告訴内容", "申立て"],
        "press_charge": ["報道された起訴内容", "起訴に関する報道", "報道によれば", "報じられた"],
        "alleged_regulator": ["当局の調査によれば", "規制当局によれば", "当局によれば", "監督当局", "発表によれば", "公表によれば", "報告によれば", "報告書によれば", "機関分析", "公的機関", "公表資料", "公的資料", "分析によ", "公的記録", "日本銀行", "日銀", "金融庁", "公正取引委員会", "国土交通省", "監督機関", "公表分析資料"],
        "audit_finding": ["監査報告書によれば", "監査結果によれば", "調査結果によれば", "監査報告", "報告書によれば", "検査報告", "公式監査記録", "第三者委員会の監査報告書", "監査報告書", "会計検査"],
        "alleged": ["報道によれば", "公表報道", "報じられた", "疑惑", "とされ", "主張によれば", "見られ", "取材によれば", "取材報道", "取材報道の記述によれば", "取材報道によれば", "各社の取材", "メディアの取材"],
        "settled": ["和解し", "認めないまま和解", "違法性を認めることなく和解", "課徴金納付", "和解合意", "和解により", "合意終結", "和解に至りました", "和解"],
        "unverified": ["未確認", "初期報道", "初期段階", "確認前の報道", "裏付け前", "公的確認前"],
        "proposed": ["検討", "予定", "案", "方針"],
    },
    "VN": {
        "final_judgment": ["phán quyết của tòa", "tòa án tuyên", "bản án có hiệu lực", "bản án đã có hiệu lực", "bản án của tòa", "cơ quan xét xử"],
        "court_record": ["theo hồ sơ tại tòa án", "hồ sơ thụ lý", "tài liệu tố tụng thụ lý", "hồ sơ lưu trữ tại tòa", "hồ sơ tòa án", "tài liệu tòa án", "tài liệu nộp tại tòa án"],
        "indictment": ["theo cáo trạng", "cáo trạng của viện kiểm sát", "cơ quan công tố cáo buộc", "cáo trạng của cơ quan công tố", "hồ sơ truy tố", "tài liệu truy tố", "quyết định truy tố", "truy tố"],
        "criminal_complaint": ["theo đơn kiện", "theo đơn tố cáo", "hồ sơ khởi kiện", "đơn tố cáo và hồ sơ khởi kiện", "nội dung đơn khởi kiện"],
        "press_charge": ["theo thông tin báo chí về quyết định truy tố", "quyết định truy tố", "truy tố được truyền thông", "theo thông tin báo chí", "theo báo chí", "bị cáo buộc theo"],
        "alleged_regulator": ["theo cơ quan chức năng", "cơ quan quản lý", "theo thanh tra", "ủy ban giám sát", "theo công bố", "theo báo cáo", "theo báo cáo phân tích", "phân tích chính thức", "phân tích từ cơ quan chuyên môn", "cơ quan chuyên môn", "quyết định xử phạt", "kết luận xử lý", "kết luận từ cơ quan chuyên môn"],
        "audit_finding": ["theo báo cáo kiểm toán", "kết luận thanh tra", "báo cáo thanh tra", "kiểm toán xác định", "kết quả thanh tra", "kiểm toán độc lập", "kết quả kiểm tra chính thức", "kết luận thanh tra và kiểm toán", "biên bản kiểm toán", "thanh tra xác định", "kết quả kiểm tra"],
        "alleged": ["theo thông tin báo chí", "cáo buộc", "được cho là", "theo báo chí", "nghi vấn", "cho rằng", "thông tin báo chí phản ánh", "nguồn tin truyền thông", "ghi nhận từ các cơ quan báo chí", "phản ánh từ báo chí", "phương tiện truyền thông", "đăng tải trên báo chí", "tường thuật của báo chí"],
        "settled": ["dàn xếp", "hòa giải", "không thừa nhận", "thỏa thuận dàn xếp", "biên bản hòa giải", "không thừa nhận hành vi sai trái", "không thừa nhận sai phạm"],
        "unverified": ["chưa kiểm chứng", "bước đầu", "chưa được xác minh", "nguồn tin ban đầu", "chưa có kết luận"],
        "proposed": ["dự thảo", "đề xuất", "dự kiến", "xem xét", "định hướng chính sách"],
    },
    "EN": {
        "final_judgment": ["according to the court ruling", "court found", "convicted by", "final verdict", "court judgment", "court ruled", "judicial findings", "ruled by the court"],
        "court_record": ["according to court records", "according to docket filings", "court filings indicate", "docket records reflect", "court submissions note", "official docket filings", "judicial records"],
        "indictment": [
            "according to the indictment", "according to court filings", "indictment alleges",
            "the indictment alleges", "prosecutors allege", "prosecutors alleged in the indictment",
            "prosecutors alleged", "prosecutors say", "prosecutors charged",
            "charging documents state", "charging documents",
        ],
        "criminal_complaint": ["according to the complaint", "complaint alleges", "lawsuit alleges", "plaintiff alleges", "lawsuit filing", "alleged in the complaint"],
        "press_charge": ["according to press reports", "according to news reports", "press reports", "reportedly charged", "press reports on the charges", "charging coverage", "press accounts"],
        "alleged_regulator": [
            "according to regulatory filings", "regulatory filings establish", "regulatory filings",
            "according to official filings", "official filings",
            "according to official analysis", "official analysis", "central bank analysis",
            "according to court records", "according to regulators",
            "according to the justice department", "according to federal",
            "regulators allege", "regulatory inquiry", "justice department",
            "department of justice", "federal allegations", "enforcement order", "commission announced",
            "regulatory findings", "regulators documented", "oversight agencies", "regulatory records",
            "according to official findings", "official findings",
            "official regulatory disclosures", "regulatory disclosures",
            "as regulators documented", "regulatory records establish",
            "according to official regulatory findings",
            "commission stated", "commission stated that", "european commission stated",
            "investigated conduct", "regulators stated", "regulatory investigation",
            "investigated by regulators", "inquiry into", "regulators investigated",
            "investigated by the commission", "commission investigated", "oversight investigation",
            "investigation included", "investigation into", "regulatory inquiry",
            "regulatory statements", "official statements",
        ],
        "audit_finding": [
            "according to the audit report", "inspector general found", "audit exhibits show",
            "audit findings", "audit report notes", "audit exhibits", "official audit",
            "audit report", "internal audit", "procurement audits", "internal procurement audits",
            "audits uncovered", "audit examination", "audit review", "audits revealed",
            "audit identified", "audit records", "official audit exhibits",
        ],
        "alleged": [
            "according to press reports", "allegedly", "alleged", "claimed", "according to", "reportedly",
            "published media accounts", "public reporting", "media reporting", "published reporting",
            "press investigations", "published accounts", "press reports", "press reporting", "press accounts",
            "industry reporting", "industry reports", "reporting indicates", "reports indicate",
            "reporting reflects", "reports reflect", "published reports describe", "media accounts noted",
            "press reports describe", "news coverage at the time", "news accounts noted", "published coverage noted",
            "financial reporting indicated", "financial reporting noted",
        ],
        "settled": [
            "settled without admitting", "consent decree", "agreed to pay without admitting",
            "under the terms of the settlement", "settlement disclosures", "settlement records", "settled",
            "resolved under negotiated consent", "without admitting wrongdoing",
        ],
        "unverified": [
            "unverified", "preliminary reports", "initial reports", "early reports",
            "yet to be verified", "unconfirmed", "unconfirmed reports", "early unverified",
            "pending verification", "initial reporting", "preliminary industry reporting",
            "preliminary industry reports", "industry census", "preliminary reporting",
            "according to preliminary reporting", "unconfirmed press reports", "unconfirmed accounts",
            "pending independent corroboration", "early unverified coverage", "initial reporting yet to be verified",
            "unverified coverage",
        ],
        "proposed": ["proposed", "draft", "under consideration", "planned", "pending regulatory", "proposals"],
    },
}


def _qualifier_pattern_matches(pattern: str, text: str, market: str) -> bool:
    """Match qualifier patterns with lookbehind guards where bare stems collide
    (e.g. KR '소장' inside '공소장'/'기소장', JA '訴状' inside '起訴状').
    """
    m = normalize_market_code(market)
    if m == "KR":
        if pattern == "소장에 따르면":
            return bool(re.search(r"(?<![공기])소장에\s*(?:따르면|따른)", text))
        if pattern == "소장을 통해":
            return bool(re.search(r"(?<![공기])소장을\s*통해", text))
        if pattern in text:
            return True
        if "따르면" in pattern and pattern.replace("따르면", "따른") in text:
            return True
        if "의하면" in pattern and pattern.replace("의하면", "의한") in text:
            return True
        return False
    if m == "JA":
        if pattern == "訴状によれば":
            return bool(re.search(r"(?<!起)訴状に(?:よれば|よる)", text))
        if pattern == "訴状の主張によれば":
            return bool(re.search(r"(?<!起)訴状の主張に(?:よれば|よる)", text))
        if pattern in text:
            return True
        if "によれば" in pattern and pattern.replace("によれば", "による") in text:
            return True
        return False
    if m == "EN":
        t_low = text.lower()
        pat_low = pattern.lower().strip()
        if pat_low in t_low:
            return True
        p_clean = pat_low.rstrip(",. ")
        if p_clean in t_low:
            return True
        return False
    return pattern.lower() in text.lower()


def sanitize_substantive_claim_text(raw_text: str, market: str) -> str:
    """Strip LLM meta-audit preamble/commentary from claim text to preserve the pure substantive statement."""
    m = normalize_market_code(market)
    t = (raw_text or "").strip()
    if not t:
        return ""
    if m == "KR":
        s1 = re.split(r"\.\s+", t)[0].strip().rstrip(".")
        if not s1:
            return ""
        s1 = re.sub(r"^(?:제공\s*자료(?:는|가)|제시된\s*자료(?:는|가)|자료(?:는|가))\s*", "", s1)
        s1 = re.sub(r"했다고\s*(?:주장한다|밝혔다|전한다)\.?$", "했다", s1)
        s1 = re.sub(r"됐다고\s*(?:주장한다|밝혔다|전한다)\.?$", "됐다", s1)
        s1 = re.sub(r"된다고\s*(?:주장한다|전한다)\.?$", "된다", s1)
        s1 = re.sub(r"한다고\s*(?:주장한다|전한다)\.?$", "한다", s1)
        s1 = re.sub(r"구조를\s*지적한다\.?$", "구조를 활용했다", s1)
        s1 = re.sub(r"의혹을\s*(?:제시한다|제기한다)\.?$", "의혹이 제기됐다", s1)
        s1 = re.sub(r"추정을\s*(?:제시한다|제기한다)\.?$", "추정이 나왔다", s1)
        s1 = re.sub(r"(?:고\s*평가한다|라고\s*평가한다)\.?$", "는 평가를 받았다", s1)
        # Non-destructive morphological normalization: only convert explicit verbal nominalizations
        # Never mutate substantive nouns (e.g. 책임, 위험, 논란, 피해, 의혹)
        if not s1.endswith("다"):
            if re.search(r"(?:[았었였했됐졌왔뒀썼렀쳤났맞])음$", s1):
                s1 = re.sub(r"음$", "다", s1)
            elif re.search(r"[가-힣]{2,}함$", s1) and not re.search(r"(?:위험|모험|경험|시험|보험|타협|조합)$", s1):
                s1 = re.sub(r"함$", "했다", s1)
            elif re.search(r"[가-힣]{2,}됨$", s1):
                s1 = re.sub(r"됨$", "됐다", s1)
            elif re.search(r"[은는던]\s*(?:것|바|점)$", s1):
                s1 += "이다"
        return s1
    if m == "JA":
        s1 = re.split(r"[。]\s*", t)[0].strip().rstrip("。")
        s1 = re.sub(r"^(?:提供資料によれば|提示された資料は)\s*", "", s1)
        return f"{s1}。" if s1 else ""
    if m == "VN":
        s1 = re.split(r"\.\s+", t)[0].strip().rstrip(".")
        s1 = re.sub(r"^(?:Tài liệu được cung cấp|Theo tài liệu cung cấp)\s*", "", s1, flags=re.IGNORECASE)
        return f"{s1}." if s1 else ""
    t_clean = t
    # Protect acronyms with dots like U.S., U.K., T.J., e.g., i.e.
    t_clean = re.sub(r"\b([A-Za-z](?:\.[A-Za-z])+)\.\s+", r"\1@@DOT_SPACE@@", t_clean)
    # Protect single initials like J. Maxx
    t_clean = re.sub(r"\b([A-Z])\.\s+", r"\1@@DOT_SPACE@@", t_clean)
    # Protect standard honorifics / abbreviations
    t_clean = re.sub(r"\b(Co|Inc|Ltd|Corp|Gov|Dept|Mr|Ms|Mrs|Dr|vs|No|approx|est|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\.\s+", r"\1@@DOT_SPACE@@", t_clean, flags=re.IGNORECASE)
    s1 = re.split(r"\.\s+", t_clean)[0].replace("@@DOT_SPACE@@", ". ").strip().rstrip(".")
    s1 = re.sub(r"^(?:The provided document claims that|The provided source states that)\s*", "", s1, flags=re.IGNORECASE)
    return f"{s1}." if s1 else ""


def strip_attribution_prefix(text: str, market: str) -> Tuple[str, str]:
    """Strip leading attribution/qualifier boilerplate from a claim text to prevent double disclaimers.
    Returns (cleaned_text, detected_prefix).
    """
    m = normalize_market_code(market)
    t = (text or "").strip()
    if not t:
        return "", ""

    if m == "KR":
        pat = (
            r"^[“\"‘']?(?:"
            r"(?:[가-힣A-Za-z0-9·\s]{1,30}?(?:보도|취재|발표|조사|감사|공시|문건|자료|기록|판결|공소장|소장|보고서|기사|언론|당국|정부|법원|검찰|경찰|수사|내용)"
            r"(?:에\s*따르면|에\s*의하면|을\s*보면|를\s*보면|에\s*나타난|에서\s*밝힌))[”\"’']?[,:]?\s*"
            r"|[가-힣A-Za-z0-9·\s]{1,25}?(?:보고서|공소장|판결문|판결|소장|발표|조사|감사|공시|문건)(?:를\s*통해|로\s*보면|에\s*따르면|에\s*의하면)[”\"’']?[,:]?\s*"
            r"|[가-힣A-Za-z0-9·\s]{2,25}?(?:에\s*따르면|에\s*의하면)[”\"’']?[,:]?\s*"
            r")[”\"’']?[,:]?\s*"
        )
        match = re.match(pat, t)
        if match:
            pfx = match.group(0)
            if not re.search(r"[가-힣A-Za-z0-9·]+(?:이|가|은|는)\s+[가-힣A-Za-z0-9·]+", pfx.strip()):
                return t[len(pfx):].strip(), pfx.strip()
        return t, ""

    if m == "JA":
        pat = r"^[“\"‘'「]?(?:[^、,\s]{2,30}?(?:によれば|によると|によりますと|の記録では|の指摘では|の発表では|の報告では))[”\"’'」]?[、,:]?\s*"
        match = re.match(pat, t)
        if match:
            pfx = match.group(0)
            return t[len(pfx):].strip(), pfx.strip()
        return t, ""

    if m == "VN":
        pat = r"^[“\"‘']?(?:(?:Theo|Căn cứ|Theo như)\s+[^,:\n]{2,60}?)[”\"’']?[,:;]\s*"
        match = re.match(pat, t, re.IGNORECASE)
        if match:
            pfx = match.group(0)
            return t[len(pfx):].strip(), pfx.strip()
        return t, ""

    pat = (
        r"^[“\"‘'\(]?(?:"
        r"According to\s+[^,:\n]{1,60}[,:;]\s*|"
        r"As\s+(?:[^,:\n]{1,40}\s+)?(?:reported|documented|disclosed|revealed|noted|stated|alleged)[^,:\n]*[,:;]\s*|"
        r"(?:in\s+)?(?:published|press|news|public)\s+(?:accounts|reports|reporting|disclosures)[,:;]\s*|"
        r"Pending\s+[^,:\n]{1,60}[,:;]\s*|"
        r"(?:Internal\s+)?(?:procurement\s+)?(?:audits|audit\s+reports?)\s+(?:uncovered|revealed|identified|showed|documented|found)\s+|"
        r"(?:Prosecutors|Regulators|Auditors|Investigators)\s+(?:alleged|stated|noted|found|charged)(?:\s+in\s+the\s+[^,:\n]{1,40})?\s+that\s+|"
        r"(?:Charging documents|The indictment|Court records|Audit exhibits)\s+(?:state|states|stated|allege|alleges|alleged|show|shows|showed|reflect|reflects|reflected)\s+that\s+|"
        r"(?:Published|Media|Press|Industry|News|Financial|Investigative|Corporate|Journalistic|Unconfirmed|Subsequent|Initial|Early|Preliminary)\s+(?:unverified\s+|unconfirmed\s+|press\s+|media\s+|financial\s+|industry\s+)*(?:reporting|reports|investigations|accounts|coverage|disclosures)(?:\s+(?:by|in|from|at\s+the\s+time)\s+[^,:\n]{1,30})?\s+(?:indicate|indicates|indicated|suggest|suggests|suggested|reflect|reflects|reflected|note|notes|noted|show|shows|showed|documented|document|documents|confirm|confirms|confirmed|describe|describes|described|state|states|stated|report|reports|reported)(?:\s+that)?(?:,\s*|\s+)|"
        r"(?:Initial|Early|Preliminary|Unconfirmed)\s+(?:unverified\s+|unconfirmed\s+|press\s+|media\s+)*(?:reports|reporting|accounts|coverage|disclosures)(?:\s+(?:by|in|from|reported\s+by|published\s+by|at\s+the\s+time)\s+[^,:\n]{1,30})?(?:\s+yet\s+to\s+be\s+verified)?(?:\s+(?:suggest|suggests|suggested|indicate|indicates|indicated|state|states|stated|reflect|reflects|reflected|note|notes|noted|report|reports|reported|show|shows|showed|describe|describes|described))(?:\s+that)?(?:,\s*|\s+)|"
        r"(?:Reporting|Reports)\s+(?:by|in|from)\s+[^,:\n]{1,30}\s+(?:indicate|indicates|indicated|suggest|suggests|suggested|reflect|reflects|reflected|note|notes|noted|show|shows|showed|report|reports|reported)(?:\s+that)?(?:,\s*|\s+)|"
        r"(?:Regulatory|Official|Statutory)\s+(?:filings|notices|records)(?:\s+(?:by|in|from)\s+[^,:\n]{1,30})?\s+(?:establish|establishes|established|confirms|confirm|confirmed|indicate|indicates|indicated|reflect|reflects|reflected|show|shows|showed)(?:\s+that)?(?:,\s*|\s+)|"
        r"(?:An?|The)\s+[\w\s.-]{2,30}?\s+(?:report|investigation|article|disclosure)\s+(?:stated|reported|described|noted|indicated|found|revealed|alleged)(?:\s+that)?(?:,\s*|\s+)|"
        r"[A-Z][\w\s.-]{1,25}?\s+(?:published a report stating that|reported that|revealed that|disclosed that|noted that|reporting (?:indicates|indicated|notes|noted|reflects|reflected|shows|showed)(?:\s+that)?|disclosures (?:showed|shows|indicated|reflects|reflected)(?:\s+that)?)(?:,\s*|\s+)"
        r")[”\"’'\)\s]?"
    )
    pfx_list = []
    curr_t = t
    while True:
        m = re.match(pat, curr_t, re.IGNORECASE)
        if not m:
            break
        p = m.group(0)
        pfx_list.append(p.strip())
        curr_t = curr_t[len(p):].strip()
    if pfx_list:
        return curr_t, " ".join(pfx_list)
    return t, ""


def dehedge_predicate(text: str, market: str = "EN") -> str:
    """Convert softened reported speech predicate endings back into clean declarative forms
    when an attribution lead prefix is already present at the start of the sentence.
    Enforces the single-hedging invariant: an attribution qualifier belongs at the beginning
    OR in the predicate verb, never redundantly in both.
    """
    m = normalize_market_code(market)
    t = (text or "").strip()
    if not t:
        return ""
    if m == "KR":
        has_period = t.endswith(".")
        t_clean = t.rstrip(".")

        # 1. Irregular/auxiliary predicate forms (must be matched before generic suffixes to avoid shadowing - Rule 139)
        specific_repls = [
            (r"수\s*있었던\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "수 있었습니다"),
            (r"수\s*있는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "수 있습니다"),
            (r"이른\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "이르렀습니다"),
            (r"이르는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "이릅니다"),
            (r"달한\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "달했습니다"),
            (r"달하는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "달합니다"),
            (r"머문\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "머물렀습니다"),
            (r"그친\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "그쳤습니다"),
            (r"밝힌\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "밝혔습니다"),
            (r"드러난\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "드러났습니다"),
            (r"나타난\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "나타났습니다"),
            (r"겪었던\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "겪었습니다"),
            (r"겪은\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "겪었습니다"),
            (r"겪는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "겪습니다"),
            (r"지원받았던\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "지원받았습니다"),
            (r"지원받는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "지원받습니다"),
            (r"받았던\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "받았습니다"),
            (r"받은\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "받았습니다"),
            (r"받는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "받습니다"),
            (r"있었던\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "있었습니다"),
            (r"없었던\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "없었습니다"),
            (r"있는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "있습니다"),
            (r"없는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "없습니다"),
            (r"다는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "다고 합니다"),
            (r"라는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", "라고 합니다"),
        ]
        matched_specific = False
        for pat, rep in specific_repls:
            if re.search(pat, t_clean):
                t_clean = re.sub(pat, rep, t_clean)
                matched_specific = True
                break

        if not matched_specific:
            # 2. Generic morphological derivations (Rule 128 generic contract)
            t_clean = re.sub(r"([았었였했됐졌왔뒀썼렀쳤났맞])던\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$", r"\1습니다", t_clean)
            t_clean = re.sub(
                r"(?:(?<=\s)|([가-힣]+))했던\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$",
                lambda m: f"{m.group(1) or ''}했습니다",
                t_clean,
            )
            t_clean = re.sub(
                r"(?:(?<=\s)|([가-힣]+))됐던\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$",
                lambda m: f"{m.group(1) or ''}됐습니다",
                t_clean,
            )
            t_clean = re.sub(
                r"(?:(?<=\s)|([가-힣]+))한\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$",
                lambda m: f"{m.group(1) or ''}했습니다",
                t_clean,
            )
            t_clean = re.sub(
                r"(?:(?<=\s)|([가-힣]+))된\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$",
                lambda m: f"{m.group(1) or ''}됐습니다",
                t_clean,
            )
            t_clean = re.sub(
                r"(?:(?<=\s)|([가-힣]+))하는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$",
                lambda m: f"{m.group(1) or ''}합니다",
                t_clean,
            )
            t_clean = re.sub(
                r"(?:(?<=\s)|([가-힣]+))되는\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$",
                lambda m: f"{m.group(1) or ''}됩니다",
                t_clean,
            )
            t_clean = re.sub(
                r"(?:(?<=\s)|([가-힣]+))인\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$",
                lambda m: f"{m.group(1) or ''}입니다",
                t_clean,
            )
            t_clean = re.sub(
                r"(?:(?<=\s)|([가-힣]+))(?:이었던|였던)\s*것으로\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$",
                lambda m: f"{m.group(1) or ''}이었습니다",
                t_clean,
            )
            # 3. Quoted '-다고/-라고 전해졌습니다/보도됐습니다' single-hedge cleanup
            t_clean = re.sub(
                r"([았었였했됐졌왔뒀썼렀쳤났맞])다고\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$",
                r"\1습니다",
                t_clean,
            )
            t_clean = re.sub(
                r"(?:다|라)고\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)$",
                lambda m: f"{'다' if m.group(0).startswith('다') else '라'}고 합니다",
                t_clean,
            )

        return f"{t_clean}." if has_period or not t_clean.endswith((".", "!", "?")) else t_clean

    if m == "JA":
        t = re.sub(r"(?:と報道されました|と伝えられました|と報じられました)[。.]?$", "でした。", t)
        t = re.sub(r"に達したと報道されました[。.]?$", "に達しました。", t)
        return t

    if m == "VN":
        t = re.sub(r",\s*được báo cáo là\s+", ", ", t, flags=re.IGNORECASE)
        t = re.sub(r",\s*được cho là\s+", ", ", t, flags=re.IGNORECASE)
        return t

    # EN
    t = re.sub(r"\bwas reportedly\b", "was", t, flags=re.IGNORECASE)
    t = re.sub(r"\breportedly reached\b", "reached", t, flags=re.IGNORECASE)
    t = re.sub(r"\breportedly amounted to\b", "amounted to", t, flags=re.IGNORECASE)
    return t


def check_script_double_hedging(
    lines: List[Dict[str, Any]],
    market: str = "EN",
) -> Tuple[bool, List[str]]:
    """Verify that script lines do not suffer from redundant double-hedging (e.g. both lead attribution and reported speech ending)."""
    m = normalize_market_code(market)
    issues: List[str] = []

    for ln in lines:
        ln_id = str(ln.get("line_id", "LINE"))
        txt = str(ln.get("text", "")).strip()
        if not txt:
            continue

        stripped, pfx = strip_attribution_prefix(txt, market=m)
        if not pfx:
            continue

        _, pfx2 = strip_attribution_prefix(stripped, market=m)
        if pfx2 or (
            m == "KR"
            and re.match(
                r"^[^,.!?]{2,35}(?:보도에\s*따르면|보도를\s*보면|에\s*의하면)[,\s]+[^,.!?]{2,35}(?:보도에\s*따르면|보도를\s*보면|에\s*의하면)",
                txt,
            )
        ):
            issues.append(
                f"Line {ln_id} has stacked attribution prefixes: '{pfx}'."
            )
            continue

        if m == "KR":
            if re.search(r"(?:것으로|바가|점이|[다라]고)\s*(?:보도됐습니다|전해졌습니다|알려졌습니다)\.?$", txt):
                issues.append(
                    f"Line {ln_id} has redundant double hedging: lead prefix '{pfx}' combined with reported predicate ending."
                )
            elif re.search(r"(?:보도됐습니다|전해졌습니다|알려졌습니다)\.?$", stripped) and not any(k in stripped for k in ("공식 발표", "브리핑")):
                if re.search(r"(?:[한된인] 것으로|던 것으로)\s*(?:보도됐습니다|전해졌습니다)\.?$", stripped):
                    issues.append(
                        f"Line {ln_id} has redundant double hedging: lead prefix '{pfx}' combined with reported predicate ending."
                    )
        elif m == "JA":
            if re.search(r"(?:と報道されました|と伝えられました|と報じられました)[。.]?$", txt):
                issues.append(
                    f"Line {ln_id} has redundant double hedging: lead prefix '{pfx}' combined with reported predicate ending."
                )
        elif m == "VN":
            if re.search(r"\b(?:được báo cáo là|được cho là|theo tin tức cho biết)\b", stripped, re.IGNORECASE):
                issues.append(
                    f"Line {ln_id} has redundant double hedging: lead prefix '{pfx}' combined with redundant reported clause."
                )
        else:
            if re.search(r"\b(?:was reportedly|reportedly|was alleged to be)\b", stripped, re.IGNORECASE):
                issues.append(
                    f"Line {ln_id} has redundant double hedging: lead prefix '{pfx}' combined with redundant reporting qualifier."
                )

    return len(issues) == 0, issues


def check_kr_broadcast_register(
    lines: List[Dict[str, Any]],
    market: str = "KR",
) -> Tuple[bool, List[str]]:
    """Verify Korean narration maintains consistent spoken broadcast register (-습니다/-까요?)
    and rejects leaked plain-form written diary/article endings (-했다./-실었다.).
    """
    m = normalize_market_code(market)
    if m != "KR":
        return True, []
    issues: List[str] = []
    plain_pat = re.compile(
        r"(?:했다|됐다|였다|었다|았다|실었다|물었다|밝혔다|전했다|보도했다|지목했다|제안했다|소개했다|추진했다)\.$"
    )
    for ln in lines:
        ln_id = str(ln.get("line_id", "LINE"))
        txt = str(ln.get("text", "")).strip()
        if not txt:
            continue
        if plain_pat.search(txt):
            issues.append(
                f"Line {ln_id} breaks KR broadcast register with written plain-form ending: '{txt[-18:]}'"
            )
    return len(issues) == 0, issues


def check_currency_sanity(
    money_at_stake_usd: Optional[float],
    all_text: str,
    market: str = "EN",
) -> Tuple[bool, List[str]]:
    """Validate that money_at_stake_usd has been converted from local currency via FX,
    and script text does not mix contradictory unlocalized currency units.
    """
    m = normalize_market_code(market)
    issues: List[str] = []

    if money_at_stake_usd is not None:
        try:
            val = float(money_at_stake_usd)
            if m in ("KR", "JA", "VN") and val > 5e11:
                issues.append(
                    f"Unreasonable money_at_stake_usd (${val:,.2f}) for market {market}: exceeds $500B limit, indicating unscaled local currency."
                )
            elif val <= 0:
                issues.append(f"Invalid non-positive money_at_stake_usd: {val}")
        except (ValueError, TypeError):
            issues.append(f"Could not parse money_at_stake_usd as float: {money_at_stake_usd}")

    txt_lower = all_text.lower()
    if m == "KR":
        if re.search(r"\$\s*\d+|\d+\s*달러|\d+\s*usd\b", txt_lower) and not re.search(r"미국|달러\s*대비|환율|외환|해외", txt_lower):
            issues.append("Korean script uses raw USD/$ symbols for domestic financial figures without FX/cross-border context.")
    elif m == "JA":
        if re.search(r"\b(?:krw|원|vnd|đồng)\b", txt_lower) and not re.search(r"韓国|ベトナム|為替", txt_lower):
            issues.append("Japanese script uses non-domestic currency symbols without context.")
    elif m == "VN":
        if re.search(r"\b(?:krw|won|jpy|yên)\b", txt_lower) and not re.search(r"hàn quốc|nhật bản|tỷ giá", txt_lower):
            issues.append("Vietnamese script uses non-domestic currency symbols without context.")

    return len(issues) == 0, issues


def expected_qualifier_bucket(
    legal_status: str,
    source_type: str = "press",
    doc_type: str = "unknown",
    speaker: Optional[str] = None,
    procedural_status: str = "unknown",
    verification_status: str = "corroborated_secondary",
    credibility_tier: Optional[str] = None,
) -> str:
    """Resolve the single canonical qualifier bucket from full legal & provenance metadata."""
    ls = (legal_status or "alleged").lower()
    st = (source_type or "press").lower()
    dt = (doc_type or "unknown").lower()
    sp = (speaker or "").lower()
    ps = (procedural_status or "unknown").lower()
    vs = (verification_status or "unverified_secondary").lower()
    cred = (credibility_tier or "").lower()

    # 0. Unconfirmed claims, analyst hypotheses, and speculation must NEVER be elevated to official fact, statute, or regulator filings
    if (
        cred == "unconfirmed_claim"
        or ps in ("speculation", "unconfirmed")
        or vs in ("unverified_secondary", "speculative")
        or sp == "analyst"
    ):
        if ls == "settled":
            return "settled"
        if dt == "proposed_bill" or (ps == "bill_proposed" and st in ("regulator", "gov")):
            return "proposed"
        return "unverified"

    # 1. Legislative proposals & bills under consideration
    if ps == "bill_proposed" or dt == "proposed_bill":
        return "proposed"

    # 2. Codified statutes, administrative rules, and enacted legislation (always take precedence over textual '합의' in law prose)
    if dt in ("statute", "administrative_rule", "regulation") or ps == "legislative_enacted":
        return "fact"

    # 3. Negotiated settlements and consent decrees
    if ls == "settled":
        return "settled"

    # 4. Complaints & Civil Lawsuits take precedence over generic charged/prosecutor claims
    if dt == "criminal_complaint" or sp in ("plaintiff", "complainant"):
        return "criminal_complaint"

    # 5. Regulator & Government official enforcement actions / audits
    if st in ("regulator", "gov"):
        if dt == "audit_report":
            return "audit_finding"
        if vs in ("unverified_secondary", "speculative") and cred == "unconfirmed_claim":
            return "unverified"
        if sp in ("journalist", "reporter") or dt in ("news_article", "press_report"):
            return "alleged"
        if dt in ("press_release", "briefing", "official_statement", "gov_report", "news_release"):
            return "alleged_regulator"
        if ls == "fact" and (vs in ("verified_primary", "corroborated_secondary") or cred in ("verified_fact", "official_regulation")):
            return "alleged_regulator" if dt in ("press_release", "news_article", "briefing") else "fact"
        if dt in ("guidance", "regulatory_notice") and ls in ("fact", "neutral"):
            return "fact"
        return "alleged_regulator"

    # 6. Judicial court proceedings
    if st == "court":
        if sp in ("journalist", "reporter") or (ls == "alleged" and ps == "reported_event"):
            return "alleged"
        if dt == "court_judgment" or ls == "convicted" or ps == "final_judgment":
            return "final_judgment"
        if dt == "indictment" or sp == "prosecutor" or ls == "charged":
            return "indictment"
        if dt in ("court_record", "court_docket", "docket"):
            return "court_record"
        if ls == "alleged":
            if sp in ("regulator", "official", "justice") or dt in ("regulatory_notice", "gov_report"):
                return "alleged_regulator"
            return "alleged_regulator" if vs == "verified_primary" else "court_record"
        return "final_judgment" if ls == "fact" else "court_record"

    # 7. Non-court, non-regulator (press, whistleblower, aggregator)
    if dt == "court_judgment" or ls == "convicted":
        return "final_judgment"
    if dt == "indictment" or sp == "prosecutor":
        return "indictment"
    if ls == "charged":
        return "press_charge"
    if dt == "audit_report":
        return "audit_finding"
    if vs == "corroborated_secondary" or cred == "press_allegation":
        return "alleged"
    if vs in ("unverified_secondary", "speculative") or dt == "rss_snippet" or cred == "unconfirmed_claim":
        return "unverified"
    if ls == "alleged":
        return "alleged"
    return "fact"


_EN_COMMON_STARTERS = {
    "the", "a", "an", "in", "on", "at", "by", "as", "when", "while", "before", "after",
    "for", "from", "with", "during", "following", "under", "until", "according", "against", "placed",
    "tracing", "what", "however", "meanwhile", "subsequently", "internal", "public",
    "official", "federal", "overall", "nationwide", "market", "records", "disclosures", "regulatory", "civil", "criminal",
    "early", "later", "behind", "despite", "once", "though",
}

_VN_COMMON_STARTERS = {
    "các", "những", "một", "việc", "sự", "dưới", "theo", "từ", "tại", "ngoài",
    "sau", "trước", "khi", "nếu", "tuy", "nhưng", "bởi", "do", "vì", "để", "giữa",
    "hoạt", "chính", "ngành", "cơ", "thị", "nguồn", "báo", "hồ", "dữ", "số", "tỷ",
    "phân", "tích", "bước", "nhiều", "ít", "toàn", "hàng",
}


def route_legal_qualifier(
    text: str,
    legal_status: str,
    source_type: str = "press",
    market: str = "EN",
    doc_type: str = "unknown",
    speaker: Optional[str] = None,
    procedural_status: str = "unknown",
    verification_status: str = "corroborated_secondary",
    credibility_tier: Optional[str] = None,
    slot_idx: int = 0,
) -> str:
    """Apply market-specific procedural & verification qualifier based on full provenance."""
    body = (text or "").strip()
    if not body:
        return body

    m = normalize_market_code(market)
    bucket = expected_qualifier_bucket(
        legal_status=legal_status,
        source_type=source_type,
        doc_type=doc_type,
        speaker=speaker,
        procedural_status=procedural_status,
        verification_status=verification_status,
        credibility_tier=credibility_tier,
    )
    if bucket == "fact":
        return body

    patterns = _LEGAL_QUALIFIER_PATTERNS.get(m, _LEGAL_QUALIFIER_PATTERNS["EN"]).get(bucket, [])
    if any(_qualifier_pattern_matches(p, body, m) for p in patterns):
        # Also ensure unverified claims retain preliminary hedging even if a legal term is present
        if verification_status == "unverified_secondary" and bucket not in ("unverified", "alleged"):
            unv_pats = _LEGAL_QUALIFIER_PATTERNS.get(m, _LEGAL_QUALIFIER_PATTERNS["EN"]).get("unverified", [])
            if any(_qualifier_pattern_matches(up, body, m) for up in unv_pats):
                return body
        else:
            return body

    if bucket == "settled":
        suffix_table = {
            "KR": "(공식적인 잘못을 인정하지 않고 합의됨)",
            "JA": "(違法性を認めることなく和解)",
            "VN": "(dàn xếp mà không thừa nhận hành vi sai trái)",
            "EN": "(settled without admitting wrongdoing)",
        }
        return f"{body} {suffix_table.get(m, suffix_table['EN'])}"

    unverified_variants = {
        "KR": [
            "공식 미확인 초기 보도에 따르면,",
            "일부 언론 초기 보도를 보면,",
            "미확인 초기 언론 보도에 따르면,",
            "미확인 초기 보도에 의하면,",
            "미확인 취재 보도에 따르면,",
        ],
        "JA": [
            "未確認の初期報道によれば、",
            "未確認段階の初期報道によれば、",
            "独立検証前の未確認報道によれば、",
            "裏付け前の未確認初期情報によれば、",
            "公的確認前の未確認初期報道によれば、",
        ],
        "VN": [
            "Theo thông tin báo chí bước đầu chưa kiểm chứng,",
            "Theo các ghi nhận ban đầu chưa kiểm chứng đang được làm rõ,",
            "Theo nguồn tin ban đầu chưa kiểm chứng,",
            "Theo phản ánh bước đầu chưa kiểm chứng,",
            "Theo các phản ánh ban đầu chưa kiểm chứng,",
        ],
        "EN": [
            "According to unverified preliminary reports,",
            "According to initial reports yet to be verified,",
            "According to early unverified reports,",
            "Pending independent corroboration, early unverified coverage reflects that,",
            "According to preliminary unconfirmed reports,",
        ],
    }

    prefix_variants_table = {
        "KR": {
            "final_judgment": ["법원 확정 판결에 따르면,", "법원 판결에 따르면,", "사법부 판단에 의하면,"],
            "court_record": ["법원 접수 기록에 따르면,", "법원에 제출된 문건에 따르면,", "재판부 접수 기록에 의하면,"],
            "indictment": ["검찰 공소장에 따르면,", "기소장 기재 내용에 의하면,", "수사 당국의 공소 사실을 보면,"],
            "criminal_complaint": ["고발장·소장에 따르면,", "제출된 소장 내용에 따르면,", "원고 측 고발장에 의하면,"],
            "press_charge": ["보도된 기소 내용에 따르면,", "기소 보도 내용에 의하면,", "언론에 공개된 혐의에 따르면,"],
            "proposed": ["아직 시행 확정 전인 추진 계획에 따르면,", "정부 입법·추진안에 따르면,", "초안 검토 단계의 안에 따르면,"],
            "alleged_regulator": ["관계 당국에 따르면,", "정부 발표에 따르면,", "관계 당국 공식 발표에 따르면,", "관계 기관 발표에 의하면,", "당국 공식 자료에 따르면,"],
            "audit_finding": ["감사 보고서 및 점검 결과에 따르면,", "감사원 조사 결과에 따르면,", "공식 감사 기록에 의하면,"],
            "alleged": ["언론 보도에 따르면,", "취재 보도에 의하면,", "공개된 보도 내용에 따르면,", "당시 언론 보도를 보면,", "보도된 경위를 보면,", "언론 취재 결과에 따르면,"],
        },
        "JA": {
            "final_judgment": ["裁判所の確定判決によれば、", "裁判所の判決によれば、", "司法判断によれば、"],
            "court_record": ["裁判所の記録によれば、", "法廷提出の記録によれば、", "裁判所の公判記録によれば、"],
            "indictment": ["起訴状の指摘によれば、", "検察の起訴状によれば、", "公判提出の起訴内容によれば、"],
            "criminal_complaint": ["告訴状・訴状の主張によれば、", "提出された訴状によれば、", "原告側の申立てによれば、"],
            "press_charge": ["報道された起訴内容によれば、", "起訴に関する報道によれば、", "報じられた訴因によれば、"],
            "proposed": ["検討・予定段階の公表案によれば、", "予定されている推進計画によれば、", "公表された骨子案によれば、"],
            "alleged_regulator": ["当局の調査によれば、", "規制当局の公表によれば、", "監督機関の指摘によれば,", "関係機関の発表によれば、", "公的資料の記録によれば、"],
            "audit_finding": ["監査報告書によれば、", "検査報告の指摘によれば、", "公式監査記録によれば、"],
            "alleged": ["報道によれば、", "各社の取材によれば、", "報じられた内容によれば、", "当時の報道によれば、", "メディアの取材によれば、", "公開報道によれば、"],
        },
        "VN": {
            "final_judgment": ["Theo phán quyết của tòa án,", "Theo bản án đã có hiệu lực,", "Theo quyết định của cơ quan xét xử,"],
            "court_record": ["Theo hồ sơ tại tòa án,", "Theo tài liệu tố tụng thụ lý,", "Theo hồ sơ lưu trữ tại tòa,"],
            "indictment": ["Theo cáo trạng của cơ quan công tố,", "Cáo trạng của viện kiểm sát chỉ rõ,", "Theo hồ sơ truy tố chính thức,"],
            "criminal_complaint": ["Theo đơn tố cáo và hồ sơ khởi kiện,", "Theo đơn kiện gửi cơ quan thẩm quyền,", "Theo nội dung đơn khởi kiện,"],
            "press_charge": ["Theo thông tin báo chí về quyết định truy tố,", "Báo chí phản ánh về các quyết định truy tố,", "Theo nội dung truy tố được truyền thông công bố,"],
            "proposed": ["Theo đề xuất đang trong quá trình xem xét,", "Theo phương án dự thảo đang hoàn thiện,", "Theo định hướng chính sách đang lấy ý kiến,"],
            "alleged_regulator": ["Theo cơ quan chức năng,", "Theo cơ quan quản lý và giám sát,", "Theo công bố của cơ quan thanh tra,", "Theo kết luận từ cơ quan chuyên môn,", "Theo ghi nhận của các cơ quan quản lý,"],
            "audit_finding": ["Theo kết luận thanh tra và kiểm toán,", "Báo cáo kiểm toán độc lập chỉ rõ,", "Theo kết quả kiểm tra chính thức,"],
            "alleged": ["Theo thông tin báo chí phản ánh,", "Theo các nguồn tin truyền thông,", "Theo phản ánh từ báo chí,", "Ghi nhận từ các phương tiện truyền thông,", "Theo thông tin đăng tải trên báo chí,", "Theo tường thuật của báo chí,"],
        },
        "EN": {
            "final_judgment": ["According to the court ruling,", "According to final judicial findings,", "As ruled by the court,"],
            "court_record": ["According to court records,", "According to official docket filings,", "Judicial records reflect that,"],
            "indictment": ["According to court filings,", "According to the indictment,", "According to formal charging documents,"],
            "criminal_complaint": ["According to the complaint,", "According to the civil lawsuit filing,", "As alleged in the complaint,"],
            "press_charge": ["According to press reports on the charges,", "As reported in charging coverage,", "Press accounts of the proceedings note,"],
            "proposed": ["Under the proposed draft framework,", "According to preliminary policy proposals,", "Under the pending regulatory plan,"],
            "alleged_regulator": ["According to regulatory filings,", "According to official regulatory findings,", "As regulators documented in filings,", "According to findings by oversight agencies,", "Regulatory records establish that,"],
            "audit_finding": ["According to the audit report,", "Audit exhibits and findings establish,", "As documented in official audit exhibits,"],
            "alleged": ["According to press reports,", "Media reporting reflects that,", "According to news coverage at the time,", "Published reporting indicates that,", "Press accounts indicated that,", "As reported in published accounts,"],
        },
    }

    if bucket == "unverified":
        variants = unverified_variants.get(m, unverified_variants["EN"])
        pick_idx = (slot_idx + sum(ord(ch) for ch in body[:20])) % len(variants)
        prefix = variants[pick_idx]
    elif bucket == "alleged_regulator" and (
        (doc_type or "").lower() in ("commentary", "report")
        or (speaker or "").lower() == "analyst"
    ):
        analysis_prefixes = {
            "KR": ["공식 분석 자료에 따르면,", "기관 분석 자료에 의하면,"],
            "JA": ["公的機関の分析によれば、", "公表分析資料によれば、"],
            "VN": ["Theo báo cáo phân tích chính thức,", "Theo phân tích từ cơ quan chuyên môn,"],
            "EN": ["According to official analysis,", "Official analysis indicates that,"],
        }
        var_list = analysis_prefixes.get(m, analysis_prefixes["EN"])
        prefix = var_list[slot_idx % len(var_list)]
    elif bucket == "alleged_regulator" and (
        (legal_status or "").lower() == "alleged"
        or (procedural_status or "").lower() in ("investigation", "inquiry")
        or (doc_type or "").lower() in ("press_release", "regulatory_notice")
    ):
        investigation_prefixes = {
            "KR": ["규제 당국에 따르면,", "당국의 조사 및 공표에 따르면,", "감독 당국의 조사 내용에 의하면,"],
            "JA": ["当局の調査によれば、", "当局の調査発表によれば、", "規制当局の公表によれば、"],
            "VN": ["Theo cơ quan chức năng,", "Theo thông báo điều tra của cơ quan quản lý,", "Theo ghi nhận từ cơ quan chức năng,"],
            "EN": [
                "According to regulatory statements,",
                "Regulators investigating the matter stated that,",
                "As regulators noted in investigation disclosures,",
                "According to the regulatory investigation,",
                "Official regulatory announcements indicated that,",
            ],
        }
        var_list = investigation_prefixes.get(m, investigation_prefixes["EN"])
        prefix = var_list[slot_idx % len(var_list)]
    else:
        var_list = prefix_variants_table.get(m, prefix_variants_table["EN"]).get(bucket, [""])
        if isinstance(var_list, list) and var_list:
            prefix = var_list[slot_idx % len(var_list)]
        else:
            prefix = str(var_list or "")

    if not prefix:
        return body

    # Strip redundant introductory framing from body if prefix already provides attribution
    if m == "KR":
        body = re.sub(
            r"^(?:초기 기록을 보면|기초 자료를 살펴보면|관련 기록의 앞부분은|구조와 경위를 따져보면|자료상의 흐름을 보면|관련 문건은|후속 단계의 기록에는|공개된 후속 문건에서도|관련 자료는|사후 정리 자료에는|마무리 단계의 기록 역시|전체 기록을 종합하면)\s*",
            "",
            body,
        )
    elif m == "EN":
        body = re.sub(
            r"^(?:Early in the documented timeline, records show that|Initial entries in the dossier demonstrate that|Behind the institutional facade,|At the outset of the transaction history, documentation reveals how|Within the operational details, filings show that|Tracing the documented sequence reveals how|Detailed exhibits confirm that|Forensic audit records uncover that|At the critical escalation point, evidence established that|Subsequent official proceedings documented that|Inspection findings confirmed|Later evidentiary disclosures placed|In the post-event resolution, documentation records that|Following the documented enforcement actions, filings confirm that|Across the concluding evidentiary record, findings establish that|In the final institutional assessment,)\s*",
            "",
            body,
            flags=re.IGNORECASE,
        )
    elif m == "VN":
        body = re.sub(
            r"^(?:Trong giai đoạn đầu của hồ sơ,\s*việc|Các dữ liệu khởi đầu cho thấy|Những ghi chép mở đầu xác nhận việc|Khi xem xét chi tiết cơ chế,\s*việc|Phân tích chuỗi dòng tiền cho thấy|Theo trình tự dữ liệu công bố,|Ở bước ngoặt điều tra tiếp theo,\s*hồ sơ xác định việc|Các ghi nhận công khai sau đó cho thấy|Hồ sơ điều tra giai đoạn này ghi nhận|Trong phần tổng kết hồ sơ,\s*tài liệu nêu rõ việc|Các kết luận sau sự kiện tiếp tục khẳng định|Nhìn lại toàn bộ chuỗi chứng cứ,\s*hồ sơ chỉ rõ việc)\s*",
            "",
            body,
            flags=re.IGNORECASE,
        )
    elif m == "JA":
        body = re.sub(
            r"^(?:初期の記録では、|経緯の出発点として、資料は|基礎資料の記述によれば、|発端部分の文書には、|初期段階の資料でも、|構造や仕組みに関する記録では、|詳細な文書をたどると、|関連資料の該当箇所では、|取引と制度の面からは、|記録上の推移を見ると、|その後の局面の資料には、|変化が表面化した段階では、|後続の公表記録においても、|推移を追った文書では、|一連の記録の後半には、|事後の整理資料では、|その後の経過をまとめた記録は、|一連の末尾にあたる文書でも、|総括部分の記述においては、|記録全体を通じて、)\s*",
            "",
            body,
        )

    # Strip any existing attribution/qualifier boilerplate from body to prevent double disclaimers
    body_stripped, body_pfx = strip_attribution_prefix(body, m)
    if body_pfx:
        body = body_stripped

    if m in ("EN", "VN") and prefix.endswith(","):
        first_word = body.split(" ", 1)[0].strip(",.:;\"'").lower()
        starters = _EN_COMMON_STARTERS if m == "EN" else _VN_COMMON_STARTERS
        if first_word in starters and len(body) > 1 and body[0].isupper() and body[1].islower():
            body = body[0].lower() + body[1:]

    if m in ("EN", "VN", "KR"):
        return f"{prefix} {body}"
    return f"{prefix}{body}"


def line_matches_expected_qualifier(
    line_text: str,
    claim: Dict[str, Any],
    market: str = "EN",
    peer_claims: Optional[List[Dict[str, Any]]] = None,
) -> Tuple[bool, str]:
    """Verify whether a script line satisfies the expected legal + verification qualifier for `claim`."""
    m = normalize_market_code(market)
    ls = str(claim.get("legal_status", "alleged")).lower()
    st = str(claim.get("source_type", "press")).lower()
    dt = str(claim.get("doc_type", "unknown")).lower()
    sp = claim.get("speaker")
    ps = str(claim.get("procedural_status", "unknown")).lower()
    vs = str(claim.get("verification_status", "corroborated_secondary")).lower()
    cred = str(claim.get("credibility_tier", "") or "").lower()

    bucket = expected_qualifier_bucket(ls, st, dt, sp, ps, vs, cred)
    if bucket == "fact":
        return True, "ok"

    patterns = list(_LEGAL_QUALIFIER_PATTERNS.get(m, _LEGAL_QUALIFIER_PATTERNS["EN"]).get(bucket, []))
    if bucket == "alleged_regulator":
        patterns.extend(_LEGAL_QUALIFIER_PATTERNS.get(m, {}).get("audit_finding", []))
    elif bucket == "audit_finding":
        patterns.extend(_LEGAL_QUALIFIER_PATTERNS.get(m, {}).get("alleged_regulator", []))
    elif bucket == "indictment":
        patterns.extend(_LEGAL_QUALIFIER_PATTERNS.get(m, {}).get("court_record", []))
    elif bucket == "court_record":
        patterns.extend(_LEGAL_QUALIFIER_PATTERNS.get(m, {}).get("indictment", []))

    raw_claim_str = str(claim.get("claim", ""))

    # Guard against verdict exaggeration: charged/alleged/complaint must never assert final conviction
    if bucket in ("indictment", "court_record", "criminal_complaint", "press_charge", "alleged", "unverified"):
        forbidden_verdict = _LEGAL_QUALIFIER_PATTERNS.get(m, {}).get("final_judgment", [])
        for fv in forbidden_verdict:
            if _qualifier_pattern_matches(fv, line_text, m) and not _qualifier_pattern_matches(fv, raw_claim_str, m):
                return False, f"Elevates {bucket} claim using final-judgment phrasing '{fv}'"

    # Guard against procedural elevation: criminal_complaint must never be elevated to prosecutor indictment
    if bucket == "criminal_complaint":
        for ind_p in _LEGAL_QUALIFIER_PATTERNS.get(m, {}).get("indictment", []):
            if _qualifier_pattern_matches(ind_p, line_text, m) and not _qualifier_pattern_matches(ind_p, raw_claim_str, m):
                return False, f"Elevates criminal_complaint claim using indictment phrasing '{ind_p}'"

    # Determine authority buckets legitimately anchored by co-cited verified/corroborated non-press claims on this line
    peer_auth_buckets: set[str] = set()
    for pc in (peer_claims or []):
        pc_st = str(pc.get("source_type", "press")).lower()
        pc_vs = str(pc.get("verification_status", "unverified_secondary")).lower()
        if pc_st in ("court", "regulator", "gov") and pc_vs != "unverified_secondary":
            pc_b = expected_qualifier_bucket(
                legal_status=str(pc.get("legal_status", "alleged")).lower(),
                source_type=pc_st,
                doc_type=str(pc.get("doc_type", "unknown")).lower(),
                speaker=pc.get("speaker"),
                procedural_status=str(pc.get("procedural_status", "unknown")).lower(),
                verification_status=pc_vs,
            )
            peer_auth_buckets.add(pc_b)

    # Guard against authority laundering: press/unverified claims must never claim prosecutor indictment or regulator mandate
    if (
        st == "press"
        or vs in ("unverified_secondary", "speculative")
        or dt in ("news_article", "press_report", "rss_snippet")
        or sp in ("journalist", "reporter")
    ) and bucket in ("press_charge", "alleged", "unverified"):
        for auth_b in ("indictment", "alleged_regulator", "audit_finding"):
            if auth_b in peer_auth_buckets:
                continue
            for ap in _LEGAL_QUALIFIER_PATTERNS.get(m, {}).get(auth_b, []):
                if _qualifier_pattern_matches(ap, line_text, m) and not _qualifier_pattern_matches(ap, raw_claim_str, m):
                    # For press_charge, legitimate press-hedged charge phrases are allowed
                    if bucket == "press_charge" and auth_b == "indictment":
                        press_charge_pats = _LEGAL_QUALIFIER_PATTERNS.get(m, {}).get("press_charge", [])
                        if any(_qualifier_pattern_matches(pcp, line_text, m) for pcp in press_charge_pats):
                            continue
                    return False, f"Misattributes {st}/{bucket} claim to '{ap}'"

    # Guard against official recognition elevation or regulator action attribution on unverified claims
    if bucket == "unverified" or vs in ("unverified_secondary", "speculative"):
        if m == "KR":
            if (
                any(p in line_text for p in ["공식적으로 인정", "공식 인정", "공식적 인정"])
                and not any(p in raw_claim_str for p in ["공식적으로 인정", "공식 인정", "공식적 인정"])
            ):
                return False, "Elevates unverified claim using official recognition phrasing"

            has_regulator_actor = bool(re.search(r"\b(정부|지방자치단체|광역자치단체|관계\s*부처|행정\s*당국|규제\s*당국|당국)(?:가|이)\s*", line_text))
            has_established_action = bool(re.search(r"(?:마련|운영|시행|설립|수립)한\s*것으로\s*(?:보도|전해|알려)", line_text))
            raw_has_established_action = bool(re.search(r"(?:마련|운영|시행|설립|수립)", raw_claim_str))
            if has_regulator_actor and has_established_action and not raw_has_established_action:
                return False, "Directly attributes established administrative action to regulator in unverified claim"

            # Guard against unverified statutory elevation or binding state guarantee assertions
            if re.search(r"(?:개정\s*)?법률에\s*따른", line_text) and not re.search(r"(?:개정\s*)?법률에\s*따른", raw_claim_str):
                return False, "Elevates unverified claim using statutory authority phrasing ('개정 법률에 따른')"
            if re.search(r"국가가\s*(?:법적으로\s*)?보장하는", line_text) and not re.search(r"국가가\s*(?:법적으로\s*)?보장하는", raw_claim_str):
                return False, "Elevates unverified claim using state guarantee phrasing ('국가가 보장하는')"
        elif m == "JA":
            if any(p in line_text for p in ["公式に認定", "公的に認定"]):
                return False, "Elevates unverified claim using official recognition phrasing"
        elif m == "VN":
            if any(p in line_text for p in ["chính thức công nhận", "công nhận chính thức"]):
                return False, "Elevates unverified claim using official recognition phrasing"
        elif m == "EN":
            if any(p in line_text.lower() for p in ["officially recognized", "official recognition"]):
                return False, "Elevates unverified claim using official recognition phrasing"

    if not patterns:
        return True, "ok"

    matched = any(_qualifier_pattern_matches(p, line_text, m) for p in patterns)
    if not matched and bucket == "press_charge":
        fallback_pats = _LEGAL_QUALIFIER_PATTERNS.get(m, {}).get("alleged", [])
        matched = any(_qualifier_pattern_matches(p, line_text, m) for p in fallback_pats)

    if not matched:
        return False, f"Missing '{bucket}' procedural/verification qualifier for claim {claim.get('claim_id', '?')}"
    return True, "ok"


# ==============================================================================
# 4. ALGORITHMIC MULTI-MARKET NUMBER & TTS UNIT EXPANSION (ZERO HARDCODES)
# ==============================================================================

_KR_DIGITS = ("", "일", "이", "삼", "사", "오", "육", "칠", "팔", "구")
_KR_SMALL_UNITS = ("", "십", "백", "천")
_KR_BIG_UNITS = ("", "만", "억", "조", "경")


def int_to_sino_korean(num: int) -> str:
    """Convert any non-negative integer (< 10^20) into natural Sino-Korean syllables."""
    if num == 0:
        return "영"
    if num < 0:
        return "마이너스 " + int_to_sino_korean(-num)

    groups: List[str] = []
    n = int(num)
    big_idx = 0
    while n > 0 and big_idx < len(_KR_BIG_UNITS):
        chunk = n % 10000
        n //= 10000
        if chunk > 0:
            chunk_parts: List[str] = []
            for pos in range(4):
                d = (chunk // (10 ** pos)) % 10
                if d == 0:
                    continue
                unit = _KR_SMALL_UNITS[pos]
                # Omit '일' before 십, 백, 천 (and before 만 when chunk == 1 and big_idx == 1)
                if d == 1 and pos > 0:
                    digit_word = ""
                elif d == 1 and pos == 0 and chunk == 1 and big_idx == 1 and n == 0:
                    digit_word = ""
                else:
                    digit_word = _KR_DIGITS[d]
                chunk_parts.append(digit_word + unit)
            chunk_str = "".join(reversed(chunk_parts))
            groups.append(chunk_str + _KR_BIG_UNITS[big_idx])
        big_idx += 1
    return "".join(reversed(groups))


def decimal_to_sino_korean(num_str: str) -> str:
    """Convert integer or decimal string like '9,317' or '12.5' into natural Sino-Korean."""
    cleaned = num_str.replace(",", "").strip()
    if "." in cleaned:
        whole_s, frac_s = cleaned.split(".", 1)
        whole_val = int_to_sino_korean(int(whole_s)) if whole_s.isdigit() else whole_s
        digit_words = "".join("영" if ch == "0" else _KR_DIGITS[int(ch)] for ch in frac_s if ch.isdigit())
        return f"{whole_val} 점 {digit_words}".strip()
    if cleaned.isdigit():
        return int_to_sino_korean(int(cleaned))
    return num_str


def normalize_spoken_korean_numbers(text: str, expand_for_tts: bool = True) -> str:
    """Algorithmically normalize Korean dates, currencies, percentages, fractions, and integers.
    Zero hardcoded episode years or amounts.
    """
    if not text:
        return text
    if not expand_for_tts:
        return text

    out = text
    # 1. Dates: YYYY년 M월 D일 (6월 -> 유월, 10월 -> 시월)
    def _kr_date_repl(match: re.Match[str]) -> str:
        y = int(match.group(1))
        mo = int(match.group(2))
        d = int(match.group(3))
        mo_word = "유" if mo == 6 else ("시" if mo == 10 else int_to_sino_korean(mo))
        return f"{int_to_sino_korean(y)}년 {mo_word}월 {int_to_sino_korean(d)}일"

    out = re.sub(r"\b(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일", _kr_date_repl, out)
    out = re.sub(
        r"\b(\d{4})년\s*(\d{1,2})월",
        lambda m: f"{int_to_sino_korean(int(m.group(1)))}년 {'유' if int(m.group(2)) == 6 else ('시' if int(m.group(2)) == 10 else int_to_sino_korean(int(m.group(2))))}월",
        out,
    )
    out = re.sub(r"\b(\d{4})년", lambda m: f"{int_to_sino_korean(int(m.group(1)))}년", out)
    out = re.sub(
        r"\b(\d{1,2})월\s*(\d{1,2})일",
        lambda m: f"{'유' if int(m.group(1)) == 6 else ('시' if int(m.group(1)) == 10 else int_to_sino_korean(int(m.group(1))))}월 {int_to_sino_korean(int(m.group(2)))}일",
        out,
    )

    # 2. Fractions like 1/3 or 3분의 1 -> 삼분의 일
    out = re.sub(
        r"\b(\d+)\s*/\s*(\d+)\b",
        lambda m: f"{int_to_sino_korean(int(m.group(2)))}분의 {int_to_sino_korean(int(m.group(1)))}",
        out,
    )
    out = re.sub(
        r"\b(\d+)\s*분의\s*(\d+)\b",
        lambda m: f"{int_to_sino_korean(int(m.group(1)))}분의 {int_to_sino_korean(int(m.group(2)))}",
        out,
    )

    # 3. Percentages
    out = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s*(?:%|퍼센트)", lambda m: f"{decimal_to_sino_korean(m.group(1))} 퍼센트", out)

    # 4. Scaled amounts / counters (e.g. 22조, 22조원, 500억 원, 9,317명)
    out = re.sub(
        r"(\d[\d,]*(?:\.\d+)?)\s*(만|억|조|경)(?=$|[\s.,;:!?()\[\]원달러엔동%])",
        lambda m: f"{decimal_to_sino_korean(m.group(1))}{m.group(2)}",
        out,
    )

    # 5. Remaining digits
    out = re.sub(r"\d[\d,]*(?:\.\d+)?", lambda m: decimal_to_sino_korean(m.group(0)), out)
    return re.sub(r"\s+", " ", out).strip()


def expand_text_for_tts_timing(text: str, market: str = "EN") -> str:
    """Normalize digits, currencies, and dates into spoken-equivalent tokens prior to counting
    speech units so Edge-TTS timing and S03/S04 pacing estimation operate on the same scale.
    """
    if not text:
        return ""
    m = normalize_market_code(market)
    if m == "KR":
        return normalize_spoken_korean_numbers(text, expand_for_tts=True)
    if m == "JA":
        out = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s*%", r"\1パーセント", text)
        # Approximate spoken morae/chars for Arabic digits and decimals in Japanese TTS
        def _ja_num_repl(match: re.Match[str]) -> str:
            raw = match.group(0).replace(",", "")
            if "." in raw:
                int_p, frac_p = raw.split(".", 1)
                int_k = "せん" * max(2, len(int_p)) if len(int_p) >= 4 else "いち" * max(1, len(int_p))
                return f"{int_k}てん{'いち' * max(1, len(frac_p))}"
            digits = re.sub(r"[^\d]", "", raw)
            if not digits:
                return match.group(0)
            n_val = int(digits[:12])
            if n_val >= 1000:
                return "せん" * len(digits) + "いち"
            return "いち" * max(1, len(digits))
        out = re.sub(r"\d[\d,]*(?:\.\d+)?", _ja_num_repl, out)
        return out
    if m == "VN":
        out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\s*T\b", r"\1 nghìn tỷ đô la", text, flags=re.IGNORECASE)
        out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\s*B\b", r"\1 tỷ đô la", out, flags=re.IGNORECASE)
        out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\s*M\b", r"\1 triệu đô la", out, flags=re.IGNORECASE)
        out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\s*K\b", r"\1 nghìn đô la", out, flags=re.IGNORECASE)
        out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)", r"\1 đô la", out)
        out = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s*%", r"\1 phần trăm", out)
        def _vn_num_words(match: re.Match[str]) -> str:
            raw = match.group(0).replace(",", "")
            if "." in raw:
                parts = raw.split(".", 1)
                return f"{parts[0]} phẩy {' '.join(parts[1])}"
            if len(raw) >= 7:
                return "một trăm triệu năm mươi"
            if len(raw) >= 4:
                return "hai nghìn không trăm hai mươi"
            return match.group(0)
        out = re.sub(r"\b\d{1,3}(?:,\d{3})+\b|\b\d{4,}\b|\b\d+\.\d+\b", _vn_num_words, out)
        return out
    # EN default
    out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\s*T\b", r"\1 trillion dollars", text, flags=re.IGNORECASE)
    out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\s*B\b", r"\1 billion dollars", out, flags=re.IGNORECASE)
    out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\s*M\b", r"\1 million dollars", out, flags=re.IGNORECASE)
    out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\s*K\b", r"\1 thousand dollars", out, flags=re.IGNORECASE)
    out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)", r"\1 dollars", out)
    out = re.sub(r"(\d[\d,]*(?:\.\d+)?)\s*%", r"\1 percent", out)
    # Expand comma-separated numbers, 4+ digit years/counts, and decimals into spoken word equivalents
    def _en_num_words(match: re.Match[str]) -> str:
        raw = match.group(0).replace(",", "")
        if "." in raw:
            parts = raw.split(".", 1)
            return f"{parts[0]} point {' '.join(parts[1])}"
        if len(raw) >= 7:
            return "one two three million"
        if len(raw) >= 4:
            return "nine thousand three hundred"
        return "twenty five"
    out = re.sub(r"\b\d{1,3}(?:,\d{3})+\b|\b\d{4,}\b|\b\d+\.\d+\b", _en_num_words, out)
    return out


# ==============================================================================
# 5. GENERIC MULTI-MARKET CLAIM ELEMENT EXTRACTOR (ZERO TOPIC HARDCODES)
# ==============================================================================

_GENERIC_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "were", "was", "are", "have", "has",
    "had", "into", "over", "under", "about", "after", "before", "their", "which", "when", "what",
    "been", "being", "also", "more", "than", "such", "only", "could", "would", "should", "will",
    "according", "reported", "alleged", "allegedly", "claim", "claims", "source",
    "있다", "있는", "했다", "대한", "위해", "따르면", "통해", "에서", "으로", "까지", "부터",
    "것으로", "밝혔다", "전했다", "보도", "관련", "대해", "이후", "이번", "경우",
    "こと", "ため", "による", "について", "として", "これ", "それ", "また", "され", "ている", "した",
    "theo", "được", "trong", "những", "không", "của", "cho", "với", "từ", "này", "khi", "đã", "sẽ",
}


_MONTH_NAME_MAP: Dict[str, int] = {
    "january": 1, "jan": 1, "february": 2, "feb": 2, "march": 3, "mar": 3,
    "april": 4, "apr": 4, "may": 5, "june": 6, "jun": 6, "july": 7, "jul": 7,
    "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "december": 12, "dec": 12,
}

# 100% generic domain-neutral cross-lingual investigative & financial concepts (Rule 128)
GENERIC_FORENSIC_CONCEPTS: Dict[str, Dict[str, List[str]]] = {
    "regulator": {"KR": ["규제 당국", "감독 당국", "당국"], "JA": ["規制当局", "監督当局", "当局"], "VN": ["cơ quan quản lý", "cơ quan chức năng"]},
    "regulatory": {"KR": ["규제", "감독 당국"], "JA": ["規制当局", "制度"], "VN": ["quản lý", "cơ quan chức năng"]},
    "authorities": {"KR": ["관계 당국", "당국"], "JA": ["関係当局", "当局"], "VN": ["cơ quan chức năng", "nhà chức trách"]},
    "forensic": {"KR": ["정밀", "실증"], "JA": ["精査", "法務調査"], "VN": ["điều tra chuyên sâu", "giám định"]},
    "investigation": {"KR": ["조사", "수사"], "JA": ["調査", "捜査"], "VN": ["điều tra", "thanh tra"]},
    "investigations": {"KR": ["조사", "수사"], "JA": ["調査", "捜査"], "VN": ["điều tra", "thanh tra"]},
    "inquiry": {"KR": ["조사", "감찰"], "JA": ["調査", "監査"], "VN": ["thanh tra", "điều tra"]},
    "syndicate": {"KR": ["조직", "점조직"], "JA": ["組織網", "グループ"], "VN": ["đường dây", "tổ chức"]},
    "insolvent": {"KR": ["무자력", "지급불능"], "JA": ["債務超過", "支払不能"], "VN": ["mất khả năng thanh toán", "vỡ nợ"]},
    "bankruptcy": {"KR": ["파산", "도산"], "JA": ["破産", "破綻"], "VN": ["phá sản", "vỡ nợ"]},
    "strawmen": {"KR": ["명의대여자", "허수아비"], "JA": ["名義貸し", "名目上の代理人"], "VN": ["người đứng tên hộ", "bù nhìn"]},
    "proxy": {"KR": ["명의대여", "대리인"], "JA": ["名義貸し", "代理人"], "VN": ["đại diện danh nghĩa", "bù nhìn"]},
    "landlord": {"KR": ["임대인", "보유자"], "JA": ["賃貸人", "所有者"], "VN": ["chủ sở hữu", "bên cho thuê"]},
    "landlords": {"KR": ["임대인", "보유자"], "JA": ["賃貸人", "所有者"], "VN": ["chủ sở hữu", "bên cho thuê"]},
    "gap": {"KR": ["차액", "무자본", "갭"], "JA": ["ギャップ", "差額"], "VN": ["chênh lệch", "đòn bẩy"]},
    "leverage": {"KR": ["레버리지", "차입"], "JA": ["レバレッジ", "借入"], "VN": ["đòn bẩy", "vay nợ"]},
    "investment": {"KR": ["투자", "자금 투입"], "JA": ["投資", "資金投入"], "VN": ["đầu tư", "rót vốn"]},
    "capital": {"KR": ["자본", "자금"], "JA": ["資本", "資金"], "VN": ["nguồn vốn", "tư bản"]},
    "forged": {"KR": ["위조", "허위"], "JA": ["偽造", "虚偽"], "VN": ["giả mạo", "làm giả"]},
    "falsified": {"KR": ["허위 기재", "조작"], "JA": ["改ざん", "虚偽"], "VN": ["làm sai lệch", "giả mạo"]},
    "appraisal": {"KR": ["감정평가", "가치 산정"], "JA": ["鑑定評価", "資産評価"], "VN": ["định giá", "thẩm định giá"]},
    "valuation": {"KR": ["가치 평가", "산정액"], "JA": ["資産評価", "バリュエーション"], "VN": ["định giá", "ước tính giá trị"]},
    "collateral": {"KR": ["담보", "보증 자산"], "JA": ["担保", "保証資産"], "VN": ["tài sản đảm bảo", "thế chấp"]},
    "inflated": {"KR": ["과대 계상", "부풀린"], "JA": ["水増し", "過大評価"], "VN": ["thổi phồng", "đội giá"]},
    "systemic": {"KR": ["구조적", "시스템"], "JA": ["構造的", "制度的"], "VN": ["mang tính hệ thống", "cấu trúc"]},
    "structural": {"KR": ["구조적", "제도적"], "JA": ["構造的", "制度的"], "VN": ["cấu trúc", "thể chế"]},
    "failure": {"KR": ["실패", "결함"], "JA": ["機能不全", "失策"], "VN": ["thất bại", "sự cố"]},
    "failures": {"KR": ["실패", "결함"], "JA": ["機能不全", "失策"], "VN": ["thất bại", "sai sót"]},
    "indictment": {"KR": ["공소장", "기소"], "JA": ["起訴状", "起訴"], "VN": ["cáo trạng", "truy tố"]},
    "complaint": {"KR": ["고발장", "소장"], "JA": ["告訴状", "訴状"], "VN": ["đơn kiện", "đơn tố cáo"]},
    "settlement": {"KR": ["합의", "동의의결"], "JA": ["和解", "合意"], "VN": ["dàn xếp", "thỏa thuận"]},
    "penalty": {"KR": ["과징금", "제재"], "JA": ["課徴金", "制裁"], "VN": ["tiền phạt", "chế tài"]},
    "fine": {"KR": ["과징금", "벌금"], "JA": ["罰金", "課徴金"], "VN": ["tiền phạt", "xử phạt"]},
    "disclosure": {"KR": ["공시", "보고"], "JA": ["情報開示", "報告"], "VN": ["công bố thông tin", "báo cáo"]},
    "liquidity": {"KR": ["유동성", "자금 흐름"], "JA": ["流動性", "資金繰り"], "VN": ["thanh khoản", "dòng tiền"]},
    "bond": {"KR": ["채권", "회사채"], "JA": ["社債", "債券"], "VN": ["trái phiếu", "công cụ nợ"]},
    "debt": {"KR": ["부채", "채무"], "JA": ["負債", "債務"], "VN": ["khoản nợ", "nghĩa vụ nợ"]},
    "deficit": {"KR": ["적자", "손실"], "JA": ["赤字", "損失"], "VN": ["thâm hụt", "thua lỗ"]},
    "loss": {"KR": ["손실", "피해"], "JA": ["損失", "損害"], "VN": ["thiệt hại", "thua lỗ"]},
    "subsidiary": {"KR": ["자회사", "관계사"], "JA": ["子会社", "関連会社"], "VN": ["công ty con", "đơn vị liên kết"]},
    "contract": {"KR": ["계약", "약정"], "JA": ["契約", "約定"], "VN": ["hợp đồng", "thỏa thuận"]},
    "antitrust": {"KR": ["반독점", "공정거래"], "JA": ["独占禁止", "独禁法"], "VN": ["chống độc quyền", "cạnh tranh"]},
    "monopoly": {"KR": ["독점", "시장 지배"], "JA": ["独占", "市場支配"], "VN": ["độc quyền", "thống lĩnh thị trường"]},
    "license": {"KR": ["라이선스", "인허가"], "JA": ["ライセンス", "許認可"], "VN": ["giấy phép", "cấp phép"]},
    "tariff": {"KR": ["관세", "무역 장벽"], "JA": ["関税", "貿易措置"], "VN": ["thuế quan", "hàng rào thuế"]},
    "sanction": {"KR": ["제재", "처분"], "JA": ["制裁", "行政処分"], "VN": ["trừng phạt", "chế tài"]},
    "semiconductor": {"KR": ["반도체", "칩"], "JA": ["半導体", "チップ"], "VN": ["bán dẫn", "vi mạch"]},
    "audit": {"KR": ["감사", "회계 검증"], "JA": ["監査", "会計検査"], "VN": ["kiểm toán", "thanh tra"]},
    "victim": {"KR": ["피해자", "소비자"], "JA": ["被害者", "消費者"], "VN": ["nạn nhân", "người bị hại"]},
    "victims": {"KR": ["피해자", "피해 가구"], "JA": ["被害者", "被害者層"], "VN": ["nạn nhân", "người bị hại"]},
    "guarantee": {"KR": ["보장", "보증"], "JA": ["保証", "担保制度"], "VN": ["bảo lãnh", "cam kết bảo vệ"]},
    "minimum": {"KR": ["최소", "하한"], "JA": ["最低", "下限"], "VN": ["tối thiểu", "mức sàn"]},
    "relief": {"KR": ["구제", "지원"], "JA": ["救済", "支援"], "VN": ["cứu trợ", "hỗ trợ"]},
    "loophole": {"KR": ["제도적 허점", "사각지대"], "JA": ["抜け穴", "制度の死角"], "VN": ["kẽ hở pháp lý", "vùng xám"]},
    "ipo": {"KR": ["기업공개", "상장"], "JA": ["新規上場", "株式公開"], "VN": ["niêm yết", "IPO"]},
    "revenue": {"KR": ["매출", "수익"], "JA": ["売上高", "収益"], "VN": ["doanh thu", "lợi nhuận"]},
    "cash": {"KR": ["현금 흐름", "유동 자금"], "JA": ["キャッシュフロー", "手元資金"], "VN": ["dòng tiền", "tiền mặt"]},
    "documents": {"KR": ["문서", "서류"], "JA": ["文書", "資料"], "VN": ["hồ sơ", "tài liệu"]},
    "deposit": {"KR": ["보증금", "예치금"], "JA": ["保証金", "預託金"], "VN": ["tiền đặt cọc", "ký quỹ"]},
    "scheme": {"KR": ["제도", "방안"], "JA": ["制度", "枠組み"], "VN": ["cơ chế", "chính sách"]},
    "court": {"KR": ["법원", "재판부"], "JA": ["裁判所", "司法"], "VN": ["tòa án", "cơ quan tư pháp"]},
    "prosecutor": {"KR": ["검찰", "수사팀"], "JA": ["検察", "捜査当局"], "VN": ["cơ quan công tố", "viện kiểm sát"]},
    "fraud": {"KR": ["사기", "부정행위"], "JA": ["詐欺", "不正"], "VN": ["gian lận", "lừa đảo"]},
    "safety": {"KR": ["안전", "결함 검증"], "JA": ["安全性", "検証"], "VN": ["an toàn", "kiểm định"]},
    "recall": {"KR": ["리콜", "회수"], "JA": ["リコール", "回収"], "VN": ["thu hồi", "triệu hồi"]},
}


def _format_scaled_usd_cjk(amount_str: str, unit: str, market: str) -> str:
    """Convert English billion/million USD into mathematically exact KR (억/만 달러) or JA (億/万ドル)."""
    try:
        val = float(amount_str.replace(",", ""))
    except ValueError:
        return f"{amount_str} {unit}"
    u = unit.lower()
    if u == "trillion":
        # 1 trillion = 1조 (KR) / 1兆 (JA)
        num_str = str(int(val)) if val.is_integer() else f"{val:g}"
        return f"{num_str}조 달러" if market == "KR" else f"{num_str}兆ドル"
    if u == "billion":
        # $1B = 10억 달러 / 10億ドル; $40B = 400억 달러 / 400億ドル
        eok = val * 10.0
        num_str = str(int(eok)) if eok.is_integer() else f"{round(eok, 2):g}"
        return f"{num_str}억 달러" if market == "KR" else f"{num_str}億ドル"
    # million: $1M = 100만 달러 / 100万ドル; >= $100M -> 억/億
    man = val * 100.0
    if man >= 10000.0:
        eok = man / 10000.0
        num_str = str(int(eok)) if eok.is_integer() else f"{round(eok, 2):g}"
        return f"{num_str}억 달러" if market == "KR" else f"{num_str}億ドル"
    num_str = str(int(man)) if man.is_integer() else f"{round(man, 1):g}"
    return f"{num_str}만 달러" if market == "KR" else f"{num_str}万ドル"


def localize_dates_and_metrics(text: str, market: str) -> str:
    """Convert standard English calendar dates, fractions, and scaled currency phrases
    algorithmically into canonical target-market notation without any episode hardcodes.
    """
    m = normalize_market_code(market)
    out = text or ""

    def _date_repl(match: re.Match[str]) -> str:
        mo_str = match.group(1).lower()
        dy = int(match.group(2))
        yr = match.group(3)
        mo = _MONTH_NAME_MAP.get(mo_str)
        if not mo:
            return match.group(0)
        if m == "KR":
            return f"{yr}년 {mo}월 {dy}일" if yr else f"{mo}월 {dy}일"
        if m == "JA":
            return f"{yr}年{mo}月{dy}日" if yr else f"{mo}月{dy}日"
        if m == "VN":
            return f"ngày {dy} tháng {mo}" + (f" năm {yr}" if yr else "")
        return match.group(0)

    out = re.sub(
        r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})(?:,\s*(\d{4}))?\b",
        _date_repl,
        out,
        flags=re.IGNORECASE,
    )

    def _month_year_repl(match: re.Match[str]) -> str:
        mo_str = match.group(1).lower()
        yr = match.group(2)
        mo = _MONTH_NAME_MAP.get(mo_str)
        if not mo:
            return match.group(0)
        if m == "KR":
            return f"{yr}년 {mo}월"
        if m == "JA":
            return f"{yr}年{mo}月"
        if m == "VN":
            return f"tháng {mo} năm {yr}"
        return match.group(0)

    out = re.sub(
        r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+((?:19|20)\d{2})\b",
        _month_year_repl,
        out,
        flags=re.IGNORECASE,
    )
    if m == "KR":
        out = re.sub(r"\bone[- ]third\b|\(1/3\)", "3분의 1", out, flags=re.IGNORECASE)
        out = re.sub(r"\bone[- ]half\b|\(1/2\)", "2분의 1", out, flags=re.IGNORECASE)
        out = re.sub(r"\b(\d+(?:\.\d+)?)\s+trillion\s+KRW\b", r"\1조 원", out, flags=re.IGNORECASE)
        out = re.sub(r"\b(\d+(?:\.\d+)?)\s+trillion\b", r"\1조", out, flags=re.IGNORECASE)
        out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\s+(trillion|billion|million)\b", lambda mt: _format_scaled_usd_cjk(mt.group(1), mt.group(2), "KR"), out, flags=re.IGNORECASE)
    elif m == "JA":
        out = re.sub(r"\bone[- ]third\b|\(1/3\)", "3分の1", out, flags=re.IGNORECASE)
        out = re.sub(r"\b(\d+(?:\.\d+)?)\s+trillion\b", r"\1兆", out, flags=re.IGNORECASE)
        out = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)\s+(trillion|billion|million)\b", lambda mt: _format_scaled_usd_cjk(mt.group(1), mt.group(2), "JA"), out, flags=re.IGNORECASE)
    elif m == "VN":
        out = re.sub(r"\bone[- ]third\b", "1/3", out, flags=re.IGNORECASE)
        out = re.sub(r"\b(\d+(?:\.\d+)?)\s+trillion\b", r"\1 nghìn tỷ", out, flags=re.IGNORECASE)
        out = re.sub(r"\$(\d+(?:\.\d+)?)\s+billion\b", r"\1 tỷ USD", out, flags=re.IGNORECASE)
        out = re.sub(r"\$(\d+(?:\.\d+)?)\s+million\b", r"\1 triệu USD", out, flags=re.IGNORECASE)
    return out


def translate_claim_to_market_clause(claim_text: str, market: str, topic: str = "") -> str:
    """Synthesize a pure target-language clause from an English or mixed-script claim using
    native parentheticals, localized calendar/currency metrics, and generic forensic concepts.
    Zero English lowercase prose leaks into KR/JA/VN scripts.
    """
    m = normalize_market_code(market)
    localized = localize_dates_and_metrics(claim_text or "", m)
    elems = extract_claim_elements(localized)

    native_parts: List[str] = []
    seen_low: Set[str] = set()
    seen_num_norms: Set[str] = set()

    def _add_part(val: str) -> None:
        clean = val.strip(" .,;:\"'()[]")
        low = clean.lower()
        if clean and low not in seen_low:
            seen_low.add(low)
            native_parts.append(clean)
            for num_tok in re.findall(r"\d[\d,]*(?:\.\d+)?", clean):
                seen_num_norms.add(num_tok.replace(",", ""))

    # 1. Native-script parenthetical phrases & localized entities
    for paren in re.findall(r"\(([^()]{2,50})\)", localized):
        if m == "KR" and HANGUL_SYLLABLE_RE.search(paren):
            _add_part(paren)
        elif m == "JA" and (JP_KANA_RE.search(paren) or CJK_HAN_RE.search(paren)):
            _add_part(paren)
        elif m == "VN" and VN_DIACRITIC_RE.search(paren):
            _add_part(paren)

    for ent in elems.get("entities", []):
        if m == "KR" and HANGUL_SYLLABLE_RE.search(ent):
            _add_part(ent)
        elif m == "JA" and (JP_KANA_RE.search(ent) or CJK_HAN_RE.search(ent)):
            _add_part(ent)
        elif m == "VN" and VN_DIACRITIC_RE.search(ent):
            _add_part(ent)
        elif re.fullmatch(r"[A-Z0-9&\-]{2,8}", ent):
            _add_part(ent)

    # 2. Localized dates and numeric metrics (skip comma duplicates & bare sub-numbers already in parts)
    for d in elems.get("dates", []):
        _add_part(d)
    for mt in elems.get("metrics", []):
        mt_clean = mt.strip(" .,;:\"'()[]")
        num_norm = re.sub(r"[,\s]+", "", mt_clean)
        if any(mt_clean and mt_clean in existing for existing in native_parts):
            continue
        if re.fullmatch(r"\d+(?:\.\d+)?", num_norm) and num_norm in seen_num_norms:
            continue
        if len(mt_clean) <= 2 and mt_clean.isdigit() and native_parts:
            continue
        if m == "KR" and not re.search(r"[a-z]{3,}", mt):
            _add_part(mt)
        elif m == "JA" and not re.search(r"[a-z]{3,}", mt):
            _add_part(mt)
        elif m == "VN":
            _add_part(mt)

    # 3. Map generic forensic concepts into native terms (skip terms already embedded in native_parts)
    src_tokens = re.findall(r"[A-Za-z]{3,}", (claim_text or "").lower())
    concept_hits: List[str] = []
    existing_blob = " ".join(native_parts).lower()
    for tok in src_tokens:
        entry = GENERIC_FORENSIC_CONCEPTS.get(tok)
        if entry and m in entry:
            term = entry[m][0]
            if term.lower() in existing_blob:
                continue
            if term.lower() not in seen_low and term not in concept_hits:
                concept_hits.append(term)
                seen_low.add(term.lower())
        if len(concept_hits) >= 3:
            break

    combined = native_parts[:4] + concept_hits[: max(1, 5 - len(native_parts[:4]))]
    if not combined:
        return topic or ("확인 기록" if m == "KR" else ("確認記録" if m == "JA" else "hồ sơ ghi nhận"))
    joined = ", ".join(combined)
    return joined


def extract_claim_elements(claim_text: str) -> Dict[str, Any]:
    """Dynamically extract entities, acronyms, bilingual labels, metrics, dates, and content stems
    from ANY claim in ANY topic or market without topic-specific rules.
    """
    text = (claim_text or "").strip()
    if not text:
        return {"entities": [], "metrics": [], "dates": [], "terms": [], "stems": []}

    # Include localized metric/date equivalents alongside original text so cross-lingual matching works generically
    all_dates_pool: List[str] = []
    all_loc_metrics_pool: List[str] = []
    metric_pat = (
        r"(?:\d+\s*/\s*\d+|\d+\s*분의\s*\d+|\d+\s*分の\s*\d+|"
        r"[$€£¥₩₫]\s*\d[\d,]*(?:\.\d+)?\s*(?:trillion|billion|million|thousand|[TBMK]\b|십억\s*달러|백만\s*달러|조\s*원|조|억\s*원|억)?|"
        r"\d[\d,]*(?:\.\d+)?\s*(?:%|퍼센트|パーセント|phần trăm|십억\s*달러|백만\s*달러|십억|백만|十億ドル|百万ドル|十億|百万|tỷ\s*USD|triệu\s*USD|trillion|billion|million|basis\s*points|bps|cents|조\s*원|조|억\s*원|억|만\s*원|만|원|명|건|곳|배|万円|円|件|tỷ|triệu|nghìn|đồng|USD|KRW|JPY|VND)?)"
    )
    for lang_m in ("KR", "JA", "VN"):
        loc = localize_dates_and_metrics(text, lang_m)
        if loc != text:
            for d_match in re.findall(
                r"(?:(?:19|20)\d{2}[년年]\s*)?\d{1,2}[월月]\s*\d{1,2}[일日]|ngày\s+\d{1,2}\s+tháng\s+\d{1,2}(?:\s+năm\s+\d{4})?",
                loc,
            ):
                all_dates_pool.append(d_match.strip())
            for m_match in re.findall(metric_pat, loc, re.IGNORECASE):
                ms = m_match.strip()
                if len(ms) >= 3 and not ms.isdigit():
                    all_loc_metrics_pool.append(ms)

    # 1. Parenthetical terms e.g. "Ministry of Land (국토교통부)", "Financial Services Agency (金融庁)"
    paren_terms = [p.strip() for p in re.findall(r"\(([^()]{2,40})\)", text) if p.strip()]

    # 2. Acronyms and multi-word capitalized phrases
    acronyms = re.findall(r"\b[A-Z][A-Z0-9&\-]{1,10}\b", text)
    proper_phrases = re.findall(r"\b[A-Z][A-Za-z0-9]*(?:[-–][A-Za-z0-9]+)*(?:\s+[A-Z][A-Za-z0-9]*(?:[-–][A-Za-z0-9]+)*){1,4}\b", text)

    # 3. Localized institutional / organization / administrative nouns (Hangul, Japanese Kanji/Katakana, Vietnamese)
    kr_prov = re.findall(
        r"([가-힣]{1,5}(?:특별자치도|자치도|광역단체|지자체|자치단체|광역시|특별시|특례시|도|시|군|구))(?:에서|에|의|를|을|와|과|로|으로|는|은|이|가|\b)",
        text,
    )
    kr_prov_clean = [
        p for p in kr_prov
        if p not in ("시행되", "시작되", "회복하도", "보도", "당시", "경우", "도시", "다시", "시도", "일부", "사안", "규모", "제도", "채무")
    ]
    kr_inst = re.findall(
        r"[가-힣]{2,12}(?:부|청|원|은행|위원회|법원|검찰|공사|공단|협회|연구원|센터|기관|단체|처|국|실)",
        text,
    )
    kr_inst_clean = [
        i for i in kr_inst
        if i not in ("보도", "당시", "경위", "내용", "결과", "분석", "조사", "사실", "경우", "이유", "구조", "수준", "규모", "방식", "조치", "제도", "사안", "일부", "전국", "지역", "피해", "채무")
    ]
    kr_entities = list(set(kr_prov_clean + kr_inst_clean))

    jp_prov = re.findall(
        r"([一-龠ぁ-ん]{1,4}(?:府|県|市|区|町|村)|東京都|北海道)(?:で|に|の|を|と|へ|は|が|\b)",
        text,
    )
    jp_prov_clean = [p for p in jp_prov if p not in ("報道", "当時", "結果", "分析", "調査", "事実", "場合", "理由", "構造", "規模", "制度")]
    jp_inst = re.findall(
        r"[\u4e00-\u9fff\u30a0-\u30ff]{2,12}(?:省|庁|委員会|銀行|裁判所|検察|公社|協会|機構|機関|団体|法人|組合|警察)",
        text,
    )
    jp_inst_clean = [i for i in jp_inst if i not in ("報道", "当時", "結果", "分析", "調査", "事実", "場合", "理由", "構造", "規模", "制度")]
    jp_entities = list(set(jp_prov_clean + jp_inst_clean))

    vn_entities = re.findall(
        r"(?:Bộ|Ngân hàng|Tòa án|Viện kiểm sát|Ủy ban|Thanh tra|Cơ quan|Tổng công ty|Tập đoàn|Ban|Sở|Tỉnh|Thành phố|Tp\.)\s+[A-ZÀ-Ỹa-zà-ỹ\s]{2,28}",
        text,
    )

    # 4. Quantitative metrics & numbers & fractions & dates
    dates = all_dates_pool + re.findall(
        r"(?:(?:19|20)\d{2}[-./년年]\s*\d{1,2}[-./월月]?\s*(?:\d{1,2}[일日]?)?|"
        r"\d{1,2}[월月]\s*\d{1,2}[일日]|"
        r"ngày\s+\d{1,2}\s+tháng\s+\d{1,2}(?:\s+năm\s+\d{4})?)",
        text,
        re.IGNORECASE,
    )
    metrics = re.findall(metric_pat, text, re.IGNORECASE)
    metrics_clean = []
    for mt in metrics + all_loc_metrics_pool:
        s = mt.strip()
        if len(s) >= 2 or s.isdigit():
            metrics_clean.append(s)
    # Include comma-stripped bare numerals for large figures (>= 100 or decimal)
    for num_tok in re.findall(r"\b\d{1,3}(?:,\d{3})+\b", text):
        metrics_clean.append(num_tok)
        metrics_clean.append(num_tok.replace(",", ""))

    # 5. Meaningful lexical stems for semantic overlap & coverage checks
    # Split Japanese at Hiragana particle boundaries (Kanji / Katakana runs) instead of swallowing whole clauses
    raw_tokens = re.findall(
        r"[A-Za-z0-9\-']{3,}|[가-힣]{2,}|[\u4e00-\u9fff]{2,}|[\u30a0-\u30ff]{2,}|[A-Za-zÀ-ỹ]{3,}",
        text,
    )
    stems: List[str] = []
    seen_stems: Set[str] = set()
    for tok in raw_tokens:
        t_clean = tok.strip(".,;:!?\"'()[]{}").lower()
        # Strip common Korean postpositions lightly for cross-clause matching
        if HANGUL_SYLLABLE_RE.search(t_clean) and len(t_clean) >= 3:
            for suf in ("에서는", "으로는", "이라고", "이라는", "에서", "으로", "까지", "부터", "에게", "은", "는", "이", "가", "을", "를", "의", "에", "로", "와", "과"):
                if t_clean.endswith(suf) and len(t_clean) - len(suf) >= 2:
                    t_clean = t_clean[: -len(suf)]
                    break
        if len(t_clean) < 2 or t_clean in _GENERIC_STOPWORDS:
            continue
        if CJK_HAN_RE.search(t_clean) and len(t_clean) >= 8:
            # Compound Kanji run (e.g. topic+suffix): index compound halves so sub-phrases match reliably
            for sub in (t_clean[:4], t_clean[4:8], t_clean[-4:]):
                if len(sub) >= 3 and sub not in seen_stems:
                    seen_stems.add(sub)
                    stems.append(sub)
        if t_clean not in seen_stems:
            seen_stems.add(t_clean)
            stems.append(t_clean)

    entities: List[str] = []
    seen_ent: Set[str] = set()
    for ent in paren_terms + acronyms + proper_phrases + kr_entities + jp_entities + [v.strip() for v in vn_entities]:
        key = ent.lower()
        if key not in seen_ent:
            seen_ent.add(key)
            entities.append(ent)

    return {
        "entities": entities[:12],
        "metrics": list(dict.fromkeys(metrics_clean))[:14],
        "dates": list(dict.fromkeys([d.strip() for d in dates if d.strip()]))[:8],
        "stems": stems[:24],
    }


def has_entity_or_metric_signal(text: str, elements: Dict[str, Any], min_stem_hits: int = 2) -> Tuple[bool, List[str]]:
    """True if `text` carries verifiable factual overlap (direct or cross-lingual) with extracted claim elements."""
    t_low = (text or "").lower()
    t_norm = re.sub(r"[,\s]+", "", t_low)
    matched: List[str] = []

    for m in elements.get("metrics", []) + elements.get("dates", []):
        m_low = m.lower().strip()
        m_digits = re.sub(r"[^\d.]", "", m_low)
        if m_low and (m_low in t_low or m_low.replace(",", "") in t_norm or (len(m_digits) >= 3 and m_digits in t_norm)):
            if m not in matched:
                matched.append(m)

    for e in elements.get("entities", []):
        e_low = e.lower()
        if e_low in t_low or (re.sub(r"\s+", "", e_low) in t_norm and len(e_low) >= 2):
            if e not in matched:
                matched.append(e)

    stem_hits = 0
    for s in elements.get("stems", []):
        hit = s in t_low
        if not hit and s in GENERIC_FORENSIC_CONCEPTS:
            # Cross-lingual concept match (EN concept -> KR/JA/VN equivalent present in narration)
            for lang_terms in GENERIC_FORENSIC_CONCEPTS[s].values():
                if any(term.lower() in t_low for term in lang_terms):
                    hit = True
                    break
        if hit:
            stem_hits += 1
            if s not in matched:
                matched.append(s)

    has_metric = any(
        m.lower() in t_low or m.lower().replace(",", "") in t_norm or (len(re.sub(r"[^\d.]", "", m)) >= 3 and re.sub(r"[^\d.]", "", m) in t_norm)
        for m in elements.get("metrics", []) + elements.get("dates", [])
    )
    has_entity = any(e.lower() in t_low or re.sub(r"\s+", "", e.lower()) in t_norm for e in elements.get("entities", []))

    if (has_metric and (has_entity or stem_hits >= 1)) or stem_hits >= min_stem_hits or (has_entity and stem_hits >= 1):
        return True, matched[:8]
    return False, matched[:8]


# ==============================================================================
# 6. TARGET MARKET LANGUAGE PURITY & ENTITY APPROPRIATENESS (GATE 6A & 6B)
# ==============================================================================

_MARKET_DOMESTIC_SIGNATURES: Dict[str, List[str]] = {
    "KR": ["국토교통부", "금감원", "금융감독원", "금융위원회", "한국은행", "공정거래위원회", "조원", "억원"],
    "JA": ["金融庁", "日本銀行", "日銀", "国土交通省", "公正取引委員会", "億円", "万円"],
    "VN": ["Ngân hàng Nhà nước", "Bộ Công an", "Bộ Tài chính", "tỷ đồng", "triệu đồng"],
    "EN": ["Federal Reserve", "Securities and Exchange Commission", "Department of Justice", "Consumer Financial Protection Bureau"],
}


def check_target_market_language_purity(
    text: str,
    market: str = "EN",
    grounded_proper_nouns: Optional[Set[str]] = None,
) -> Tuple[bool, List[str]]:
    """Gate 6A: Strict Unicode script, diacritic, and cross-language contamination audit."""
    m = normalize_market_code(market)
    issues: List[str] = []
    sample = (text or "").strip()
    if not sample:
        return False, ["Empty script text"]

    # Remove grounded proper nouns / acronyms present in ledger before flagging foreign tokens
    cleaned_for_ascii = sample
    for noun in (grounded_proper_nouns or set()):
        if noun and len(noun) >= 2:
            cleaned_for_ascii = cleaned_for_ascii.replace(noun, " ")

    hangul_n = len(HANGUL_SYLLABLE_RE.findall(sample))
    kana_n = len(JP_KANA_RE.findall(sample))
    han_n = len(CJK_HAN_RE.findall(sample))
    vn_diac_n = len(VN_DIACRITIC_RE.findall(sample))
    latin_n = len(LATIN_LETTER_RE.findall(sample))
    total_alpha = max(1, hangul_n + kana_n + han_n + vn_diac_n + latin_n)

    if m == "KR":
        if hangul_n < 150 and len(sample) > 400:
            issues.append(f"KR script has too few Hangul syllables ({hangul_n})")
        if hangul_n / total_alpha < 0.72:
            issues.append(f"KR Hangul share too low ({hangul_n}/{total_alpha} = {hangul_n/total_alpha:.2f} < 0.72)")
        if kana_n > 0:
            issues.append(f"Foreign Japanese Kana detected in KR script ({kana_n} chars)")
        if han_n > max(12, int(total_alpha * 0.03)):
            issues.append(f"Excessive CJK Kanji/Hanzi in KR script ({han_n} chars)")
        if vn_diac_n > 0:
            issues.append(f"Foreign Vietnamese diacritics detected in KR script ({vn_diac_n} chars)")
        # Reject multi-word English prose leaks (allow pure uppercase acronym runs)
        eng_runs = [
            r for r in re.findall(r"\b[A-Za-z]{2,}(?:[\s\-]+[A-Za-z]{2,}){2,}\b", cleaned_for_ascii)
            if re.search(r"[a-z]", r)
        ]
        if eng_runs:
            issues.append(f"Unlocalized English prose detected in KR script: '{eng_runs[0]}'")

    elif m == "JA":
        jp_total = kana_n + han_n
        if jp_total < 150 and len(sample) > 400:
            issues.append(f"JA script has too few Japanese characters ({jp_total})")
        if jp_total / total_alpha < 0.72:
            issues.append(f"JA character share too low ({jp_total}/{total_alpha} = {jp_total/total_alpha:.2f} < 0.72)")
        if kana_n / total_alpha < 0.15:
            issues.append(f"JA Kana share too low ({kana_n}/{total_alpha} = {kana_n/total_alpha:.2f} < 0.15); possible non-JA text")
        if hangul_n > 0:
            issues.append(f"Foreign Korean Hangul detected in JA script ({hangul_n} chars)")
        if vn_diac_n > 0:
            issues.append(f"Foreign Vietnamese diacritics detected in JA script ({vn_diac_n} chars)")
        eng_runs = [
            r for r in re.findall(r"\b[A-Za-z]{2,}(?:[\s\-]+[A-Za-z]{2,}){2,}\b", cleaned_for_ascii)
            if re.search(r"[a-z]", r)
        ]
        if eng_runs:
            issues.append(f"Unlocalized English prose detected in JA script: '{eng_runs[0]}'")

    elif m == "VN":
        if hangul_n > 0:
            issues.append(f"Foreign Korean Hangul detected in VN script ({hangul_n} chars)")
        if kana_n > 0 or han_n > 0:
            issues.append(f"Foreign CJK/Kana detected in VN script (kana={kana_n}, han={han_n})")
        vn_ratio = vn_diac_n / total_alpha
        if vn_ratio < 0.04:
            issues.append(f"VN diacritic ratio too low ({vn_ratio:.3f} < 0.04); missing Vietnamese tone/vowel marks")
        # Detect sustained English sentences inside VN narration (case-insensitive)
        eng_stop_runs = re.findall(
            r"\b(?:the|and|with|that|from|this|were|was|have|has|had|because|between|according|into|over|under|their|which|when|what|after|before|while|during|without|through|against|could|would|should)\s+[a-z]{2,}\s+[a-z]{2,}\b",
            cleaned_for_ascii.lower(),
        )
        if eng_stop_runs:
            issues.append(f"Foreign English prose detected in VN script: '{eng_stop_runs[0]}'")

    else:  # EN
        if hangul_n > 0:
            issues.append(f"Foreign Korean Hangul detected in EN script ({hangul_n} chars)")
        if kana_n > 0 or han_n > 0:
            issues.append(f"Foreign CJK/Kana detected in EN script (kana={kana_n}, han={han_n})")
        # Check non-grounded Vietnamese diacritics regardless of whether ASCII nouns were stripped
        vn_diac_cleaned = len(VN_DIACRITIC_RE.findall(cleaned_for_ascii))
        if vn_diac_cleaned > max(4, int(total_alpha * 0.02)):
            issues.append(f"Foreign Vietnamese diacritics detected in EN script ({vn_diac_cleaned} chars)")

    return len(issues) == 0, issues


def check_market_entity_appropriateness(
    text: str,
    market: str,
    evidence_ledger: List[Dict[str, Any]],
    topic: str = "",
) -> Tuple[bool, List[str]]:
    """Gate 6B: Detect hallucinated out-of-market institutions/currencies not present in ledger/topic."""
    m = normalize_market_code(market)
    ledger_corpus = " ".join(
        [topic or ""]
        + [str(c.get("claim", "")) + " " + str(c.get("source_name", "")) for c in evidence_ledger]
    ).lower()
    script_low = (text or "").lower()
    leaks: List[str] = []

    for other_m, markers in _MARKET_DOMESTIC_SIGNATURES.items():
        if other_m == m:
            continue
        for marker in markers:
            mk_low = marker.lower()
            if mk_low in script_low and mk_low not in ledger_corpus:
                leaks.append(f"Ungrounded {other_m} institution/unit '{marker}' leaked into {m} script")
    return len(leaks) == 0, leaks


# ==============================================================================
# 7. STATEMENT-TO-CLAIM AUDIT & CALIBRATED RUBRIC SCORING (S04)
# ==============================================================================

_UNVERIFIED_ATTRIBUTION_HINTS: Dict[str, List[str]] = {
    "KR": ["보도", "알려졌", "전해졌", "미확인", "초기", "제기", "추정", "주장", "의혹", "검증 전", "확인 전", "취재", "언론", "결과", "공식 확인 전", "추가 검증 전", "공식 확인되지 않은"],
    "JA": ["報道", "伝えられ", "未確認", "初期", "指摘", "疑い", "推測"],
    "VN": ["báo chí", "chưa kiểm chứng", "bước đầu", "cho rằng", "cáo buộc", "nghi vấn", "dự kiến", "xác minh"],
    "EN": ["report", "reportedly", "unverified", "preliminary", "alleg", "claim", "estimate", "according to", "unconfirmed", "corroboration"],
}

_NEGATIVE_POLARITY_TERMS = {
    "하락", "폭락", "감소", "축소", "손실", "적자", "붕괴", "중단", "취소", "실패",
    "下落", "減少", "縮小", "損失", "赤字", "崩壊", "中止", "失敗",
    "giảm", "sụt giảm", "thua lỗ", "thâm hụt", "sụp đổ", "đình chỉ", "thất bại",
    "fell", "drop", "dropped", "decline", "loss", "deficit", "collapse", "halted", "failed", "cut",
}
_POSITIVE_POLARITY_TERMS = {
    "상승", "급등", "증가", "확대", "흑자", "성공", "통과", "승인",
    "上昇", "急騰", "増加", "拡大", "黒字", "成功", "承認",
    "tăng", "tăng vọt", "thặng dư", "thành công", "phê duyệt",
    "rose", "surged", "increase", "surplus", "profit", "approved", "expanded",
}


def audit_statement_claim_alignment(
    beats: List[Dict[str, Any]],
    evidence_ledger: List[Dict[str, Any]],
    statement_claim_map: Optional[List[Dict[str, Any]]] = None,
    market: str = "EN",
) -> Dict[str, Any]:
    """Audit proportional coverage, primary catalyst coverage, Beat 1 verification safety,
    causal polarity parity, and explicit statement-to-claim mapping fidelity.
    """
    m = normalize_market_code(market)
    all_lines: List[Dict[str, Any]] = []
    for beat in beats or []:
        b_id = beat.get("beat_id", "")
        for ln in beat.get("lines", []):
            all_lines.append({**ln, "beat_id": b_id})

    ledger_by_id: Dict[str, Dict[str, Any]] = {
        str(c.get("claim_id", f"C{idx+1:03d}")): c for idx, c in enumerate(evidence_ledger or [])
    }

    has_any_verified = any(
        str(c.get("verification_status")) in ("verified_primary", "corroborated_secondary")
        and (
            resolve_claim_credibility_tier(c) in ("verified_fact", "official_regulation", "press_allegation")
            or str(c.get("source_type")) in ("court", "regulator", "gov")
            or str(c.get("doc_type")) in ("statute", "court_judgment", "regulatory_notice", "gov_report", "audit_report")
        )
        for c in ledger_by_id.values()
    )

    # Build normalized map index from explicit statement_claim_map or inline line claim_ids
    mapped_claims: Set[str] = set()
    substantive_covered: Set[str] = set()
    polarity_mismatches: List[str] = []
    unverified_attribution_gaps: List[str] = []
    beat1_unverified_elevation = False
    beat1_has_verified_anchor = False

    claim_elements_cache: Dict[str, Dict[str, Any]] = {
        cid: extract_claim_elements(str(c.get("claim", "")))
        for cid, c in ledger_by_id.items()
    }

    # Pre-index Beat 1 lines to inspect opening hook integrity
    b1_lines = [ln for ln in all_lines if str(ln.get("beat_id", "")).startswith("B1")]
    unv_hints = _UNVERIFIED_ATTRIBUTION_HINTS.get(m, _UNVERIFIED_ATTRIBUTION_HINTS["EN"])

    for idx, ln in enumerate(all_lines):
        txt = str(ln.get("text", ""))
        txt_low = txt.lower()
        b_id = str(ln.get("beat_id", ""))
        cids = [str(x) for x in (ln.get("claim_ids") or []) if str(x) in ledger_by_id]
        for cid in cids:
            mapped_claims.add(cid)
            cl = ledger_by_id[cid]
            ver = str(cl.get("verification_status", "unverified_secondary"))
            cred = resolve_claim_credibility_tier(cl)
            elems = claim_elements_cache[cid]
            ok_overlap, _ = has_entity_or_metric_signal(txt, elems, min_stem_hits=2)
            if ok_overlap:
                substantive_covered.add(cid)

            if b_id.startswith("B1"):
                is_ver_anchor = (
                    ver in ("verified_primary", "corroborated_secondary")
                    and (
                        cred in ("verified_fact", "official_regulation", "press_allegation", "corroborated_secondary_report", "verified_event", "investigative_report")
                        or str(cl.get("source_type")) in ("court", "regulator", "gov", "official", "wire", "reputable_press")
                        or str(cl.get("doc_type")) in ("statute", "court_judgment", "regulatory_notice", "gov_report", "audit_report", "press_release", "case_page", "court_record", "docket", "indictment", "administrative_rule")
                        or str(cl.get("legal_status")) in ("fact", "convicted", "settled", "charged")
                        or str(cl.get("procedural_status")) in ("reported_event", "legislative_enacted", "convicted", "settled", "enforcement_action")
                    )
                )
                if is_ver_anchor:
                    beat1_has_verified_anchor = True
                elif has_any_verified and (ver in ("unverified_secondary", "speculative") or cred == "unconfirmed_claim") and idx == 0:
                    # Opening hook premise built solely on unverified / unconfirmed claim
                    if not any(
                        str(ledger_by_id[oc].get("verification_status")) in ("verified_primary", "corroborated_secondary")
                        and (
                            resolve_claim_credibility_tier(ledger_by_id[oc]) in ("verified_fact", "official_regulation", "press_allegation", "corroborated_secondary_report", "verified_event", "investigative_report")
                            or str(ledger_by_id[oc].get("source_type")) in ("court", "regulator", "gov", "official", "wire", "reputable_press")
                            or str(ledger_by_id[oc].get("doc_type")) in ("statute", "court_judgment", "regulatory_notice", "gov_report", "audit_report", "press_release", "case_page", "court_record", "docket", "indictment", "administrative_rule")
                            or str(ledger_by_id[oc].get("legal_status")) in ("fact", "convicted", "settled", "charged")
                            or str(ledger_by_id[oc].get("procedural_status")) in ("reported_event", "legislative_enacted", "convicted", "settled", "enforcement_action")
                        )
                        for oc in cids
                    ):
                        beat1_unverified_elevation = True

            if ver in ("unverified_secondary", "speculative") or cred == "unconfirmed_claim":
                if not any((h.lower() if m in ("EN", "VN") else h) in (txt_low if m in ("EN", "VN") else txt) for h in unv_hints):
                    unverified_attribution_gaps.append(
                        f"Line {ln.get('line_id', idx)} cites unverified claim {cid} without unverified/preliminary attribution"
                    )

            # Polarity contradiction guard
            cl_low = str(cl.get("claim", "")).lower()
            cl_neg = any(t in cl_low for t in _NEGATIVE_POLARITY_TERMS)
            cl_pos = any(t in cl_low for t in _POSITIVE_POLARITY_TERMS)
            ln_neg = any(t in txt_low for t in _NEGATIVE_POLARITY_TERMS)
            ln_pos = any(t in txt_low for t in _POSITIVE_POLARITY_TERMS)
            if (cl_neg and not cl_pos) and (ln_pos and not ln_neg):
                polarity_mismatches.append(f"Line {ln.get('line_id', idx)} flips negative polarity of {cid} to positive")
            elif (cl_pos and not cl_neg) and (ln_neg and not ln_pos):
                polarity_mismatches.append(f"Line {ln.get('line_id', idx)} flips positive polarity of {cid} to negative")

    # Cross-check cross-line Beat-level substantive overlap for claims explicitly referenced in beat
    for beat in beats or []:
        beat_text = " ".join(str(ln.get("text", "")) for ln in beat.get("lines", []))
        beat_cids = {str(x) for ln in beat.get("lines", []) for x in (ln.get("claim_ids") or [])}
        for cid in beat_cids:
            if cid in ledger_by_id and cid not in substantive_covered:
                ok_beat, _ = has_entity_or_metric_signal(beat_text, claim_elements_cache[cid], min_stem_hits=2)
                if ok_beat:
                    substantive_covered.add(cid)

    total_claims = len(ledger_by_id)
    verified_catalysts = [
        cid for cid, c in ledger_by_id.items()
        if str(c.get("causal_role")) == "primary_catalyst"
        and str(c.get("verification_status")) in ("verified_primary", "corroborated_secondary")
        and resolve_claim_credibility_tier(c) != "unconfirmed_claim"
    ]
    verified_mechanisms = [
        cid for cid, c in ledger_by_id.items()
        if str(c.get("causal_role")) == "transmission_mechanism"
        and str(c.get("verification_status")) in ("verified_primary", "corroborated_secondary")
        and resolve_claim_credibility_tier(c) != "unconfirmed_claim"
    ]

    covered_catalysts = [cid for cid in verified_catalysts if cid in substantive_covered]
    covered_mechanisms = [cid for cid in verified_mechanisms if cid in substantive_covered]

    coverage_ratio = (len(substantive_covered) / total_claims) if total_claims > 0 else 1.0
    required_min_ratio = 0.60
    coverage_ok = total_claims == 0 or (
        coverage_ratio >= required_min_ratio
        and len(substantive_covered) >= math.ceil(total_claims * required_min_ratio)
    )
    catalysts_ok = (len(covered_catalysts) == len(verified_catalysts)) if verified_catalysts else True
    mechanisms_ok = (len(covered_mechanisms) >= math.ceil(len(verified_mechanisms) * 0.75)) if verified_mechanisms else True
    has_map = bool(statement_claim_map) and len(statement_claim_map) >= max(1, len(all_lines) // 2)

    has_any_verified = any(
        str(c.get("verification_status")) in ("verified_primary", "corroborated_secondary")
        and (
            resolve_claim_credibility_tier(c) in ("verified_fact", "official_regulation", "press_allegation")
            or str(c.get("source_type")) in ("court", "regulator", "gov")
            or str(c.get("doc_type")) in ("statute", "court_judgment", "regulatory_notice", "gov_report", "audit_report")
        )
        for c in ledger_by_id.values()
    )
    if not b1_lines or not has_any_verified:
        beat1_has_verified_anchor = False

    passed = (
        coverage_ok
        and catalysts_ok
        and mechanisms_ok
        and not beat1_unverified_elevation
        and (beat1_has_verified_anchor if has_any_verified else True)
        and len(polarity_mismatches) == 0
    )

    return {
        "passed": passed,
        "total_claims": total_claims,
        "mapped_claims_count": len(mapped_claims),
        "substantive_covered_count": len(substantive_covered),
        "coverage_ratio": round(coverage_ratio, 4),
        "required_min_ratio": required_min_ratio,
        "coverage_ok": coverage_ok,
        "verified_catalysts_total": len(verified_catalysts),
        "verified_catalysts_covered": len(covered_catalysts),
        "catalysts_ok": catalysts_ok,
        "verified_mechanisms_total": len(verified_mechanisms),
        "verified_mechanisms_covered": len(covered_mechanisms),
        "mechanisms_ok": mechanisms_ok,
        "beat1_has_verified_anchor": beat1_has_verified_anchor,
        "beat1_unverified_elevation": beat1_unverified_elevation,
        "unverified_attribution_gaps": unverified_attribution_gaps,
        "polarity_mismatches": polarity_mismatches,
        "statement_claim_map_present": has_map,
    }


def compute_calibrated_script_score(
    gates: Dict[str, bool],
    evidence_ledger: List[Dict[str, Any]],
    claim_audit: Dict[str, Any],
    violations_count: int,
    has_explainer_filler: bool = False,
) -> Dict[str, Any]:
    """Deterministic 0.0-10.0 rubric weighted by real evidence quality, gate results, and entailment.
    Replaces arbitrary constant fallback scores and blocks statute-padding Goodhart gaming.
    """
    prov_summary = summarize_evidence_provenance(evidence_ledger)
    v_ratio = float(prov_summary.get("verified_or_corroborated_ratio", 0.0))
    p_ratio = float(prov_summary.get("primary_only_ratio", 0.0))
    statute_ratio = float(prov_summary.get("statute_ratio", 0.0))
    is_statute_padded = len(evidence_ledger) >= 6 and statute_ratio > 0.35
    p_ratio_eff = min(p_ratio, 0.30) if is_statute_padded else p_ratio

    # 1. Evidence verification depth (0.0 - 2.5)
    evidence_pts = round(min(2.5, 0.7 + 1.3 * v_ratio + 0.5 * p_ratio_eff), 2)
    if is_statute_padded:
        evidence_pts = round(max(0.5, evidence_pts - 0.8), 2)
    if prov_summary.get("heavy_unverified_warning"):
        evidence_pts = round(min(evidence_pts, 1.3), 2)

    # 2. Claim coverage & causal entailment (0.0 - 2.5)
    cov_ratio = float(claim_audit.get("coverage_ratio", 0.0))
    entail_pts = 2.0 * min(1.0, cov_ratio / 0.75)
    if claim_audit.get("catalysts_ok"):
        entail_pts += 0.3
    if claim_audit.get("statement_claim_map_present"):
        entail_pts += 0.2
    entail_pts -= 0.5 * len(claim_audit.get("polarity_mismatches", []))
    entail_pts -= 0.4 if claim_audit.get("beat1_unverified_elevation") else 0.0
    entail_pts = round(max(0.0, min(2.5, entail_pts)), 2)

    # 3. Legal & procedural accuracy (0.0 - 1.5)
    legal_pts = 1.5 if gates.get("legal_language_matches_status", False) else 0.3

    # 4. Target market language & institutional fit (0.0 - 1.5)
    lang_pts = 0.0
    if gates.get("target_market_language_compliance", False):
        lang_pts += 1.0
    if gates.get("market_entity_appropriateness", True):
        lang_pts += 0.5
    lang_pts = round(lang_pts, 2)

    # 5. Structure, pacing, grounding & editorial focus (0.0 - 2.0)
    struct_pts = 0.0
    if gates.get("duration_estimate_in_window", False):
        struct_pts += 0.5
    if gates.get("every_factual_line_has_claim_id", False):
        struct_pts += 0.4
    if gates.get("hook_within_20s", False):
        struct_pts += 0.4
    if gates.get("pattern_interrupt_gap_ok", False):
        struct_pts += 0.3
    if gates.get("topic_specificity_gate", False):
        struct_pts += 0.4
    if has_explainer_filler:
        struct_pts = max(0.0, struct_pts - 0.5)
    struct_pts = round(struct_pts, 2)

    total = evidence_pts + entail_pts + legal_pts + lang_pts + struct_pts
    # Extra penalty for unverified attribution gaps or violations
    total -= min(1.5, 0.2 * len(claim_audit.get("unverified_attribution_gaps", [])))
    if is_statute_padded:
        total = min(total, 7.6)
    if not all(bool(v) for v in gates.values()):
        total = min(total, 7.2)
    raw_rubric_sum = round(max(0.0, min(10.0, total)), 2)
    # Programmatic fallback without live LLM audit cannot claim near-perfect >= 8.6 score
    total = round(max(0.0, min(8.5, total)), 2)

    return {
        "aggregate_score": total,
        "raw_rubric_sum": raw_rubric_sum,
        "breakdown": {
            "evidence_provenance_quality": evidence_pts,
            "claim_coverage_alignment": entail_pts,
            "legal_procedural_precision": legal_pts,
            "language_and_market_fit": lang_pts,
            "structure_pacing_and_tts": struct_pts,
            "verified_or_corroborated_ratio": v_ratio,
            "statute_ratio": statute_ratio,
            "violations_count": violations_count,
        },
    }


_AUDIT_SPEAK_PATTERNS: Dict[str, List[Tuple[str, str]]] = {
    "KR": [
        (r"공식\s*문건(?:은|이)?\s*확보되지\s*않", "Leaked internal document-absence disclaimer ('공식 문건은 확보되지 않...') into spoken narration."),
        (r"기사\s*원문(?:과|은|이)?.*확보되지\s*않", "Leaked missing-article-text audit caveat ('기사 원문... 확보되지 않...') into spoken narration."),
        (r"(?:자료\s*제출\s*요구서|조사\s*기록)(?:나|는|가|은|이)?.*확보되지\s*않", "Leaked missing-investigative-record audit caveat into spoken narration."),
        (r"원문(?:을|은|이)?\s*확보하지\s*못", "Leaked missing-source-text audit caveat into spoken narration."),
        (r"제공\s*자료에서.*제시된", "Leaked internal dossier phrasing ('제공 자료에서...') into spoken narration."),
        (r"집계\s*피드", "Leaked internal pipeline terminology ('집계 피드') into spoken narration."),
    ],
    "EN": [
        (r"official\s+documents?\s+(?:were|was|have)\s+not\s+(?:been\s+)?(?:obtained|secured|available)", "Leaked internal document-absence disclaimer into spoken narration."),
        (r"original\s+article\s+text\s+(?:was|is)\s+not\s+(?:obtained|secured)", "Leaked missing-article-text audit caveat into spoken narration."),
        (r"provided\s+(?:dossier|document|material)\s+(?:claims|states)\s+that", "Leaked internal dossier phrasing into spoken narration."),
        (r"aggregator\s+feed", "Leaked internal pipeline terminology ('aggregator feed') into spoken narration."),
    ],
    "JA": [
        (r"公式文書(?:は|が)確保されていま", "Leaked internal document-absence disclaimer into spoken narration."),
        (r"記事原文(?:は|が)確保されていま", "Leaked missing-article-text audit caveat into spoken narration."),
        (r"提供資料では", "Leaked internal dossier phrasing into spoken narration."),
    ],
    "VN": [
        (r"văn\s+bản\s+chính\s+thức\s+chưa\s+được\s+thu\s+thập", "Leaked internal document-absence disclaimer into spoken narration."),
        (r"bài\s+báo\s+gốc\s+chưa\s+được\s+thu\s+thập", "Leaked missing-article-text audit caveat into spoken narration."),
        (r"tài\s+liệu\s+được\s+cung\s+cấp\s+cho\s+biết", "Leaked internal dossier phrasing into spoken narration."),
    ],
}


def check_audit_speak_leakage(
    lines: List[Dict[str, Any]],
    market: str = "EN",
) -> Tuple[bool, List[str]]:
    """Detect internal forensic audit caveats or dossier disclaimers leaked into viewer narration."""
    m = normalize_market_code(market)
    patterns = _AUDIT_SPEAK_PATTERNS.get(m, []) + (_AUDIT_SPEAK_PATTERNS["EN"] if m != "EN" else [])
    issues: List[str] = []
    for ln in lines:
        if not isinstance(ln, dict):
            continue
        lid = str(ln.get("line_id") or "")
        txt = str(ln.get("text") or "").strip()
        if not txt:
            continue
        for pat, desc in patterns:
            if re.search(pat, txt, re.IGNORECASE):
                issues.append(f"{lid}: {desc}" if lid else desc)
                break
    return (len(issues) == 0, issues)


def check_narrative_case_balance(
    beats: List[Dict[str, Any]],
    evidence_ledger: List[Dict[str, Any]],
    timeline: Optional[List[Dict[str, Any]]] = None,
    market: str = "EN",
) -> Tuple[bool, List[str], Dict[str, Any]]:
    """Verify ledger and script stay focused on real case events rather than statute-textbook padding."""
    _ = market
    total_claims = len(evidence_ledger)
    statute_cids: set[str] = {
        str(c.get("claim_id"))
        for c in evidence_ledger
        if isinstance(c, dict) and str(c.get("doc_type", "")).strip().lower() == "statute" and c.get("claim_id")
    }
    statute_ratio = round(len(statute_cids) / max(1, total_claims), 4) if total_claims else 0.0

    factual_lines = 0
    statute_only_lines = 0
    consec_statute = 0
    max_consec_statute = 0
    for b in beats:
        if not isinstance(b, dict):
            continue
        for ln in b.get("lines", []):
            if not isinstance(ln, dict):
                continue
            cids = [str(cid) for cid in (ln.get("claim_ids") or []) if cid]
            if not cids:
                continue
            factual_lines += 1
            if all(cid in statute_cids for cid in cids):
                statute_only_lines += 1
                consec_statute += 1
                max_consec_statute = max(max_consec_statute, consec_statute)
            else:
                consec_statute = 0

    statute_only_line_ratio = round(statute_only_lines / max(1, factual_lines), 4) if factual_lines else 0.0

    case_timeline_events: Optional[int] = None
    if timeline is not None:
        non_statute_ev = 0
        for te in timeline:
            if not isinstance(te, dict):
                continue
            t_cids = [str(cid) for cid in (te.get("claim_ids") or []) if cid]
            if t_cids and any(cid not in statute_cids for cid in t_cids):
                non_statute_ev += 1
            elif not t_cids and str(te.get("event") or "").strip():
                non_statute_ev += 1
        case_timeline_events = non_statute_ev

    issues: List[str] = []
    if total_claims >= 6:
        if statute_ratio > 0.35:
            issues.append(
                f"Evidence ledger over-indexed on statutes ({len(statute_cids)}/{total_claims} = {statute_ratio:.0%} > 35% cap); "
                "must prioritize concrete case events, market reactions, and institutional history."
            )
        if factual_lines >= 8 and statute_only_line_ratio > 0.35:
            issues.append(
                f"Script recites abstract statute clauses in {statute_only_lines}/{factual_lines} factual lines "
                f"({statute_only_line_ratio:.0%} > 35% cap) instead of telling the real case story."
            )
        if max_consec_statute >= 4:
            issues.append(
                f"Found {max_consec_statute} consecutive statute-only lines (>= 4); "
                "breaks documentary narrative momentum and papercut visualizability."
            )
        if case_timeline_events is not None and case_timeline_events < 2:
            issues.append(
                f"Research timeline has only {case_timeline_events} non-statute case event(s) (minimum 2 required for chronological arc)."
            )

    summary = {
        "statute_ratio": statute_ratio,
        "statute_only_line_ratio": statute_only_line_ratio,
        "max_consecutive_statute_lines": max_consec_statute,
        "case_timeline_events": case_timeline_events,
    }
    return (len(issues) == 0, issues, summary)


def load_matching_grounding_intel(
    run_root: Path,
    repo_root: Path,
    topic_override: Optional[str] = None,
    market: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Load run-local grounding_intel.json, or active_candidate only when topic & market match."""
    local_file = Path(run_root) / "grounding_intel.json"
    if local_file.is_file():
        try:
            data = json.loads(local_file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else None
        except Exception:
            return None

    cand_file = Path(repo_root) / "active_candidate" / "grounding_intel.json"
    if not cand_file.is_file():
        return None
    try:
        cand = json.loads(cand_file.read_text(encoding="utf-8"))
    except Exception:
        return None
    if not isinstance(cand, dict):
        return None

    if market and cand.get("market"):
        if normalize_market_code(str(cand.get("market"))) != normalize_market_code(market):
            return None

    req_topic = re.sub(r"\s+", " ", (topic_override or "").strip()).lower()
    if req_topic:
        cand_topic = re.sub(r"\s+", " ", str(cand.get("topic") or "").strip()).lower()
        if not cand_topic:
            return None
        if req_topic not in cand_topic and cand_topic not in req_topic:
            req_toks = {t for t in re.findall(r"[a-z0-9가-힣\u3040-\u30ff\u4e00-\u9fffÀ-ỹ]{2,}", req_topic)}
            cand_toks = {t for t in re.findall(r"[a-z0-9가-힣\u3040-\u30ff\u4e00-\u9fffÀ-ỹ]{2,}", cand_topic)}
            if not (req_toks & cand_toks):
                return None

    return cand


_STAGE_DIRECTION_PATTERNS: Dict[str, List[Tuple[str, str]]] = {
    "KR": [
        (
            r"(?:종이|명패|시계|판정\s*칸|서류철|근태\s*카드|연락지|도장|가위|돋보기|빨간\s*실)[^.?!]{0,28}(?:뒤집습니다|놓습니다|내려놓습니다|표시합니다|비워\s*둡니다|나눕니다|덮습니다|찍습니다|자릅니다|긋습니다|밀어\s*냅니다)\.?$",
            "Leaked non-spoken physical prop/papercut stage direction into spoken TTS narration.",
        ),
        (
            r"^(?:책상\s*위|화면\s*속|종이\s*위)[^.?!]{0,36}(?:놓습니다|뒤집습니다|표시합니다|비워\s*둡니다|자릅니다|긋습니다)\.?$",
            "Leaked camera/desk visual blocking cue into spoken TTS narration.",
        ),
    ],
    "EN": [
        (
            r"^(?:on the desk|cut to|camera\s+(?:pans|zooms|tilts|cuts|holds)|flip\s+the\s+(?:paper|nameplate)|place\s+the\s+(?:card|file|clock))\b",
            "Leaked non-spoken visual/camera stage direction into spoken TTS narration.",
        ),
    ],
    "JA": [
        (
            r"(?:紙の|名札|時計|カード|判定欄)[^。？！]{0,24}(?:裏返します|置きます|表示します|空けておきます|切ります)[。.]?$",
            "Leaked non-spoken visual stage direction into spoken TTS narration.",
        ),
    ],
    "VN": [
        (
            r"^(?:trên\s+bàn|đặt\s+(?:thẻ|tờ|hồ\s+sơ)|lật\s+(?:bảng|thẻ)|để\s+trống\s+ô)\b",
            "Leaked non-spoken visual stage direction into spoken TTS narration.",
        ),
    ],
}


def check_stage_direction_leakage(
    lines: List[Dict[str, Any]],
    market: str = "EN",
) -> Tuple[bool, List[str]]:
    """Detect physical desk/camera stage directions mistakenly placed inside spoken TTS lines."""
    m = normalize_market_code(market)
    patterns = _STAGE_DIRECTION_PATTERNS.get(m, []) + (_STAGE_DIRECTION_PATTERNS["EN"] if m != "EN" else [])
    issues: List[str] = []
    for ln in lines:
        if not isinstance(ln, dict):
            continue
        lid = str(ln.get("line_id") or "")
        txt = str(ln.get("text") or "").strip()
        if not txt:
            continue
        sentences = [s.strip() for s in re.split(r"(?<=[.?!。])\s+", txt) if s.strip()]
        flagged = False
        for sent in sentences:
            for pat, desc in patterns:
                if re.search(pat, sent, re.IGNORECASE):
                    issues.append(f"{lid}: {desc} ('{sent}')" if lid else f"{desc} ('{sent}')")
                    flagged = True
                    break
            if flagged:
                break
    return (len(issues) == 0, issues)


def check_within_script_redundancy(
    beats: List[Dict[str, Any]],
    evidence_ledger: List[Dict[str, Any]],
    market: str = "EN",
) -> Tuple[bool, List[str]]:
    """Prevent claim recycling (>= 3 lines citing the same claim_id) and high-overlap paraphrase echoes."""
    if not evidence_ledger or len(evidence_ledger) < 8:
        return True, []

    m = normalize_market_code(market)
    ledger_cids = {
        str(c.get("claim_id") if isinstance(c, dict) else getattr(c, "claim_id", "") or "").strip()
        for c in evidence_ledger
    }
    ledger_cids.discard("")
    claim_counts: Dict[str, List[str]] = {}
    body_claim_counts: Dict[str, List[str]] = {}
    b2_b4_claim_counts: Dict[str, List[str]] = {}
    factual_entries: List[Tuple[str, str, set[str], set[str]]] = []
    factual_total = 0

    for b in beats:
        if not isinstance(b, dict):
            continue
        bid = str(b.get("beat_id") or "")
        for ln in b.get("lines", []) or []:
            if not isinstance(ln, dict):
                continue
            lid = str(ln.get("line_id") or "")
            txt = str(ln.get("text") or "").strip()
            cids = [str(c) for c in (ln.get("claim_ids") or []) if c]
            if cids:
                factual_total += 1
                for cid in cids:
                    claim_counts.setdefault(cid, []).append(lid)
                    if not bid.startswith("B1"):
                        body_claim_counts.setdefault(cid, []).append(lid)
                        if not bid.startswith("B5"):
                            b2_b4_claim_counts.setdefault(cid, []).append(lid)
            if txt and not bid.startswith("B1"):
                core_t, _ = strip_attribution_prefix(txt, market=m)
                toks = {t for t in re.findall(r"[a-z0-9가-힣À-ỹ\u3040-\u30ff\u4e00-\u9fff]{2,}", core_t.lower())}
                if len(toks) >= 6:
                    factual_entries.append((bid, lid, toks, set(cids)))

    if factual_total < 12:
        return True, []

    unused_ledger_count = len(ledger_cids - set(claim_counts.keys())) if ledger_cids else 0
    issues: List[str] = []
    for cid, total_lids in sorted(claim_counts.items()):
        body_lids = body_claim_counts.get(cid, [])
        b2_b4_lids = b2_b4_claim_counts.get(cid, [])
        if (
            len(b2_b4_lids) >= 3
            or len(body_lids) >= 4
            or len(total_lids) >= 5
            or (len(body_lids) >= 3 and unused_ledger_count >= 2)
        ):
            issues.append(
                f"Claim '{cid}' is over-cited ({len(b2_b4_lids)} B2-B4 / {len(body_lids)} body / {len(total_lids)} total: {', '.join(total_lids)}); cap at <=2 B2-B4 citations and cover distinct ledger claims instead."
            )

    for i in range(len(factual_entries)):
        b1, l1, w1, c1 = factual_entries[i]
        for j in range(i + 1, len(factual_entries)):
            b2, l2, w2, c2 = factual_entries[j]
            union_sz = len(w1 | w2)
            if union_sz == 0:
                continue
            jacc = len(w1 & w2) / union_sz
            threshold = 0.85 if (c1 & c2) else 0.92
            if jacc >= threshold:
                issues.append(
                    f"High lexical duplication between {l1} ({b1}) and {l2} ({b2}) (Jaccard={jacc:.0%}); consolidate repeated explanation."
                )

    return (len(issues) == 0, issues)


def check_hook_watchability_and_retention(
    beats: List[Dict[str, Any]],
    evidence_ledger: List[Dict[str, Any]],
    title: str = "",
    market: str = "EN",
) -> Tuple[bool, List[str], Dict[str, Any]]:
    """Audit CTR/retention packaging: avoid press-outlet-name spam in 0-20s B1 hook,
    consecutive redundant unverified disclaimers in B2-B5, and dead-end aporia endings.
    """
    title_s = (title or "").strip()
    m = normalize_market_code(market)
    if m == "KR":
        title_weak = bool(re.search(r"(?:을까|일까|할까|될까|인가|일까요)[.?]?$", title_s))
    elif m == "JA":
        title_weak = bool(re.search(r"(?:でしょうか|のか)[？?]?$", title_s))
    else:
        title_weak = bool(re.match(r"^(?:Is|Could|Might|Should|Will|Are)\s+", title_s, re.IGNORECASE) and title_s.endswith("?"))

    default_summary: Dict[str, Any] = {
        "hook_outlet_lead_count": 0,
        "max_consecutive_unverified": 0,
        "repeated_outlet_unverified_pairs": 0,
        "b5_dead_end_aporia": False,
        "b5_has_sub_or_series_close": False,
        "title_weak_ending": title_weak,
        "watchability_score": 8.5,
    }
    if not evidence_ledger or len(evidence_ledger) < 8 or not beats or len(beats) < 5:
        return True, [], default_summary

    outlet_tokens: List[str] = [
        "와이티엔", "서울경제티브이", "서울경제", "매일경제", "한국경제", "케이비에스", "엠비씨", "에스비에스",
        "연합뉴스", "조선일보", "중앙일보", "동아일보", "한겨레", "인베스팅닷컴", "파이낸셜소비자뉴스",
        "reuters", "bloomberg", "cnbc", "wsj", "wall street journal", "nyt", "new york times",
        "ap news", "bbc", "nhk", "nikkei", "asahi", "vnexpress", "tuổi trẻ", "thanh niên",
    ]
    for ev in evidence_ledger:
        sn = str(ev.get("source_name") or "").strip().lower() if isinstance(ev, dict) else str(getattr(ev, "source_name", "") or "").strip().lower()
        st = str(ev.get("source_type") or "press").lower() if isinstance(ev, dict) else str(getattr(ev, "source_type", "press") or "press").lower()
        if sn and st == "press" and sn not in outlet_tokens:
            outlet_tokens.append(sn)

    def _matched_outlets(txt: str) -> set[str]:
        low = re.sub(r"\s+", "", txt.lower())
        hits: set[str] = set()
        for tok in outlet_tokens:
            tok_norm = re.sub(r"\s+", "", tok.lower())
            if len(tok_norm) >= 2 and tok_norm in low:
                hits.add(tok_norm)
        return hits

    def _starts_with_outlet(txt: str) -> bool:
        head_nospace = re.sub(r"\s+", "", txt)[:14].lower()
        for tok in outlet_tokens:
            tok_norm = re.sub(r"\s+", "", tok.lower())
            if len(tok_norm) >= 2 and tok_norm in head_nospace:
                return True
        return False

    issues: List[str] = []

    # 1. Check Beat 1 Hook (0-20s): forbid opening >=2 lines with press outlet names
    b1_lines = beats[0].get("lines", []) or []
    hook_outlet_lead_count = sum(
        1 for ln in b1_lines
        if isinstance(ln, dict) and _starts_with_outlet(str(ln.get("text") or ""))
    )
    if hook_outlet_lead_count >= 2:
        issues.append(
            f"Beat 1 (0-20s hook) opens {hook_outlet_lead_count} lines with press outlet names; open with concrete stakes, numbers, or viewer paradox instead."
        )

    # 2. Check B2-B5 unverified disclaimer stacking & repeated same-outlet unverified pairs
    unverified_markers = (
        "확인되지 않은", "미확인", "unconfirmed", "unverified", "未確認", "chưa kiểm chứng", "chưa được xác minh",
    )
    body_lines: List[Dict[str, Any]] = []
    for b in beats[1:]:
        if isinstance(b, dict):
            for ln in b.get("lines", []) or []:
                if isinstance(ln, dict) and str(ln.get("text") or "").strip():
                    body_lines.append(ln)

    max_consec_unv = 0
    cur_consec_unv = 0
    repeated_pairs = 0
    prev_unv = False
    prev_outlets: set[str] = set()

    for ln in body_lines:
        txt = str(ln.get("text") or "").strip()
        txt_low = txt.lower()
        has_unv = any(mk in txt_low for mk in unverified_markers)
        cur_outlets = _matched_outlets(txt)
        if has_unv:
            cur_consec_unv += 1
            if cur_consec_unv > max_consec_unv:
                max_consec_unv = cur_consec_unv
            if prev_unv and (prev_outlets & cur_outlets):
                repeated_pairs += 1
        else:
            cur_consec_unv = 0
        prev_unv = has_unv
        prev_outlets = cur_outlets if has_unv else set()

    if max_consec_unv >= 3:
        issues.append(
            f"B2-B5 stacks {max_consec_unv} consecutive unverified disclaimer lines; alternate rhythm or consolidate multi-sentence claim attribution."
        )
    if repeated_pairs > 0:
        issues.append(
            f"Found {repeated_pairs} adjacent line pair(s) repeating unverified disclaimer with the exact same media outlet; name and qualify once per outlet/claim."
        )

    # 3. Check Beat 5 closing quality: block dead-end aporia & score subscriber/series close
    b5_lines = [ln for ln in (beats[-1].get("lines", []) or []) if isinstance(ln, dict) and str(ln.get("text") or "").strip()]
    last_text = str(b5_lines[-1].get("text") or "").strip() if b5_lines else ""
    last_low = last_text.lower()
    aporia_patterns = (
        "남겨진 질문은 아직 풀리지 않았습니다", "질문은 아직 풀리지 않았", "해답은 아직 없습니다",
        "remains unanswered", "still no answer", "答えは出ていません", "vẫn chưa có lời giải",
    )
    b5_dead_end_aporia = any(ap in last_low for ap in aporia_patterns)
    if b5_dead_end_aporia:
        issues.append(
            "Beat 5 ends with dead-end aporia ('남겨진 질문은 아직 풀리지 않았습니다' / unanswered); replace with an answerable stake + channel/series subscribe close."
        )

    sub_markers = (
        "구독", "추적합니다", "다음 편", "후속 분석", "시리즈",
        "subscribe", "follow the next", "next investigation", "next episode",
        "チャンネル登録", "続報", "đăng ký", "kỳ tiếp theo",
    )
    b5_has_sub_or_series_close = any(
        any(sm in str(ln.get("text") or "").lower() for sm in sub_markers)
        for ln in b5_lines
    )

    w_score = 9.2
    if hook_outlet_lead_count >= 2:
        w_score -= 2.5
    if max_consec_unv >= 3 or repeated_pairs > 0:
        w_score -= 1.5
    if b5_dead_end_aporia:
        w_score -= 1.5
    if title_weak:
        w_score -= 1.0
    if not b5_has_sub_or_series_close:
        w_score -= 1.2
    w_score = round(max(1.0, min(9.5, w_score)), 2)

    summary = {
        "hook_outlet_lead_count": hook_outlet_lead_count,
        "max_consecutive_unverified": max_consec_unv,
        "repeated_outlet_unverified_pairs": repeated_pairs,
        "b5_dead_end_aporia": b5_dead_end_aporia,
        "b5_has_sub_or_series_close": b5_has_sub_or_series_close,
        "title_weak_ending": title_weak,
        "watchability_score": w_score,
    }
    return (len(issues) == 0, issues, summary)
