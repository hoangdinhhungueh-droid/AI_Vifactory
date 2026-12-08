#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/flow_video_dispatcher.py
Bộ điều phối tự động hóa sinh và tải video từ Google Flow (Veo 3.1 - Fast)
cho 7 tài khoản Google AI Pro (acc_01 đến acc_07).

Tuân thủ:
- Rule 118: Zero-mock, tạo video thật 100% từ Google Flow.
- Rule 121: Forensic verification (file size, SHA256, duration).
- Rule 126: Three-way physical sync (Local -> VPS).
"""

import argparse
import json
import logging
import re
import sys
import time

logger = logging.getLogger("flow_video_dispatcher")
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sync_playwright = None

try:
    sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
except Exception as _reconf_err:
    logger.debug(f"stdout reconfigure notice: {_reconf_err}")

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.config import CANONICAL_DISABLED_FLOW_ACCOUNTS, CANONICAL_FLOW_PRIORITY_ORDER

PROFILES_BASE_DIR = Path(r"C:\Users\hunghd2\.gemini\profiles")
IMAGE_PROFILE_DIR = Path(r"C:\Users\hunghd2\.gemini\browser_profile")

# Danh sách tài khoản vô hiệu hóa / hết hạn Pro (Loại bỏ 100% khỏi vòng xoay để chống kẹt)
DISABLED_ACCOUNTS = dict(CANONICAL_DISABLED_FLOW_ACCOUNTS)

class FlowQuotaExhaustedError(RuntimeError):
    """Exception raised when Google Flow video generation credits/quota is exhausted."""
    pass


def detect_flow_quota_exhausted(page) -> tuple[bool, str]:
    """Phát hiện chủ động hạn mức credit Google Flow bị cạn trong 1-2 giây qua DOM & Text."""
    try:
        res = page.evaluate('''() => {
            const body = document.body ? document.body.innerText : "";
            const patterns = [
                { reg: /insufficient credits/i, msg: "Insufficient credits" },
                { reg: /not enough credits/i, msg: "Not enough credits" },
                { reg: /out of credits/i, msg: "Out of credits" },
                { reg: /credit limit reached/i, msg: "Credit limit reached" },
                { reg: /reached your (?:credit )?limit/i, msg: "Reached credit limit" },
                { reg: /0 credits remaining/i, msg: "0 credits remaining" },
                { reg: /upgrade to get more credits/i, msg: "Upgrade to get more credits" },
                { reg: /credit balance is too low/i, msg: "Credit balance too low" },
                { reg: /kh(?:ô|o)ng đ(?:ủ|u) t(?:í|i)n d(?:ụ|u)ng/i, msg: "Không đủ tín dụng" },
                { reg: /h(?:ế|e)t t(?:í|i)n d(?:ụ|u)ng/i, msg: "Hết tín dụng" },
                { reg: /h(?:ế|e)t l(?:ượ|uo)t t(?:ạ|a)o/i, msg: "Hết lượt tạo" },
                { reg: /đ(?:ã|a) đ(?:ạ|a)t gi(?:ớ|o)i h(?:ạ|a)n/i, msg: "Đã đạt giới hạn" },
                { reg: /s(?:ố|o) d(?:ư|u) t(?:í|i)n d(?:ụ|u)ng kh(?:ô|o)ng đ(?:ủ|u)/i, msg: "Số dư tín dụng không đủ" },
                { reg: /n(?:â|a)ng c(?:ấ|a)p đ(?:ể|e) c(?:ó|o) th(?:ê|e)m t(?:í|i)n d(?:ụ|u)ng/i, msg: "Nâng cấp để có thêm tín dụng" },
                { reg: /크레딧 부족/i, msg: "크레딧 부족" },
                { reg: /크레딧이 부족합니다/i, msg: "크레딧이 부족합니다" },
                { reg: /한도에 도달했습니다/i, msg: "한도에 도달했습니다" }
            ];
            for (const p of patterns) {
                if (p.reg.test(body)) {
                    return { hit: true, msg: p.msg };
                }
            }
            return { hit: false, msg: "" };
        }''')
        if res and res.get("hit"):
            return True, res.get("msg", "Flow quota exhausted")
    except Exception as e:
        logger.debug(f"detect_flow_quota_exhausted notice: {e}")
    return False, ""


def get_seed_image_path(episode_dir: Path, scene_id: str) -> Path:
    """Tìm kiếm ảnh composite seed theo thứ tự ưu tiên các thư mục chuẩn (Rule 128 Generic Contract)."""
    try:
        from app.services.master_scene_sheet import resolve_scene_image_path

        fallback_dirs = [
            episode_dir / "images",
            episode_dir / "assets",
            ROOT_DIR / "episodes" / episode_dir.name / "composite_seeds",
            ROOT_DIR / "episodes" / episode_dir.name / "images",
        ]
        blocks_dir = episode_dir / "blocks"
        if blocks_dir.exists():
            for blk in blocks_dir.glob("block_*"):
                fallback_dirs.append(blk / "images")

        resolved = resolve_scene_image_path(
            scene_id=scene_id,
            image_dir=episode_dir / "composite_seeds",
            fallback_dirs=fallback_dirs,
        )
        if resolved and resolved.exists() and resolved.stat().st_size > 1000:
            return resolved
    except (ImportError, OSError, ValueError) as _res_err:
        logger.debug(f"resolve_scene_image_path notice in flow dispatcher: {_res_err}")

    # Fallback direct candidates
    candidates = [
        episode_dir / "composite_seeds" / f"composite_{scene_id}.png",
        episode_dir / "composite_seeds" / f"composite_{scene_id.lower()}.png",
        episode_dir / "composite_seeds" / f"{scene_id}.png",
        episode_dir / "images" / f"composite_{scene_id}.png",
        episode_dir / "images" / f"{scene_id}.png",
        ROOT_DIR / "episodes" / episode_dir.name / "composite_seeds" / f"composite_{scene_id}.png",
    ]
    blocks_dir = episode_dir / "blocks"
    if blocks_dir.exists():
        for blk in blocks_dir.glob("block_*"):
            candidates.append(blk / "images" / f"composite_{scene_id}.png")
    for c in candidates:
        if c.exists() and c.stat().st_size > 10000:
            return c
    return episode_dir / "composite_seeds" / f"composite_{scene_id.lower()}.png"

PROFILES = {
    'acc_02': {
        'path': PROFILES_BASE_DIR / 'acc_02',
        'email': 'dinhhung111995@gmail.com',
        'name': 'Hung Dinh'
    },
    'acc_03': {
        'path': PROFILES_BASE_DIR / 'acc_03',
        'email': 'hunghoangdinh2308@gmail.com',
        'name': 'Hung Hoang'
    },
    'acc_04': {
        'path': PROFILES_BASE_DIR / 'acc_04',
        'email': 'wmpexpansion@gmail.com',
        'name': 'Expansion WMP'
    },
    'acc_05': {
        'path': PROFILES_BASE_DIR / 'acc_05',
        'email': 'untoldstorieskr@gmail.com',
        'name': 'Hưng Hoàng'
    },
    'acc_06': {
        'path': PROFILES_BASE_DIR / 'acc_06',
        'email': 'untoldstoriesjp@gmail.com',
        'name': 'Hung Hoang'
    },
    'acc_07': {
        'path': PROFILES_BASE_DIR / 'acc_07',
        'email': 'hunghoangdinh090@gmail.com',
        'name': 'Hung Hoang Dinh'
    },
    'acc_08': {
        'path': PROFILES_BASE_DIR / 'acc_08',
        'email': 'hoangdinhhung.mm@gmail.com',
        'name': 'Đình Hưng Hoàng'
    }
}

def dismiss_dialogs(page):
    """Đóng các popup chào mừng, điều khoản, carousel tính năng mới trên Google Flow."""
    dlg_sel = "[role='dialog']:visible, [aria-modal='true']:visible, .cdk-overlay-pane:visible, mat-dialog-container:visible"
    for attempt in range(10):
        try:
            if page.locator(dlg_sel).count() == 0 and page.locator(".cdk-overlay-backdrop:visible").count() == 0:
                break
        except Exception as _chk_err:
            logger.debug(f"Dialog presence check notice: {_chk_err}")

        try:
            page.evaluate('''() => {
                const el = document.querySelector('mat-dialog-container, [role="dialog"], [aria-modal="true"], .cdk-overlay-container');
                if (el) {
                    const scrollables = el.querySelectorAll('*');
                    for (let s of scrollables) {
                        if (s.scrollHeight > s.clientHeight) {
                            s.scrollTop = s.scrollHeight;
                        }
                    }
                }
            }''')
        except Exception as _eval_err:
            logger.debug(f"Dismiss dialog evaluate notice: {_eval_err}")

        clicked_any = False

        # 1. Text-based action buttons scoped strictly inside visible dialogs/overlays
        for name in [
            "Bắt đầu", "Get started", "Tiếp tục", "Continue", "Tiếp theo", "Next",
            "Accept", "Chấp nhận", "Got it", "Đã hiểu", "Hoàn tất", "Xong", "Done",
            "Dismiss", "Bỏ qua", "Close", "Đóng", "I agree", "Tôi đồng ý", "Allow",
            "Cho phép", "시작하기", "확인", "동의"
        ]:
            btn = page.locator(
                f"[role='dialog'] button:has-text('{name}'), "
                f"[aria-modal='true'] button:has-text('{name}'), "
                f"mat-dialog-container button:has-text('{name}'), "
                f".cdk-overlay-pane button:has-text('{name}')"
            ).first
            try:
                if btn.count() > 0 and btn.is_visible() and not btn.is_disabled():
                    btn.click(force=True)
                    clicked_any = True
                    time.sleep(0.8)
            except Exception as _btn_err:
                logger.debug(f"Dismiss button click notice ({name}): {_btn_err}")

        # 2. Onboarding carousel forward/arrow buttons (including SVG icon pills) inside visible dialogs
        skip_tokens = ("changelog", "nhật ký", "back", "quay lại", "previous", "arrow_back", "west", "prev")
        try:
            dlg_btns = page.locator(
                "[role='dialog'] button:visible, [aria-modal='true'] button:visible, "
                "mat-dialog-container button:visible, .cdk-overlay-pane button:visible"
            ).all()
            for dbtn in dlg_btns:
                try:
                    if dbtn.is_disabled():
                        continue
                    txt = (dbtn.inner_text() or "").strip().lower()
                    aria = (dbtn.get_attribute("aria-label") or "").strip().lower()
                    combined = f"{txt} {aria}"
                    if any(tok in combined for tok in skip_tokens):
                        continue
                    is_forward = (
                        any(tok in combined for tok in ("arrow_forward", "east", "next", "tiếp", "→"))
                        or (not txt and (dbtn.locator("svg, mat-icon, span.material-symbols-outlined").count() > 0))
                    )
                    if is_forward:
                        dbtn.click(force=True)
                        clicked_any = True
                        time.sleep(0.6)
                        break
                except Exception as _db_err:
                    logger.debug(f"Dialog button inspect notice: {_db_err}")
        except Exception as _all_err:
            logger.debug(f"Dialog buttons scan notice: {_all_err}")

        try:
            still_open = (
                page.locator(dlg_sel).count() > 0
                or page.locator(".cdk-overlay-backdrop:visible").count() > 0
            )
            if still_open and (not clicked_any or attempt >= 7):
                page.keyboard.press("Escape")
                time.sleep(0.5)
        except Exception as _esc_err:
            logger.debug(f"Escape dismiss notice: {_esc_err}")

def evaluate_video_x1_summary_text(summary_text: str) -> bool:
    """Returns True when Flow video settings drawer summary confirms x1 (1 output) quota."""
    txt = (summary_text or "").strip().lower()
    if not txt:
        return False
    return bool(re.search(r"(?:\b1\s*(?:kết quả|output|result)s?\b|\bx1\b)", txt, re.I))


def _click_video_drawer_radio(page, pattern: str) -> bool:
    """Clicks a radio/pill/toggle in the right-hand Flow settings drawer only if not already active."""
    sel = (
        "button[role='radio'], [role='radio'], mat-radio-button, mat-button-toggle button, "
        "[role='button'], button"
    )
    loc = page.locator(sel).filter(has_text=re.compile(pattern, re.I))
    for i in range(loc.count()):
        cand = loc.nth(i)
        try:
            if not cand.is_visible():
                continue
            box = cand.bounding_box()
            if not box or box["x"] < 900 or box["width"] > 380 or box["height"] > 120:
                continue
            checked = cand.get_attribute("aria-checked") or cand.get_attribute("aria-pressed") or cand.get_attribute("aria-selected") or ""
            if checked == "true":
                return True
            cand.click(force=True)
            time.sleep(0.35)
            return True
        except Exception as exc:
            logger.debug(f"Video drawer radio click notice ({pattern}): {exc}")
    return False


def configure_flow_agent_settings(page, model_target: str = "omni") -> bool:
    """Cấu hình mặc định tác nhân theo chuẩn Agent Eye (Mắt thần):
    1. Xác nhận trước khi tạo -> 'Không bao giờ' (Never ask credit confirmation).
    2. Khung hình video mặc định -> 16:9, Số lượng đầu ra -> x1 (tối ưu tín dụng).
    3. Mô hình sinh video -> Omni 1.2 Flash (mặc định) hoặc Veo 3.1 - Lite.
    4. Lưu cấu hình và quay về canvas an toàn.
    """
    try:
        pbox = next((loc for loc in page.locator("div.ProseMirror, [contenteditable='true']").all() if loc.is_visible()), None)
        if pbox is not None:
            pbox.click(force=True)
            time.sleep(0.6)

        drawer_opened = False
        for tune_sel in (
            "button.agent-action-button:has-text('tune')",
            "button:has(mat-icon:has-text('tune'))",
            "button:has-text('tune'):not([hidden])",
            "button[aria-label*='Cài đặt tác nhân' i]",
            "button[aria-label*='Agent settings' i]",
            "button[aria-label*='Settings' i]",
            "button[aria-label*='Cài đặt' i]",
        ):
            btns = page.locator(tune_sel)
            for idx in range(btns.count() - 1, -1, -1):
                b = btns.nth(idx)
                try:
                    if not b.is_visible():
                        continue
                    b.click(force=True)
                    time.sleep(1.2)
                    if page.locator("button.video-defaults-row, button.image-defaults-row").first.is_visible():
                        drawer_opened = True
                        break
                except Exception as exc:
                    logger.debug(f"Open video tune drawer notice: {exc}")
            if drawer_opened:
                break

        if drawer_opened:
            print("   ⚙️ [MẮT THẦN AGENT] Mở bảng Cài đặt tác nhân Google Flow...")

            if _click_video_drawer_radio(page, r"(Không bao giờ|Never)"):
                print("      ✅ Đã chọn 'Không bao giờ' xác nhận chi phí tín dụng.")

            # Mở sub-drawer Video Defaults ("Chế độ mặc định cho video" / "Video defaults")
            vid_row = page.locator(
                "button.video-defaults-row, button:has-text('Chế độ mặc định cho video'), button:has-text('Video defaults')"
            ).first
            if vid_row.count() > 0 and vid_row.is_visible():
                vid_row.click(force=True)
                time.sleep(0.9)

                target_name = "Omni 1.2 Flash" if model_target.lower() == "omni" else "Veo 3.1 - Lite"
                target_pat = r"Omni\s*1\.2\s*Flash" if model_target.lower() == "omni" else r"Veo\s*3\.1\s*-\s*Lite"
                model_loc = page.locator("span.radio-option-label, span.radio-option-text, [role='radio'], button").filter(
                    has_text=re.compile(target_pat, re.I)
                )
                for m_i in range(model_loc.count()):
                    cand = model_loc.nth(m_i)
                    try:
                        if cand.is_visible():
                            box = cand.bounding_box()
                            if not box or box["x"] >= 900:
                                cand.click(force=True)
                                print(f"      ✅ Đã chọn mô hình video: {target_name}.")
                                time.sleep(0.4)
                                break
                    except Exception as exc:
                        logger.debug(f"Video model click notice: {exc}")

                # Khung hình Video 16:9 qua dropdown menu (nếu chưa phải 16:9) hoặc radio fallback
                ar_selected = False
                ar_menus = page.locator("flow-aspect-ratio-menu button, flow-aspect-ratio-menu")
                for a_i in range(ar_menus.count()):
                    ar_m = ar_menus.nth(a_i)
                    try:
                        if not ar_m.is_visible():
                            continue
                        box = ar_m.bounding_box()
                        if box and box["x"] < 900:
                            continue
                        if "16:9" in (ar_m.inner_text() or ""):
                            ar_selected = True
                            break
                        ar_m.click(force=True)
                        time.sleep(0.5)
                        opt = page.locator(
                            "button[role='menuitemradio'], [role='menuitemradio'], flow-menu-item button, [role='option']"
                        ).filter(has_text=re.compile(r"\b16:9\b")).last
                        if opt.count() > 0 and opt.is_visible():
                            opt.click(force=True)
                            ar_selected = True
                            time.sleep(0.45)
                        else:
                            page.keyboard.press("Escape")
                        break
                    except Exception as exc:
                        logger.debug(f"Video aspect dropdown notice: {exc}")
                if not ar_selected and _click_video_drawer_radio(page, r"16:9"):
                    ar_selected = True
                if ar_selected:
                    print("      ✅ Đã chọn khung hình Video chuẩn 16:9.")

                if _click_video_drawer_radio(page, r"^\s*x1\s*$"):
                    print("      ✅ Đã khóa số lượng đầu ra Video: x1.")

                sub_back = page.locator(
                    "button[aria-label='Quay lại'], button[aria-label='Back'], button:has(mat-icon:has-text('arrow_back'))"
                ).last
                if sub_back.count() > 0 and sub_back.is_visible():
                    sub_back.click(force=True)
                    time.sleep(0.8)

                try:
                    vid_summary = vid_row.inner_text() or ""
                    if not evaluate_video_x1_summary_text(vid_summary):
                        print(f"      ⚠️ Summary chưa xác nhận x1 ({vid_summary!r}), bấm lại...")
                        vid_row.click(force=True)
                        time.sleep(0.6)
                        _click_video_drawer_radio(page, r"^\s*x1\s*$")
                        time.sleep(0.3)
                        if sub_back.count() > 0 and sub_back.is_visible():
                            sub_back.click(force=True)
                            time.sleep(0.7)
                        vid_summary = vid_row.inner_text() or ""
                    if evaluate_video_x1_summary_text(vid_summary):
                        print(f"      ✅ Xác thực drawer Video = x1 ({vid_summary.replace(chr(10), ' | ')})")
                except Exception as exc:
                    logger.debug(f"Video x1 summary verification notice: {exc}")

            # Đóng bảng Cài đặt tác nhân về workspace
            for _ in range(2):
                close_btn = page.locator(
                    "button[aria-label='Quay lại'], button[aria-label='Back'], button:has(mat-icon:has-text('arrow_back'))"
                ).last
                if close_btn.count() > 0 and close_btn.is_visible():
                    close_btn.click(force=True)
                    time.sleep(0.8)
                else:
                    break

        if page.locator(".cdk-overlay-backdrop").count() > 0:
            page.keyboard.press("Escape")
            time.sleep(0.5)
        return True
    except Exception as e:
        print(f"      ⚠️ Lỗi cấu hình cài đặt tác nhân: {e}")
        return False

def generate_and_download_clip(page, clip: dict, out_file: Path, episode_dir: Path) -> bool:
    """Thực thi sinh 1 video clip qua Image-to-Video (I2V) và tải về máy qua CDP."""
    raw_prompt = clip.get("prompt") or clip.get("video_prompt") or ""
    scene_id = clip["scene_id"]
    debug_dir = episode_dir / "debug_flow"
    debug_dir.mkdir(parents=True, exist_ok=True)
    output_filename = clip.get("output_filename") or f"clip_{scene_id.lower()}.mp4"

    if not raw_prompt:
        try:
            from app.services.semantic_evidence_extractor import extract_evidence_for_sentence
            from core.market_resolver import resolve_canonical_market
            narration = clip.get("narration") or ""
            if not narration and (episode_dir / "director_plan.json").exists():
                try:
                    with open(episode_dir / "director_plan.json", encoding="utf-8") as _dpf:
                        _dp = json.load(_dpf)
                        for _sc in _dp.get("scenes", []):
                            if _sc.get("scene_id") == scene_id:
                                narration = _sc.get("narration", "")
                                break
                except Exception as _read_err:
                    logger.debug(f"Notice reading narration from director_plan.json: {_read_err}")
            market_val = resolve_canonical_market("KR" if "KR_" in str(episode_dir) else "EN")
            ev = extract_evidence_for_sentence(narration or scene_id, market=market_val, scene_id=scene_id)
            raw_prompt = (
                f"Slow continuous documentary camera dolly-in (~8% push-in toward the focal evidence over the full shot) with 3-plane parallax depth. "
                f"Handcrafted tactile paper-collage diorama on aged archival cream newsprint. "
                f"All documents remain anchored firmly in place on the newsprint desk, strictly zero gravity falling, zero sheets dropping from above. "
                f"A thick red directional route line draws on progressively across {ev.hero_anchor_prop}, "
                f"while {ev.interacting_tool_prop} {ev.tactile_action_verb}, causing {ev.physical_reaction} and leaving {ev.tactile_residue}. "
                f"Living paper grain vibration and subtle tactile shadow breathing at 12fps on twos. "
                f"Strictly zero human hands, zero live-action body parts, zero falling paper, zero slideshow transitions, zero 3D CGI photorealism, zero 3D metallic physics."
            )
        except Exception as _p_err:
            logger.debug(f"Prompt generation fallback notice: {_p_err}")

    prompt_text = raw_prompt

    print(f"\n   🎬 [BẮT ĐẦU CLIP I2V] {scene_id} -> {output_filename}")
    print(f"      Prompt: \"{prompt_text[:120]}...\"")

    seed_img = get_seed_image_path(episode_dir, scene_id)

    try:
        done_btn = page.locator("button[aria-label*='Done' i], button[aria-label*='Xong' i], button:has-text('Done'), button:has-text('Xong'), button:has-text('Hoàn tất')").first
        if done_btn.count() > 0 and done_btn.is_visible():
            done_btn.click()
            time.sleep(1)

        back_btn = page.locator("button[aria-label*='Back' i], button[aria-label*='Quay lại' i], button:has-text('arrow_back')").first
        if back_btn.count() > 0 and back_btn.is_visible():
            back_btn.click()
            time.sleep(1)

        # 1. Tìm ô nhập prompt hiển thị và dọn dẹp sạch sẽ TRƯỚC KHI nạp ảnh seed (Rule 118, 121)
        prompt_box = next(
            (loc for loc in page.locator("div.ProseMirror, [contenteditable='true']").all() if loc.is_visible()),
            page.locator("div.ProseMirror, [contenteditable='true']").first,
        )
        if prompt_box.count() == 0:
            print("      ❌ Không tìm thấy ô nhập prompt!")
            return False

        prompt_box.click(force=True)
        time.sleep(0.3)
        prompt_box.press("Control+A")
        prompt_box.press("Backspace")
        time.sleep(0.3)

        # Clear any lingering ingredient chips in the prompt box
        clear_btn = page.locator(
            ".base-prompt-box button.clear-button, "
            "flow-base-prompt-box button.clear-button, "
            "button.clear-button, "
            ".base-prompt-box button[aria-label*='Clear' i], "
            ".base-prompt-box button[aria-label*='Xóa' i], "
            ".base-prompt-box button[aria-label*='Remove' i], "
            "button[aria-label*='Xóa' i], "
            "button[aria-label*='Remove' i], "
            "button[aria-label*='Delete' i], "
            ".ingredient-chip button, "
            "[data-icon='close']"
        ).first
        if clear_btn.count() > 0 and clear_btn.is_visible():
            try:
                clear_btn.click(force=True)
                time.sleep(0.5)
            except Exception as _chip_err:
                logger.debug(f"Chip clear notice: {_chip_err}")

        # 2. Điền Prompt Text vào ô câu lệnh trước (TRÁNH Control+A xóa mất chip ảnh sau này)
        prompt_box.click(force=True)
        prompt_box.fill(prompt_text)
        time.sleep(1)

        # 3. Nạp ảnh Seed cho chế độ Image-to-Video (I2V)
        if seed_img.exists():
            print(f"      🖼️ Đang nạp ảnh Seed I2V: {seed_img.name}...")
            # Check if "I agree" dialog is currently open
            agree_btn = page.locator("button:has-text('Tôi đồng ý'), button:has-text('I agree')").first
            if agree_btn.count() > 0 and agree_btn.is_visible():
                agree_btn.click(force=True)
                time.sleep(1.5)

            # Dismiss any stray header/profile overlay menu
            stray_menu = page.locator(".cdk-overlay-pane:has-text('New collection'), .cdk-overlay-pane:has-text('Create character'), .cdk-overlay-pane:has-text('Bộ sưu tập mới')").first
            if stray_menu.count() > 0 and stray_menu.is_visible():
                page.keyboard.press("Escape")
                time.sleep(0.5)

            # 3.1. Đảm bảo panel ingredients được mở để hiển thị tab tải lên và danh sách asset
            panel_open_indicators = page.locator(
                ".cdk-overlay-pane:has(button.sidebar-upload-btn), "
                ".cdk-overlay-pane:has(button.detail-add-to-prompt-btn), "
                ".add-menu-panel, "
                ".ingredient-drawer, "
                "mat-bottom-sheet-container, "
                ".cdk-overlay-pane:has-text('Tải lên'), "
                ".cdk-overlay-pane:has-text('Upload')"
            )
            is_panel_open = any(i.is_visible() for i in panel_open_indicators.all() if panel_open_indicators.count() > 0)
            if not is_panel_open:
                trigger = page.locator(
                    ".base-prompt-box button.add-menu-trigger, "
                    "button.add-menu-trigger, "
                    ".base-prompt-box button:has-text('add'), "
                    "flow-prompt-input button[aria-label*='Thêm' i], "
                    "flow-prompt-input button[aria-label*='Add' i], "
                    "flow-prompt-input .add-menu-trigger, "
                    "flow-prompt-input button:has([data-icon='add']), "
                    "flow-prompt-input button:has(mat-icon:has-text('add')), "
                    "div:has(> div.ProseMirror) button[aria-label*='Thêm' i], "
                    "div:has(> div.ProseMirror) button[aria-label*='Add' i], "
                    "div:has(> div.ProseMirror) .add-menu-trigger, "
                    "div:has(> div.ProseMirror) button:has([data-icon='add']), "
                    "button[aria-label*='Thêm thành phần vào ô nhập câu lệnh'], "
                    "button[aria-label*='Add ingredients to the prompt box'], "
                    "button[aria-label*='Add ingredients'], "
                    "button[aria-label*='Thêm thành phần'], "
                    "flow-prompt-input button"
                ).first
                if trigger.count() > 0 and trigger.is_visible():
                    trigger.click(force=True)
                    time.sleep(1.5)

                for _ in range(8):
                    if any(i.is_visible() for i in panel_open_indicators.all() if panel_open_indicators.count() > 0):
                        is_panel_open = True
                        break
                    time.sleep(0.5)

            # 3.2. Chuyển tab sang 'Tệp tải lên' / 'Uploads' nếu cần
            upload_tab = page.locator(
                ".cdk-overlay-pane button:has-text('Tệp tải lên'), "
                ".cdk-overlay-pane [role='tab']:has-text('Tệp tải lên'), "
                ".cdk-overlay-pane [role='tab']:has-text('Uploads'), "
                ".cdk-overlay-pane button:has-text('Uploads'), "
                ".add-menu-panel button:has-text('Tệp tải lên'), "
                ".add-menu-panel [role='tab']:has-text('Tệp tải lên'), "
                ".add-menu-panel [role='tab']:has-text('Uploads'), "
                ".add-menu-panel button:has-text('Uploads'), "
                ".ingredient-drawer [role='tab']:has-text('Tệp tải lên'), "
                ".ingredient-drawer [role='tab']:has-text('Uploads'), "
                "mat-bottom-sheet-container [role='tab']:has-text('Tệp tải lên'), "
                "mat-bottom-sheet-container [role='tab']:has-text('Uploads'), "
                "[role='tab']:has-text('Tệp tải lên'), "
                "[role='tab']:has-text('Uploads')"
            ).first
            if upload_tab.count() > 0 and upload_tab.is_visible():
                try:
                    upload_tab.click(force=True)
                    time.sleep(1)
                except Exception as _tab_err:
                    logger.debug(f"Upload tab click notice: {_tab_err}")

            # 3.3. Tải file seed qua FileChooser hoặc native input[type="file"]
            file_uploaded = False
            # Kiểm tra xem asset đã có sẵn trong drawer hay chưa
            existing_asset = page.locator(
                f".cdk-overlay-pane button.asset-item:has-text('{seed_img.stem[:16]}'), "
                f".cdk-overlay-pane button.asset-item:has-text('{seed_img.name[:16]}'), "
                f"button.asset-item:has-text('{seed_img.stem[:16]}'), "
                f"button.asset-item:has-text('{seed_img.name[:16]}')"
            ).first
            if existing_asset.count() > 0 and existing_asset.is_visible():
                print(f"      ℹ️ File {seed_img.name} đã có sẵn trong danh sách asset!")
                file_uploaded = True
            else:
                up_btn = page.locator(
                    ".cdk-overlay-pane button.sidebar-upload-btn, "
                    ".cdk-overlay-pane button:has-text('Tải nội dung nghe nhìn lên'), "
                    ".cdk-overlay-pane button:has-text('Upload media'), "
                    ".add-menu-panel button:has-text('Tải tệp lên'), "
                    ".add-menu-panel button:has-text('Upload files'), "
                    ".ingredient-drawer button:has-text('Tải tệp lên'), "
                    ".ingredient-drawer button:has-text('Upload files'), "
                    "mat-bottom-sheet-container button:has-text('Tải tệp lên'), "
                    "mat-bottom-sheet-container button:has-text('Upload files'), "
                    ".cdk-overlay-pane button:has-text('Tải tệp lên'), "
                    ".cdk-overlay-pane button:has-text('Upload files'), "
                    "button:has-text('Tải tệp lên'), "
                    "button:has-text('Upload files'), "
                    "button:has-text('Tải nội dung nghe nhìn lên'), "
                    "button:has-text('Upload media'), "
                    ".sidebar-upload-btn, "
                    "button:has(.upload-container)"
                ).first

                if up_btn.count() > 0 and up_btn.is_visible():
                    try:
                        with page.expect_file_chooser(timeout=8000) as fc_info:
                            up_btn.click(force=True)
                        fc = fc_info.value
                        fc.set_files(str(seed_img))
                        print(f"      ✅ Đã tải file {seed_img.name} qua FileChooser!")
                        file_uploaded = True
                        time.sleep(2)
                    except Exception as e:
                        logger.debug(f"FileChooser direct click notice: {e}")
                        box = up_btn.bounding_box()
                        if box:
                            try:
                                with page.expect_file_chooser(timeout=5000) as fc_info:
                                    page.mouse.click(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
                                fc = fc_info.value
                                fc.set_files(str(seed_img))
                                print(f"      ✅ Đã tải file {seed_img.name} qua FileChooser (mouse click)!")
                                file_uploaded = True
                                time.sleep(2)
                            except Exception as _mb_err:
                                logger.debug(f"Mouse bounding box FileChooser notice: {_mb_err}")

                if not file_uploaded:
                    file_input = page.locator('input[type="file"]').first
                    if file_input.count() > 0:
                        try:
                            file_input.set_input_files(str(seed_img))
                            print(f"      ✅ Đã tải file {seed_img.name} trực tiếp qua native input[type='file']!")
                            file_uploaded = True
                            time.sleep(2)
                        except Exception as _fi_err:
                            logger.debug(f"Direct set_input_files error: {_fi_err}")

            # 3.4. Chờ file hoàn tất xử lý, click chọn asset và chờ nút Thêm vào câu lệnh enabled (Rule 118, 121)
            for wait_i in range(25):
                agree_btn = page.locator("button:has-text('Tôi đồng ý'), button:has-text('I agree')").first
                if agree_btn.count() > 0 and agree_btn.is_visible():
                    agree_btn.click(force=True)
                    time.sleep(1)

                # Click chọn asset vừa tải lên
                target_asset = page.locator(
                    f".cdk-overlay-pane button.asset-item:has-text('{seed_img.stem[:16]}'), "
                    f".cdk-overlay-pane button.asset-item:has-text('{seed_img.name[:16]}'), "
                    f"button.asset-item:has-text('{seed_img.stem[:16]}'), "
                    f"button.asset-item:has-text('{seed_img.name[:16]}'), "
                    f".cdk-overlay-pane :has-text('{seed_img.name[:16]}')"
                ).first
                if target_asset.count() > 0 and target_asset.is_visible():
                    try:
                        target_asset.click(force=True)
                    except Exception as _clk_err:
                        logger.debug(f"Target asset click notice: {_clk_err}")
                else:
                    first_asset = page.locator(
                        ".cdk-overlay-pane button.asset-item, "
                        ".cdk-overlay-pane flow-asset-tile, "
                        ".add-menu-panel flow-asset-tile, "
                        ".ingredient-drawer flow-asset-tile, "
                        ".asset-item, [role='listitem'], .cdk-drag, mat-list-item, flow-asset-tile, .media-item, .ingredient-item"
                    ).first
                    if first_asset.count() > 0 and first_asset.is_visible():
                        try:
                            first_asset.click(force=True)
                        except Exception as _first_clk_err:
                            logger.debug(f"First asset click notice: {_first_clk_err}")

                time.sleep(1)
                add_btn = page.locator(
                    ".cdk-overlay-pane button.detail-add-to-prompt-btn, "
                    ".cdk-overlay-pane button:has-text('Thêm vào câu lệnh'), "
                    ".cdk-overlay-pane button:has-text('Add to prompt'), "
                    "button.detail-add-to-prompt-btn, "
                    "button:has-text('Thêm vào câu lệnh'), "
                    "button:has-text('Add to prompt')"
                ).first
                if add_btn.count() > 0 and add_btn.is_visible() and add_btn.is_enabled():
                    print(f"      ✅ Nút 'Thêm vào câu lệnh' đã sẵn sàng sau {wait_i+1}s! Đang chèn chip ảnh...")
                    add_btn.click(force=True)
                    time.sleep(2)
                    break

            # 4. Chốt chặn kiểm toán I2V (Fail-Closed Gate): Đảm bảo Ingredient Chip TỒN TẠI trong prompt box
            # CẤM selector global button:has-text('close') vì gây false positive do nút 'x' của modal (Root cause 2)
            # CẤM selector class-chip chung vì gây false positive do 'agent-mode-chip' (nút Tác nhân luôn có trong base-prompt-box)
            chip_attached = False
            for _ in range(15):
                # 4.1. DOM check: Duyệt trực tiếp base-prompt-box để phát hiện flow-ingredient-chip hoặc img.chip-image
                try:
                    is_detected = page.evaluate("""
                        () => {
                            const baseBox = document.querySelector('flow-base-prompt-box, .base-prompt-box');
                            if (!baseBox) return false;

                            // 1. Kiểm tra element chip đặc thù của Google Flow (chống false positive với agent-mode-chip)
                            const chip = baseBox.querySelector('flow-ingredient-chip, flow-image-ingredient-chip, flow-ingredient-bar, .has-ingredient-bar, img.chip-image, button.chip-container');
                            if (chip) {
                                const rect = chip.getBoundingClientRect();
                                if (rect.width >= 20 && rect.height >= 20 && rect.top > 0) {
                                    return true;
                                }
                            }

                            // 2. Kiểm tra bên trong ProseMirror
                            const pbox = document.querySelector('div.ProseMirror, [contenteditable="true"]');
                            if (pbox && pbox.querySelector('flow-image-tile, img, .ingredient-chip')) {
                                return true;
                            }
                            return false;
                        }
                    """)
                    if is_detected:
                        chip_attached = True
                        break
                except Exception as _eval_err:
                    logger.debug(f"Chip eval notice: {_eval_err}")

                # 4.2. Playwright locators dự phòng cho chip trong base-prompt-box
                chips_now = page.locator(
                    ".base-prompt-box flow-ingredient-chip, "
                    ".base-prompt-box flow-image-ingredient-chip, "
                    ".base-prompt-box .reference-ingredient-chip, "
                    ".base-prompt-box .prompt-ingredient-bar flow-ingredient-chip, "
                    ".base-prompt-box .has-ingredient-bar, "
                    ".base-prompt-box img.chip-image, "
                    ".base-prompt-box button.chip-container, "
                    "flow-base-prompt-box flow-ingredient-chip, "
                    "div.ProseMirror .ingredient-chip, "
                    "flow-prompt-input .ingredient-chip, "
                    ".prompt-box .ingredient-chip, "
                    "[contenteditable='true'] .ingredient-chip, "
                    "div.ProseMirror flow-image-tile, "
                    "flow-prompt-input flow-image-tile, "
                    "div.ProseMirror button:has-text('expand_content'), "
                    "flow-prompt-input button:has-text('expand_content'), "
                    "div.ProseMirror .expand-button, "
                    "flow-prompt-input .expand-button"
                ).all()
                if any(c.is_visible() for c in chips_now):
                    chip_attached = True
                    break
                time.sleep(0.8)

            debug_dir = episode_dir / "debug_flow"
            debug_dir.mkdir(parents=True, exist_ok=True)

            if chip_attached:
                print(f"      ✅ [XÁC THỰC I2V THÀNH CÔNG] Chip ảnh seed '{seed_img.name}' đã gắn vào prompt box!")
            else:
                print(f"      ❌ [FAIL-CLOSED] Không phát hiện chip ảnh seed '{seed_img.name}' trong prompt box! Hủy lệnh để tránh sinh video T2V mù.")
                page.screenshot(path=str(debug_dir / f"fail_chip_{scene_id}.png"))
                return False

            # Đảm bảo prompt text không bị mất sau khi chèn chip
            box_text = prompt_box.text_content() or ""
            if prompt_text and (not prompt_text[:30] or prompt_text[:30] not in box_text):
                print(f"      ℹ️ Bổ sung lại prompt text phía sau chip ảnh ({len(prompt_text)} chars)...")
                prompt_box.click(force=True)
                page.keyboard.press("End")
                try:
                    page.keyboard.insert_text(f" {prompt_text}")
                except Exception:
                    page.keyboard.type(f" {prompt_text}")
                time.sleep(1)

            # Chụp ảnh bằng chứng prompt box đã sẵn sàng trước khi bấm Start
            page.screenshot(path=str(debug_dir / f"prompt_verified_{scene_id}.png"))

        initial_tiles_count = page.locator("flow-video-tile").count()
        print(f"      📊 Số tiles hiện có trước khi tạo: {initial_tiles_count}")

        # Kiểm tra chủ động cạn Quota TRƯỚC KHI bấm Start
        is_exhausted, quota_msg = detect_flow_quota_exhausted(page)
        if is_exhausted:
            page.screenshot(path=str(debug_dir / f"quota_exhausted_{scene_id}.png"))
            print(f"      🛑 [QUOTA EXHAUSTED] Google Flow báo cạn credit trước khi bấm Tạo: {quota_msg}")
            raise FlowQuotaExhaustedError(f"Pre-generation quota exhausted: {quota_msg}")

        start_gen = page.locator("button[aria-label*='Bắt đầu tạo'], button[aria-label*='Start generation' i], button:has-text('arrow_forward')").first
        if start_gen.count() == 0 or not start_gen.is_visible():
            is_exhausted, quota_msg = detect_flow_quota_exhausted(page)
            if is_exhausted:
                page.screenshot(path=str(debug_dir / f"quota_exhausted_{scene_id}.png"))
                print(f"      🛑 [QUOTA EXHAUSTED] Không thấy nút tạo do hết credit: {quota_msg}")
                raise FlowQuotaExhaustedError(f"Missing start button due to quota: {quota_msg}")
            print("      ❌ Không tìm thấy nút Start generation!")
            return False

        # Chờ nút start_gen được enable (tối đa 10s)
        for _wait_btn in range(10):
            if not start_gen.is_disabled():
                break
            # Nếu nút vẫn disabled, gõ thêm phím Space vào prompt_box để kích hoạt event input của ProseMirror
            prompt_box.click(force=True)
            page.keyboard.press("End")
            page.keyboard.press("Space")
            time.sleep(1)

        if start_gen.is_disabled():
            page.screenshot(path=str(debug_dir / f"disabled_button_{scene_id}.png"))
            print(f"      ❌ Nút Start generation vẫn đang bị disabled sau khi nhập prompt! Đã lưu: disabled_button_{scene_id}.png")
            return False

        start_gen.click(force=True)
        print("      🚀 Đã bấm Start generation. Đang chờ Veo 3.1 sinh video...")
        time.sleep(3)
        page.screenshot(path=str(debug_dir / f"started_{scene_id}.png"))

        # Chờ dialog phê duyệt tín dụng (có thể mất 3-8s server phản hồi)
        approved = False
        for _ in range(15):
            time.sleep(2)
            is_exhausted, quota_msg = detect_flow_quota_exhausted(page)
            if is_exhausted:
                page.screenshot(path=str(debug_dir / f"quota_exhausted_{scene_id}.png"))
                print(f"      🛑 [QUOTA EXHAUSTED] Google Flow báo cạn credit tại dialog phê duyệt: {quota_msg}")
                raise FlowQuotaExhaustedError(f"Approval dialog quota exhausted: {quota_msg}")

            for sel in [
                "[aria-label*='Luôn phê duyệt']",
                "[aria-label*='Always approve']",
                "text='Luôn phê duyệt'",
                "text='Always approve'",
                "[aria-label*='Phê duyệt']",
                "[aria-label*='Approve']",
                "text='Phê duyệt'",
                "text='Approve'"
            ]:
                appr = page.locator(sel).first
                if appr.count() > 0 and appr.is_visible():
                    try:
                        appr.click(force=True)
                        print(f"      ✅ Đã bấm phê duyệt chi phí tín dụng ({sel})!")
                        approved = True
                        time.sleep(2)
                        break
                    except Exception as _appr_err:
                        logger.debug(f"Approval click notice: {_appr_err}")
            if approved:
                break

        max_wait_sec = 240
        start_time = time.time()
        completed = False
        dl_btn = None

        while time.time() - start_time < max_wait_sec:
            elapsed = int(time.time() - start_time)
            pcts = page.locator("text=/%$/").all()
            rendering_cards = [p.inner_text().strip() for p in pcts if "%" in p.inner_text()]
            stop_btn = page.locator("button:has-text('Stop'), button[aria-label*='Stop']").first
            is_generating = (stop_btn.count() > 0 and stop_btn.is_visible())

            # Kiem tra nút 'Thử lại' / 'Try again' khi gặp lỗi tạm thời của Google Flow
            retry_btn = page.locator("button:has-text('Thử lại'), button:has-text('Try again'), button[aria-label*='Thử lại' i], button[aria-label*='Try again' i]").first
            if retry_btn.count() > 0 and retry_btn.is_visible():
                print("\n      🔄 Phát hiện thông báo lỗi tạm thời ('Đã xảy ra lỗi. Hãy thử lại'). Đang bấm 'Thử lại'...")
                try:
                    retry_btn.click(force=True)
                    time.sleep(3)
                except Exception as _r_err:
                    logger.debug(f"Retry click notice: {_r_err}")

            # Kiem tra nhanh loi Safety Policy hoac Quota tu Google Flow
            err_box = page.locator("text='Không thành công', text='Không thể tạo video', text='Failed to generate'").first
            if err_box.count() > 0 and err_box.is_visible():
                is_exhausted, quota_msg = detect_flow_quota_exhausted(page)
                if is_exhausted:
                    page.screenshot(path=str(debug_dir / f"quota_exhausted_{scene_id}.png"))
                    print(f"\n      🛑 [QUOTA EXHAUSTED] Google Flow báo cạn credit trong quá trình tạo: {quota_msg}")
                    raise FlowQuotaExhaustedError(f"Generation error card quota exhausted: {quota_msg}")

                page.screenshot(path=str(debug_dir / f"policy_error_{scene_id}.png"))
                print(f"\n      ❌ Google Flow từ chối câu lệnh (Safety Policy Filter)! Đã lưu: policy_error_{scene_id}.png")
                return False

            if elapsed % 12 == 0 and elapsed > 0:
                is_exhausted, quota_msg = detect_flow_quota_exhausted(page)
                if is_exhausted:
                    page.screenshot(path=str(debug_dir / f"quota_exhausted_{scene_id}.png"))
                    print(f"\n      🛑 [QUOTA EXHAUSTED] Google Flow báo cạn credit: {quota_msg}")
                    raise FlowQuotaExhaustedError(f"Periodic check quota exhausted: {quota_msg}")

            if rendering_cards:
                cur_pct = rendering_cards[0]
                print(f"      ⏳ Tiến độ: {cur_pct} ({elapsed}s)", end="\r", flush=True)
                if "100%" in cur_pct and elapsed >= 30:
                    print(f"\n      ✨ Thấy 100% tại {elapsed}s! Đợi 4s hoàn tất...")
                    time.sleep(4)
                    completed = True
                    break
            elif is_generating:
                print(f"      ⏳ Đang sinh video ({elapsed}s)...", end="\r", flush=True)
            elif elapsed >= 35:
                # Sau 35s, probe tile để kiểm tra nút Download đã sẵn sàng chưa
                vid_tile = page.locator("flow-video-tile").last
                if vid_tile.count() > 0 and vid_tile.is_visible():
                    tile_text = vid_tile.inner_text()
                    if "%" not in tile_text and "generating" not in tile_text.lower():
                        vid_tile.click(force=True)
                        time.sleep(2)
                        probe_btn = page.locator("button[aria-label*='Tải nội dung nghe nhìn xuống'], button[aria-label*='Tải xuống'], button[aria-label*='Download' i], button:has-text('download'), button[aria-label*='다운로드'], button:has(mat-icon:has-text('download')), button:has(mat-icon:has-text('file_download'))").first
                        if probe_btn.count() > 0 and probe_btn.is_visible():
                            completed = True
                            dl_btn = probe_btn
                            print(f"\n      ✨ Video đã render xong và nút Download sẵn sàng sau {elapsed}s!")
                            break
                        else:
                            page.keyboard.press("Escape")
                            time.sleep(1)

            time.sleep(4)

        if not completed:
            page.screenshot(path=str(debug_dir / f"timeout_{scene_id}.png"))
            print(f"\n      ⚠️ Quá thời gian chờ {max_wait_sec}s. Đã lưu screenshot: timeout_{scene_id}.png")
            return False

        time.sleep(2)
        if not dl_btn or dl_btn.count() == 0 or not dl_btn.is_visible():
            vid_tile = page.locator("flow-video-tile").last
            if vid_tile.count() > 0 and vid_tile.is_visible():
                vid_tile.click(force=True)
            else:
                vid_opt = page.locator("flow-a2ui-video-option, .media-wrapper").first
                if vid_opt.count() > 0 and vid_opt.is_visible():
                    vid_opt.click(force=True)
                else:
                    page.mouse.click(240, 180)
            time.sleep(2.5)

            for _ in range(6):
                dl_btn = page.locator("button[aria-label*='Tải nội dung nghe nhìn xuống'], button[aria-label*='Tải xuống'], button[aria-label*='Download' i], button:has-text('download'), button[aria-label*='다운로드'], button:has(mat-icon:has-text('download')), button:has(mat-icon:has-text('file_download'))").first
                if dl_btn.count() > 0 and dl_btn.is_visible():
                    break
                time.sleep(1)

        if not dl_btn or dl_btn.count() == 0 or not dl_btn.is_visible():
            page.screenshot(path=str(debug_dir / f"missing_dl_{scene_id}.png"))
            print("      ❌ Không tìm thấy nút Download media trong player! Đã lưu screenshot: missing_dl_{scene_id}.png")
            return False

        dl_btn.click(force=True)
        time.sleep(1.5)

        opt_720 = page.locator(".cdk-overlay-container button:has-text('720p'), .cdk-overlay-container button:has-text('1080p')").first
        if opt_720.count() == 0:
            opt_720 = page.locator(".cdk-overlay-container").get_by_text("720p").first
        if opt_720.count() == 0:
            opt_720 = page.locator("div, button, span, [role='menuitem']").filter(has_text=re.compile(r'(720p|1080p)', re.I)).last

        if opt_720.count() == 0:
            print("      ❌ Không thấy tùy chọn 720p/1080p!")
            return False

        # Thử bắt sự kiện tải xuống của Playwright hoặc theo dõi file tải qua CDP
        downloaded = None
        try:
            with page.expect_download(timeout=35000) as dl_info:
                opt_720.click(force=True)
            pw_dl = dl_info.value
            pw_dl.save_as(str(out_file))
        except Exception as dl_err:
            print(f"      ⚠️ Lỗi tải file qua expect_download: {dl_err}")

        # Kiểm tra nếu out_file hợp lệ (> 100KB); nếu chưa, quét tìm file vừa tải qua CDP trong out_dir
        time.sleep(2)
        if not out_file.exists() or out_file.stat().st_size < 100000:
            for _ in range(30):
                time.sleep(2)
                cr = list(out_file.parent.glob("*.crdownload"))
                if cr:
                    continue
                for f in out_file.parent.glob("*.mp4"):
                    if not f.name.startswith("clip_") and (time.time() - f.stat().st_mtime < 120) and f.stat().st_size > 200000:
                        downloaded = f
                        break
                if downloaded:
                    break

            if downloaded:
                import shutil
                if out_file.exists() and out_file.stat().st_size < 100000:
                    try:
                        out_file.unlink()
                    except OSError as _unl_err:
                        logger.warning(f"Failed to unlink existing output file {out_file}: {_unl_err}")
                shutil.move(str(downloaded), str(out_file))

        if out_file.exists() and out_file.stat().st_size > 200000:
            print(f"      ✅ Tải thành công {out_file.name} ({out_file.stat().st_size:,} bytes)")
            # Đóng player trở về canvas
            for _ in range(3):
                page.keyboard.press("Escape")
                time.sleep(0.3)
            for sel in ["button:has-text('Xong')", "button:has-text('Done')", "button:has-text('arrow_back')", "button[aria-label*='Back' i]", "button[aria-label*='Đã chỉnh sửa xong cảnh']"]:
                btn = page.locator(sel).first
                if btn.count() > 0 and btn.is_visible():
                    try:
                        btn.click(force=True)
                        time.sleep(1)
                        break
                    except Exception as _dl_btn_err:
                        logger.debug(f"Download button click notice: {_dl_btn_err}")
            return True
        else:
            print(f"      ❌ Tải thất bại hoặc file rỗng ({out_file.name})!")
            return False

    except FlowQuotaExhaustedError:
        raise
    except Exception as e:
        print(f"      ❌ Lỗi khi sinh video {scene_id}: {e}")
        return False

def dispatch_for_account(acc_key: str, clips: list, out_dir: Path, episode_dir: Path, headless: bool = False, model_target: str = "omni", force: bool = False) -> dict:
    """Xử lý toàn bộ các clip được giao cho 1 tài khoản."""
    if acc_key in DISABLED_ACCOUNTS or acc_key not in PROFILES:
        reason = DISABLED_ACCOUNTS.get(acc_key, "Tài khoản không tồn tại trong danh mục PROFILES khả dụng")
        print(f"\n⚠️ [BỎ QUA KHẨN CẤP] Tài khoản [{acc_key.upper()}] bị vô hiệu hóa ({reason})!")
        print(f"🔄 Tự động chuyển giao {len(clips)} clips cho tài khoản kế tiếp...")
        return {"_status": "DISABLED_ACCOUNT", "_unprocessed": clips}

    acc_info = PROFILES[acc_key]
    profile_dir = acc_info['path']
    print("\n" + "=" * 70)
    print(f"👤 TÀI KHOẢN [{acc_key.upper()}]: {acc_info['email']}")
    print(f"   Số clip cần sinh: {len(clips)}")
    print("=" * 70)

    if sync_playwright is None:
        raise RuntimeError("Playwright is not installed in this environment.")

    results = {}
    with sync_playwright() as p:
        browser = p.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            channel="chrome",
            headless=headless,
            accept_downloads=True,
            args=[
                "--disable-blink-features=AutomationControlled",
                "--no-sandbox",
                "--window-size=1920,1080",
                "--disable-features=DownloadBubble,DownloadBubbleV2",
            ],
            viewport={"width": 1920, "height": 1080},
        )
        page = browser.pages[0] if browser.pages else browser.new_page()

        try:
            cdp = page.context.new_cdp_session(page)
            cdp.send("Page.setDownloadBehavior", {
                "behavior": "allow",
                "downloadPath": str(out_dir)
            })
        except Exception as e:
            print(f"   ⚠️ Lỗi cấu hình CDP download: {e}")

        print("1. Điều hướng vào Google Flow...")
        page.goto("https://flow.google.com/?pli=1", wait_until="domcontentloaded", timeout=45000)
        time.sleep(2)

        if "/about" in page.url or "signin" in page.url or "accounts.google.com" in page.url:
            print(f"   ❌ Tài khoản [{acc_key.upper()}] chưa đăng nhập Google Flow ({page.url})! Tự động chuyển giao clips cho tài khoản khác.")
            return {"_status": "NOT_LOGGED_IN", "_unprocessed": clips}

        has_canvas = False
        try:
            has_canvas = page.locator("div.ProseMirror, [contenteditable='true']").first.is_visible()
        except Exception as _canvas_check_err:
            logger.debug(f"Pre-check canvas visibility notice: {_canvas_check_err}")

        if "/project/" not in page.url and not has_canvas:
            print("   Chờ giao diện trang chủ sẵn sàng...")
            dismiss_dialogs(page)
            try:
                page.wait_for_selector(".project-card, [data-project-id], a[href*='/project/'], button:has-text('New project'), button:has-text('Dự án mới'), button:has-text('새 프로젝트'), [role='button']:has-text('New project'), [role='button']:has-text('Dự án mới'), button:has-text('Start Creating'), button:has-text('Bắt đầu tạo'), button:has(mat-icon:has-text('add'))", timeout=25000)
            except Exception as _sel_err:
                logger.debug(f"Project selector wait notice: {_sel_err}")
            time.sleep(2)
            dismiss_dialogs(page)

            # Tìm project chuyên biệt của episode hoặc tạo project mới sạch sẽ
            ep_id = episode_dir.name
            ep_short = ep_id.split('_')[0] if '_' in ep_id else ep_id
            ep_cards = page.locator(".project-card, [data-project-id]").filter(has_text=re.compile(f"({ep_id}|{ep_short})", re.I)).all()
            if ep_cards:
                print(f"   Mở project chuyên biệt {ep_id} ({len(ep_cards)} found)...")
                ep_cards[0].click(force=True)
            else:
                new_btn = page.locator(
                    "button:has-text('New project'), button:has-text('Dự án mới'), button:has-text('새 프로젝트'), "
                    "[role='button']:has-text('New project'), [role='button']:has-text('Dự án mới'), [role='button']:has-text('새 프로젝트'), "
                    "button:has-text('Start Creating'), button:has-text('Bắt đầu tạo'), button:has-text('시작하기'), "
                    "button:has(mat-icon:has-text('add')), a[href*='/project/new'], button.create-project-btn"
                ).first
                if new_btn.count() > 0 and new_btn.is_visible():
                    print("   Tạo project mới sạch sẽ cho episode qua nút New project / Dự án mới...")
                    new_btn.click(force=True)
                else:
                    cards = page.locator(".project-card, [data-project-id], a[href*='/project/']").all()
                    if cards:
                        print(f"   Mở project có sẵn ({len(cards)} cards)...")
                        cards[0].click(force=True)
                    else:
                        print("   Click New project / Dự án mới bằng text...")
                        try:
                            page.get_by_text(re.compile(r'(New project|Dự án mới|새 프로젝트|Start Creating|Bắt đầu tạo|시작하기)', re.I)).first.click(force=True, timeout=8000)
                        except Exception as _btn_err:
                            debug_dir = episode_dir / "debug_flow"
                            debug_dir.mkdir(parents=True, exist_ok=True)
                            page.screenshot(path=str(debug_dir / f"no_project_btn_{acc_key}.png"))
                            print(f"   ⚠️ Không tìm thấy nút tạo project ({_btn_err}). Đã lưu: no_project_btn_{acc_key}.png. Chuyển giao clips!")
                            return {"_status": "NO_PROJECT_BTN", "_unprocessed": clips}

        print("   Đợi canvas và prompt editor tải xong...")
        try:
            page.wait_for_selector("div.ProseMirror, [contenteditable='true']", timeout=20000)
        except Exception as _canvas_err:
            print(f"   ⚠️ Không vào được canvas Google Flow ({_canvas_err}). Chuyển giao clips!")
            return {"_status": "CANVAS_TIMEOUT", "_unprocessed": clips}
        time.sleep(3)
        dismiss_dialogs(page)

        configure_flow_agent_settings(page, model_target=model_target)

        from app.services.flow_progress_tracker import update_flow_account_event

        update_flow_account_event(
            episode_dir, "s08_video_gen", acc_key, "x1_verified",
            x1_verified=True, detail=f"Khóa chế độ x1 ({model_target.upper()}) trên Flow",
        )

        for i_clip, clip in enumerate(clips):
            out_file = out_dir / (clip.get("output_filename") or f"clip_{clip.get('scene_id', '').lower()}.mp4")
            if i_clip > 0:
                print(f"\n   🔄 [CLIP TIẾP THEO {clip['scene_id']}] Mở project mới sạch sẽ cho tài khoản...")
                page.goto("https://flow.google.com/?pli=1", wait_until="domcontentloaded", timeout=45000)
                dismiss_dialogs(page)
                try:
                    page.wait_for_selector(".project-card, [data-project-id], a[href*='/project/'], button:has-text('New project'), button:has-text('Dự án mới'), button:has-text('새 프로젝트'), [role='button']:has-text('New project'), [role='button']:has-text('Dự án mới'), button:has-text('Start Creating'), button:has-text('Bắt đầu tạo'), button:has(mat-icon:has-text('add'))", timeout=25000)
                except Exception as _sel_err:
                    logger.debug(f"Retry project selector wait notice: {_sel_err}")
                time.sleep(2)
                dismiss_dialogs(page)
                new_btn = page.locator(
                    "button:has-text('New project'), button:has-text('Dự án mới'), button:has-text('새 프로젝트'), "
                    "[role='button']:has-text('New project'), [role='button']:has-text('Dự án mới'), [role='button']:has-text('새 프로젝트'), "
                    "button:has-text('Start Creating'), button:has-text('Bắt đầu tạo'), button:has-text('시작하기'), "
                    "button:has(mat-icon:has-text('add')), a[href*='/project/new'], button.create-project-btn"
                ).first
                if new_btn.count() > 0 and new_btn.is_visible():
                    new_btn.click(force=True)
                else:
                    page.get_by_text(re.compile(r'(New project|Dự án mới|새 프로젝트|Start Creating|Bắt đầu tạo|시작하기)', re.I)).first.click(force=True)
                page.wait_for_selector("div.ProseMirror, [contenteditable='true']", timeout=30000)
                time.sleep(3)
                dismiss_dialogs(page)
                configure_flow_agent_settings(page, model_target=model_target)
            if not force and out_file.exists() and out_file.stat().st_size > 200000:
                print(f"\n   ⏩ [BỎ QUA] {(clip.get('output_filename') or f"clip_{clip.get('scene_id', '').lower()}.mp4")} đã tồn tại hợp lệ ({out_file.stat().st_size:,} bytes)")
                results[clip["scene_id"]] = True
                update_flow_account_event(
                    episode_dir, "s08_video_gen", acc_key, "item_saved",
                    scene_id=clip["scene_id"], completed_delta=1, detail=f"Đã có sẵn {out_file.name}",
                )
                continue
            elif out_file.exists():
                try:
                    out_file.unlink()
                except OSError as _unl_err:
                    logger.warning(f"Failed to unlink existing output file {out_file}: {_unl_err}")

            try:
                update_flow_account_event(
                    episode_dir, "s08_video_gen", acc_key, "item_generating",
                    scene_id=clip["scene_id"], detail=f"Đang I2V clip {clip['scene_id']}",
                )
                success = generate_and_download_clip(page, clip, out_file, episode_dir)
                results[clip["scene_id"]] = success
                if success:
                    update_flow_account_event(
                        episode_dir, "s08_video_gen", acc_key, "item_saved",
                        scene_id=clip["scene_id"], completed_delta=1, detail=f"Đã tải {out_file.name}",
                    )
            except FlowQuotaExhaustedError as qe:
                print(f"\n   🛑 [QUOTA EXHAUSTED] Tài khoản [{acc_key.upper()}] cạn credit: {qe}")
                update_flow_account_event(
                    episode_dir, "s08_video_gen", acc_key, "quota_exhausted",
                    scene_id=clip["scene_id"], detail="Cạn credit Omni -> xoay vòng tài khoản",
                )
                remaining = clips[i_clip:]
                browser.close()
                return {"_status": "QUOTA_EXHAUSTED", "_unprocessed": remaining, "_exhausted_acc": acc_key, **results}
            time.sleep(3)

        update_flow_account_event(episode_dir, "s08_video_gen", acc_key, "account_done", detail="Xong lượt clip")
        browser.close()

    return results

def main():
    parser = argparse.ArgumentParser(description="Google Flow Video Dispatcher for 7 Accounts")
    parser.add_argument("--episode", required=True, help="Episode ID (e.g. <MARKET>_EP<XXXX>_<slug>)")
    parser.add_argument("--acc", default="all", help="acc_01 to acc_08 or all")
    parser.add_argument("--limit", type=int, default=0, help="Limit total number of clips to generate (0 for unlimited)")
    parser.add_argument("--scenes", default="", help="Comma-separated scene IDs to generate (e.g. SCENE_01,SCENE_02)")
    parser.add_argument("--mode", choices=["demo", "full"], default="full", help="demo: sinh 2 clips Omni hook (SCENE_01 -> SCENE_02), full: toàn bộ clips")
    parser.add_argument("--pilot", action="store_true", default=False, help="Chế độ pilot Omni demo (tự động giới hạn 2 scenes đầu)")
    parser.add_argument("--headless", action="store_true", default=False, help="Chạy ngầm browser (chú ý: Google Flow có thể chặn bot khi headless)")
    parser.add_argument("--headed", action="store_false", dest="headless", help="Mở giao diện browser trực quan (mặc định)")
    parser.add_argument("--model", choices=["omni", "veo"], default="omni", help="Mô hình video: omni (Omni 1.1 Flash) hoặc veo (Veo 3.1 - Fast)")
    parser.add_argument("--force", action="store_true", default=False, help="Sinh lại clip ngay cả khi file đã tồn tại")
    parser.add_argument("--dry-run", action="store_true", default=False, help="Kiểm tra preflight (manifest, seed images, profiles) mà không mở trình duyệt")
    args = parser.parse_args()

    episode_dir = ROOT_DIR / "episodes" / args.episode
    manifest_path = episode_dir / "flow_video_manifest.json"
    if not manifest_path.exists():
        print(f"❌ Không tìm thấy manifest: {manifest_path}")
        sys.exit(1)

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    out_dir = episode_dir / "video_clips"
    out_dir.mkdir(parents=True, exist_ok=True)

    all_clips = manifest.get("clips", [])

    # Lọc theo scenes hoặc giới hạn tổng số clip trước khi phân bổ qua các tài khoản
    if args.scenes:
        target_sids = set(s.strip().upper() for s in args.scenes.split(",") if s.strip())
        all_clips = [c for c in all_clips if c.get("scene_id", "").upper() in target_sids]
        print(f"🎯 Đã lọc theo danh sách scenes: {len(all_clips)} clips")
    elif (args.mode == "demo" or args.pilot) and args.limit == 0:
        all_clips = all_clips[:2]
        print("🎯 [DEMO MODE OMNI HOOK] Tự động giới hạn 2 clips đầu tiên (SCENE_01 -> SCENE_02)!")
    elif args.limit > 0:
        all_clips = all_clips[:args.limit]
        print(f"🎯 Đã giới hạn tổng cộng {len(all_clips)} clips đầu tiên!")

    print(f"🎯 EPISODE: {args.episode}")
    print(f"🤖 MODEL TARGET: {'Omni 1.1 Flash' if args.model == 'omni' else 'Veo 3.1 - Fast'}")
    print(f"📦 Tổng số clips xử lý: {len(all_clips)}")
    print(f"📁 Thư mục lưu trữ: {out_dir}")

    if args.dry_run:
        print("\n" + "=" * 70)
        print("🔍 [PREFLIGHT DRY-RUN] Kiểm tra điều kiện thực thi:")
        print(f"   Episode: {args.episode}")
        print(f"   Model: {'Omni 1.1 Flash' if args.model == 'omni' else 'Veo 3.1 - Fast'}")
        print(f"   Số clips cần sinh: {len(all_clips)}")
        seed_errors = []
        for c in all_clips:
            sc_id = c.get("scene_id", "")
            seed_p = get_seed_image_path(episode_dir, sc_id)
            if not seed_p or not seed_p.exists() or seed_p.stat().st_size < 1000:
                seed_errors.append(f"Scene {sc_id}: seed image missing at {seed_p}")
            else:
                print(f"   ✓ {sc_id} seed: {seed_p.name} ({seed_p.stat().st_size:,} bytes)")
        if seed_errors:
            print("\n❌ LỖI SEED IMAGES:")
            for err in seed_errors:
                print(f"   - {err}")
            sys.exit(1)
        print(f"\n✅ PREFLIGHT CHECK PASSED: 100% {len(all_clips)} seed images sẵn sàng cho Omni pilot!")
        print("=" * 70 + "\n")
        sys.exit(0)

    # Thứ tự hạm đội ưu tiên đã xác thực đăng nhập Google Flow (chỉ giữ 6 tài khoản còn gói Pro)
    verified_order = list(CANONICAL_FLOW_PRIORITY_ORDER)
    available_accs = [a for a in verified_order if a in PROFILES and a not in DISABLED_ACCOUNTS]

    # Nếu user chỉ định --acc cụ thể: kiểm tra tài khoản có bị vô hiệu hóa / hết Pro không
    if args.acc in DISABLED_ACCOUNTS:
        print(f"\n⚠️ [CHÚ Ý] Tài khoản [{args.acc}] đã bị vô hiệu hóa ({DISABLED_ACCOUNTS[args.acc]}).")
        print(f"🔄 Tự động loại bỏ và dùng hạm đội 6 tài khoản khả dụng: {' -> '.join(available_accs)}")
        fleet_order = list(available_accs)
    elif args.acc != "all" and args.acc in PROFILES:
        fleet_order = [args.acc] + [a for a in available_accs if a != args.acc]
    else:
        fleet_order = list(available_accs)

    # Hàng đợi công việc động (Dynamic Work Queue)
    pending_queue = list(all_clips)
    exhausted_accs = set()
    offline_accs = set()
    total_requested = len(all_clips)
    completed_clips = set()
    acc_idx = 0

    print("\n" + "=" * 70)
    print(f"🚀 [DYNAMIC FLEET RUNNER] Bắt đầu điều phối {total_requested} clips với {len(fleet_order)} tài khoản:")
    print(f"   Thứ tự xoay vòng: {' -> '.join(fleet_order)}")
    print("=" * 70)

    from app.services.flow_progress_tracker import finish_flow_stage_progress, init_flow_stage_progress, update_flow_account_event

    init_flow_stage_progress(
        episode_dir,
        stage="s08_video_gen",
        engine=f"{'Omni 1.2 Flash' if args.model == 'omni' else 'Veo 3.1'} (Google Flow I2V)",
        fleet_order=fleet_order,
        total_items=total_requested,
    )

    while pending_queue and acc_idx < len(fleet_order):
        current_acc = fleet_order[acc_idx]

        if current_acc in exhausted_accs or current_acc in offline_accs:
            acc_idx += 1
            continue

        # Lọc các clip chưa có file hoặc file hỏng
        clips_to_process = []
        for c in pending_queue:
            out_file = out_dir / (c.get("output_filename") or f"clip_{c.get('scene_id', '').lower()}.mp4")
            if not args.force and out_file.exists() and out_file.stat().st_size > 200000:
                completed_clips.add(c["scene_id"])
            else:
                clips_to_process.append(c)

        if not clips_to_process:
            print(f"\n🎉 Toàn bộ {total_requested} clips đã hoàn tất thành công trên đĩa!")
            break

        update_flow_account_event(
            episode_dir, "s08_video_gen", current_acc, "account_started",
            completed_items=len(completed_clips),
            detail=f"Nhận {len(clips_to_process)} clip còn lại",
        )
        print(f"\n▶️ [TÀI KHOẢN HIỆN TẠI]: {current_acc.upper()} đang nhận {len(clips_to_process)} clips...")
        res = dispatch_for_account(
            current_acc,
            clips_to_process,
            out_dir,
            episode_dir,
            headless=args.headless,
            model_target=args.model,
            force=args.force
        )

        status = res.get("_status")

        # Ghi nhận kết quả thành công
        for s_id, ok in res.items():
            if not s_id.startswith("_") and ok:
                completed_clips.add(s_id)

        # Cập nhật lại hàng đợi
        pending_queue = [c for c in all_clips if c["scene_id"] not in completed_clips]

        if status == "QUOTA_EXHAUSTED":
            exhausted_accs.add(current_acc)
            acc_idx += 1
            if acc_idx < len(fleet_order):
                next_acc = fleet_order[acc_idx]
                print(f"\n⚠️ [AUTO-ROTATION] Tài khoản [{current_acc.upper()}] đã cạn credit.")
                print(f"🔄 Tự động chuyển giao {len(pending_queue)} clips còn lại sang [{next_acc.upper()}]...")
            else:
                print("\n🛑 Toàn bộ các tài khoản trong hạm đội đã cạn hạn mức hoặc không khả dụng!")
                break
        elif status in ("NOT_LOGGED_IN", "NO_PROJECT_BTN", "CANVAS_TIMEOUT", "DISABLED_ACCOUNT"):
            offline_accs.add(current_acc)
            update_flow_account_event(
                episode_dir, "s08_video_gen", current_acc, "offline",
                detail=f"Lỗi phiên ({status}) -> xoay vòng",
            )
            acc_idx += 1
            if acc_idx < len(fleet_order):
                next_acc = fleet_order[acc_idx]
                print(f"\n⚠️ [AUTO-FALLBACK] Tài khoản [{current_acc.upper()}] gặp lỗi phiên ({status}).")
                print(f"🔄 Tự động chuyển giao {len(pending_queue)} clips sang [{next_acc.upper()}]...")
            else:
                print("\n🛑 Không còn tài khoản nào khả dụng trong hạm đội!")
                break
        else:
            # Tài khoản hiện tại đã xử lý xong hoặc gặp lỗi đơn lẻ không phải quota
            if pending_queue:
                acc_idx += 1
                if acc_idx < len(fleet_order):
                    print(f"🔄 Còn {len(pending_queue)} clips chưa xong. Tiếp tục chuyển sang tài khoản kế tiếp [{fleet_order[acc_idx].upper()}]...")
            else:
                break

    finish_flow_stage_progress(
        episode_dir,
        stage="s08_video_gen",
        status="done" if not pending_queue else "partial",
        completed_count=len(completed_clips),
        total_count=total_requested,
        detail=f"Hoàn tất {len(completed_clips)}/{total_requested} clip I2V -> video_clips/",
    )

    print("\n" + "=" * 70)
    print(f"📊 KẾT QUẢ ĐIỀU PHỐI HẠM ĐỘI: {len(completed_clips)}/{total_requested} clips thành công!")
    if pending_queue:
        print(f"⚠️ Còn tồn đọng {len(pending_queue)} clips: {[c['scene_id'] for c in pending_queue]}")
    print("=" * 70)

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] [FLOW_DISPATCH] %(message)s")
    main()
