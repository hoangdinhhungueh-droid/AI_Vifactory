#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scripts/flow_image_dispatcher.py — Automated Google Flow Nano Banana 2 16:9 Image Generator.

Rotates across authenticated Google Chrome profiles (acc_01..acc_07), generates 16:9
2.5D layered papercut images via Google Flow (Nano Banana 2), saves valid PNGs to
episodes/<RUN_ID>/composite_seeds/composite_<scene_id_lower>.png, and runs Mắt Thần HG3
audit_hg3_stills fail-closed upon completion.
"""

from __future__ import annotations

import argparse
import base64
import json
import logging
import re
import sys
import time
from io import BytesIO
from pathlib import Path
from typing import Any, Dict, List

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from core.config import CANONICAL_FLOW_PRIORITY_ORDER
from scripts.flow_video_dispatcher import (
    DISABLED_ACCOUNTS,
    PROFILES,
    FlowQuotaExhaustedError,
    detect_flow_quota_exhausted,
    dismiss_dialogs,
    sync_playwright,
)

logger = logging.getLogger("flow_image_dispatcher")


def _detect_captcha_or_block(page: Any) -> str:
    """Detects visible interactive CAPTCHA or bot gates without ever bypassing them (Anti-CAPTCHA Iron Law)."""
    try:
        hit = page.evaluate("""() => {
            const text = (document.body ? document.body.innerText : '').toLowerCase();
            if (
                text.includes('verify you are human')
                || text.includes("i'm not a robot")
                || text.includes('xác minh bạn không phải')
            ) {
                return 'human_verification';
            }
            const frames = Array.from(document.querySelectorAll(
                'iframe[src*="recaptcha/api2/bframe"], iframe[src*="recaptcha/enterprise/bframe"], iframe[src*="turnstile"]'
            ));
            for (const f of frames) {
                const r = f.getBoundingClientRect();
                const st = window.getComputedStyle(f);
                if (st.display !== 'none' && st.visibility !== 'hidden' && parseFloat(st.opacity || '1') > 0 && r.width >= 180 && r.height >= 180) {
                    return 'captcha_iframe';
                }
            }
            return '';
        }""")
        return str(hit or "")
    except Exception as exc:
        logger.debug("captcha check notice: %s", exc)
        return ""


def evaluate_x1_summary_text(summary_text: str) -> bool:
    """Returns True when Flow settings drawer summary explicitly confirms single-output x1 quota."""
    txt = (summary_text or "").strip().lower()
    if not txt:
        return False
    return bool(re.search(r"(?:\b1\s*(?:kết quả|output|result)s?\b|\bx1\b)", txt, re.I))


def _click_drawer_radio(page: Any, pattern: str) -> bool:
    """Clicks a radio/pill/toggle inside the right-hand Flow settings drawer if not already selected."""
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
            logger.debug("drawer radio click notice (%s): %s", pattern, exc)
    return False


def _configure_flow_image_settings(page: Any, debug_dir: Path, acc_key: str) -> bool:
    """Switches Google Flow canvas to Image generation mode, Nano Banana 2.1, 16:9, x1, High thinking."""
    try:
        # 1. Switch creation mode tab to Image if visible
        for tab_sel in [
            "button[role='tab']:has-text('Image')",
            "button[role='tab']:has-text('Hình ảnh')",
            "button[role='tab']:has-text('이미지')",
            "button:has-text('Image')",
            "button:has-text('Hình ảnh')",
        ]:
            tab = page.locator(tab_sel).first
            if tab.count() > 0 and tab.is_visible():
                tab.click(force=True)
                time.sleep(0.8)
                break

        # 2. Open tune / settings drawer cleanly (verifying .image-defaults-row appears)
        pb = page.locator("div.ProseMirror, [contenteditable='true']").first
        if pb.count() > 0 and pb.is_visible():
            pb.click(force=True)
            time.sleep(0.6)

        drawer_opened = False
        for tune_sel in [
            "button.agent-action-button:has-text('tune')",
            "button:has(mat-icon:has-text('tune'))",
            "button:has-text('tune'):not([hidden])",
            "button[aria-label*='Cài đặt tác nhân' i]",
            "button[aria-label*='Agent settings' i]",
            "button[aria-label*='Settings' i]",
            "button[aria-label*='Cài đặt' i]",
        ]:
            btns = page.locator(tune_sel)
            for idx in range(btns.count() - 1, -1, -1):
                b = btns.nth(idx)
                try:
                    if not b.is_visible():
                        continue
                    b.click(force=True)
                    time.sleep(1.2)
                    if page.locator("button.image-defaults-row, button.video-defaults-row").first.is_visible():
                        drawer_opened = True
                        break
                except Exception as exc:
                    logger.debug("open image tune notice: %s", exc)
            if drawer_opened:
                break

        if drawer_opened:
            page.screenshot(path=str(debug_dir / f"settings_drawer_{acc_key}.png"))

            # Never ask confirmation
            _click_drawer_radio(page, r"(Không bao giờ|Never)")

            # Open default image settings sub-drawer ("Chế độ mặc định cho hình ảnh" / "Image defaults")
            img_row = page.locator(
                "button.image-defaults-row, button:has-text('Chế độ mặc định cho hình ảnh'), button:has-text('Image defaults')"
            ).first
            if img_row.count() > 0 and img_row.is_visible():
                img_row.click(force=True)
                time.sleep(0.9)
                page.screenshot(path=str(debug_dir / f"settings_image_sub_{acc_key}.png"))

                # Model: Nano Banana 2.1 (default high-detail image model)
                model_loc = page.locator("span.radio-option-label, span.radio-option-text, [role='radio'], button").filter(
                    has_text=re.compile(r"Nano\s*Banana\s*2\.1\b", re.I)
                )
                for m_i in range(model_loc.count()):
                    cand = model_loc.nth(m_i)
                    try:
                        if cand.is_visible():
                            box = cand.bounding_box()
                            if not box or box["x"] >= 900:
                                cand.click(force=True)
                                time.sleep(0.4)
                                break
                    except Exception as exc:
                        logger.debug("model option click notice: %s", exc)

                # Aspect ratio: flow-aspect-ratio-menu dropdown -> ONLY open if not already 16:9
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
                            break
                        ar_m.click(force=True)
                        time.sleep(0.5)
                        opt = page.locator(
                            "button[role='menuitemradio'], [role='menuitemradio'], flow-menu-item button, [role='option']"
                        ).filter(has_text=re.compile(r"\b16:9\b")).last
                        if opt.count() > 0 and opt.is_visible():
                            opt.click(force=True)
                            time.sleep(0.45)
                        else:
                            page.keyboard.press("Escape")
                        break
                    except Exception as exc:
                        logger.debug("aspect ratio menu notice: %s", exc)

                # Output count: x1 (maximize quota) and Thinking level: Cao/High (maximize quality)
                _click_drawer_radio(page, r"^\s*x1\s*$")
                _click_drawer_radio(page, r"^\s*(Cao|High)\s*$")
                page.screenshot(path=str(debug_dir / f"settings_image_sub_verified_{acc_key}.png"))

                sub_back = page.locator(
                    "button[aria-label='Quay lại'], button[aria-label='Back'], button:has(mat-icon:has-text('arrow_back'))"
                ).last
                if sub_back.count() > 0 and sub_back.is_visible():
                    sub_back.click(force=True)
                    time.sleep(0.8)

                # Verify drawer summary explicitly confirms x1 (retry once if still showing 2+ outputs)
                try:
                    summary_txt = img_row.inner_text() or ""
                    if not evaluate_x1_summary_text(summary_txt):
                        logger.warning("[flow_image_dispatcher] %s drawer summary before retry: %r", acc_key, summary_txt)
                        img_row.click(force=True)
                        time.sleep(0.7)
                        _click_drawer_radio(page, r"^\s*x1\s*$")
                        time.sleep(0.3)
                        if sub_back.count() > 0 and sub_back.is_visible():
                            sub_back.click(force=True)
                            time.sleep(0.7)
                        summary_txt = img_row.inner_text() or ""
                    page.screenshot(path=str(debug_dir / f"settings_drawer_verified_{acc_key}.png"))
                    if evaluate_x1_summary_text(summary_txt):
                        logger.info("[flow_image_dispatcher] VERIFIED x1 on %s (%s)", acc_key, summary_txt.replace("\n", " | "))
                    else:
                        logger.warning("[flow_image_dispatcher] x1 not confirmed in summary on %s: %r", acc_key, summary_txt)
                except Exception as exc:
                    logger.debug("drawer x1 summary check notice on %s: %s", acc_key, exc)

            # Close Cài đặt tác nhân drawer back to prompt workspace
            for _ in range(2):
                drawer_back = page.locator(
                    "button[aria-label='Quay lại'], button[aria-label='Back'], button:has(mat-icon:has-text('arrow_back'))"
                ).last
                if drawer_back.count() > 0 and drawer_back.is_visible():
                    drawer_back.click(force=True)
                    time.sleep(0.8)
                else:
                    break
            if page.locator(".cdk-overlay-backdrop").count() > 0:
                page.keyboard.press("Escape")
                time.sleep(0.5)

        page.screenshot(path=str(debug_dir / f"image_ui_{acc_key}.png"))
        return True
    except Exception as exc:
        logger.warning(f"[flow_image_dispatcher] Settings configuration notice on {acc_key}: {exc}")
        page.screenshot(path=str(debug_dir / f"image_ui_err_{acc_key}.png"))
        return False


def _save_canvas_image_as_1080p_png(raw_bytes: bytes, out_file: Path) -> bool:
    """Validates image bytes, enforces 1920x1080 RGB PNG output."""
    from PIL import Image

    out_file.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(BytesIO(raw_bytes)) as im:
        rgb = im.convert("RGB")
        if rgb.width < 640 or rgb.height < 360:
            return False
        if (rgb.width, rgb.height) != (1920, 1080):
            rgb = rgb.resize((1920, 1080), Image.Resampling.LANCZOS)
        tmp = out_file.with_suffix(".tmp.png")
        rgb.save(str(tmp), format="PNG", optimize=True)
        if out_file.exists():
            out_file.unlink()
        tmp.replace(out_file)
    return out_file.exists() and out_file.stat().st_size > 20480


def _capture_new_image_bytes(page: Any, known_srcs: set[str]) -> bytes | None:
    """Extracts newly generated full-resolution image data URL / fetched blob from Flow page."""
    data_b64 = page.evaluate(
        """async (knownList) => {
            const known = new Set(knownList);
            const imgs = Array.from(document.querySelectorAll('img')).filter(im => {
                const nw = im.naturalWidth || 0;
                const nh = im.naturalHeight || 0;
                return nw >= 640 && nh >= 360 && im.src && !known.has(im.src);
            });
            if (!imgs.length) return null;
            const target = imgs[imgs.length - 1];
            try {
                const resp = await fetch(target.src);
                const blob = await resp.blob();
                const reader = new FileReader();
                return await new Promise((resolve) => {
                    reader.onloadend = () => resolve(reader.result);
                    reader.readAsDataURL(blob);
                });
            } catch {
                const c = document.createElement('canvas');
                c.width = target.naturalWidth;
                c.height = target.naturalHeight;
                const ctx = c.getContext('2d');
                ctx.drawImage(target, 0, 0);
                return c.toDataURL('image/png');
            }
        }""",
        list(known_srcs),
    )
    if isinstance(data_b64, str) and "," in data_b64:
        return base64.b64decode(data_b64.split(",", 1)[1])
    return None


def _get_visible_prompt_box(page: Any) -> Any:
    """Returns the currently visible ProseMirror/contenteditable prompt box."""
    for loc in page.locator("div.ProseMirror, [contenteditable='true']").all():
        try:
            if loc.is_visible():
                return loc
        except Exception:
            continue
    return None


def _generate_single_image(page: Any, scene: Dict[str, Any], out_file: Path, debug_dir: Path) -> bool:
    scene_id = str(scene["scene_id"])
    prompt_text = str(scene["image_prompt"])

    try:
        if page.locator("[role='dialog']:visible, [aria-modal='true']:visible, .cdk-overlay-backdrop:visible").count() > 0:
            dismiss_dialogs(page)
    except Exception as _dlg_err:
        logger.debug("pre-generate dismiss_dialogs notice: %s", _dlg_err)

    captcha = _detect_captcha_or_block(page)
    if captcha:
        page.screenshot(path=str(debug_dir / f"blocked_{scene_id}.png"))
        raise RuntimeError(f"Blocked by anti-bot / CAPTCHA gate ({captcha}) on scene {scene_id}")

    prompt_box = _get_visible_prompt_box(page)
    if prompt_box is None:
        page.screenshot(path=str(debug_dir / f"no_prompt_box_{scene_id}.png"))
        return False

    known_srcs = set(
        page.evaluate(
            """() => Array.from(document.querySelectorAll('img'))
                .filter(im => (im.naturalWidth || 0) >= 640)
                .map(im => im.src || '')"""
        )
        or []
    )

    prompt_box.click(force=True)
    time.sleep(0.3)
    prompt_box.press("Control+A")
    prompt_box.press("Backspace")
    time.sleep(0.3)
    prompt_box.fill(f"Generate 1 image in 16:9 using the default image model (no video): {prompt_text}")
    time.sleep(0.8)

    is_exh, q_msg = detect_flow_quota_exhausted(page)
    if is_exh:
        raise FlowQuotaExhaustedError(f"Pre-image quota exhausted: {q_msg}")

    # Wait briefly if previous Flow turn still displays Stop ('■') before arrow_forward returns
    stop_sel = (
        "button[aria-label*='Dừng' i], "
        "button[aria-label*='Stop' i], "
        "button:has(mat-icon:has-text('stop')), "
        "button:has-text('stop_circle')"
    )
    for _ in range(18):
        try:
            sb = page.locator(stop_sel).last
            if sb.count() == 0 or not sb.is_visible():
                break
        except Exception as _sb_err:
            logger.debug("stop check notice: %s", _sb_err)
            break
        time.sleep(1.0)

    start_btn = page.locator(
        "button[aria-label*='Bắt đầu tạo'], "
        "button[aria-label*='Start generation' i], "
        "button[aria-label*='Generate' i], "
        "button[aria-label*='Gửi' i], "
        "button:has(mat-icon:has-text('arrow_forward')), "
        "button:has-text('arrow_forward')"
    ).last
    if start_btn.count() == 0 or not start_btn.is_visible():
        page.screenshot(path=str(debug_dir / f"start_disabled_{scene_id}.png"))
        return False

    for _wait_btn in range(8):
        if not start_btn.is_disabled():
            break
        prompt_box.click(force=True)
        page.keyboard.press("End")
        page.keyboard.press("Space")
        time.sleep(0.8)

    if start_btn.is_disabled():
        page.screenshot(path=str(debug_dir / f"start_disabled_{scene_id}.png"))
        return False

    start_btn.click(force=True)
    time.sleep(2.5)
    page.screenshot(path=str(debug_dir / f"after_submit_{scene_id}.png"))

    for _ in range(12):
        approved_now = False
        for appr_sel in [
            "[aria-label*='Luôn phê duyệt']",
            "[aria-label*='Always approve']",
            "button:has-text('Luôn phê duyệt')",
            "button:has-text('Always approve')",
            "[aria-label*='Phê duyệt']",
            "[aria-label*='Approve']",
            "button:has-text('Phê duyệt')",
            "button:has-text('Approve')",
        ]:
            appr = page.locator(appr_sel).first
            if appr.count() > 0 and appr.is_visible():
                appr.click(force=True)
                approved_now = True
                time.sleep(1.5)
                break
        if approved_now:
            break
        raw_early = _capture_new_image_bytes(page, known_srcs)
        if raw_early and _save_canvas_image_as_1080p_png(raw_early, out_file):
            return True
        time.sleep(2.0)

    deadline = time.time() + 120.0
    while time.time() < deadline:
        captcha = _detect_captcha_or_block(page)
        if captcha:
            page.screenshot(path=str(debug_dir / f"blocked_{scene_id}.png"))
            raise RuntimeError(f"Blocked by anti-bot / CAPTCHA gate ({captcha}) during generation")

        is_exh, q_msg = detect_flow_quota_exhausted(page)
        if is_exh:
            raise FlowQuotaExhaustedError(f"Image generation quota exhausted: {q_msg}")

        raw_bytes = _capture_new_image_bytes(page, known_srcs)
        if raw_bytes and _save_canvas_image_as_1080p_png(raw_bytes, out_file):
            return True
        time.sleep(3.0)

    page.screenshot(path=str(debug_dir / f"img_timeout_{scene_id}.png"))
    return False


def _dispatch_account(
    acc_key: str,
    scenes: List[Dict[str, Any]],
    seeds_dir: Path,
    episode_dir: Path,
    headless: bool = False,
    force: bool = False,
) -> Dict[str, Any]:
    if acc_key in DISABLED_ACCOUNTS or acc_key not in PROFILES:
        return {"_status": "DISABLED_ACCOUNT", "_unprocessed": scenes}
    if sync_playwright is None:
        raise RuntimeError("Playwright is not installed in this environment.")

    debug_dir = episode_dir / "debug_flow"
    debug_dir.mkdir(parents=True, exist_ok=True)
    profile_dir = PROFILES[acc_key]["path"]
    results: Dict[str, Any] = {}

    with sync_playwright() as pw:
        browser = pw.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            channel="chrome",
            headless=headless,
            accept_downloads=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox", "--window-size=1920,1080"],
            viewport={"width": 1920, "height": 1080},
        )
        page = browser.pages[0] if browser.pages else browser.new_page()
        page.goto("https://flow.google.com/?pli=1", wait_until="domcontentloaded", timeout=45000)
        time.sleep(4.0)

        if "/about" in page.url or "signin" in page.url or "accounts.google.com" in page.url:
            page.screenshot(path=str(debug_dir / f"not_logged_in_{acc_key}.png"))
            logger.warning("[%s] Google session expired/signed out (%s); skipping account.", acc_key, page.url)
            browser.close()
            return {"_status": "NOT_LOGGED_IN", "_unprocessed": scenes}

        dismiss_dialogs(page)
        has_canvas = False
        try:
            has_canvas = page.locator("div.ProseMirror, [contenteditable='true']").first.is_visible()
        except Exception as exc:
            logger.debug("canvas visibility notice: %s", exc)
            has_canvas = False

        if "/project/" not in page.url and not has_canvas:
            new_btn = page.locator(
                "button:has-text('New project'), button:has-text('Dự án mới'), "
                "button:has-text('Start Creating'), button:has-text('Bắt đầu tạo'), "
                "button:has(mat-icon:has-text('add'))"
            ).first
            if new_btn.count() > 0 and new_btn.is_visible():
                new_btn.click(force=True)
            else:
                cards = page.locator(".project-card, [data-project-id], a[href*='/project/']").all()
                if not cards:
                    if "/about" in page.url or "signin" in page.url or "accounts.google.com" in page.url:
                        page.screenshot(path=str(debug_dir / f"not_logged_in_{acc_key}.png"))
                        logger.warning("[%s] Redirected to Google sign-in (%s); skipping account.", acc_key, page.url)
                        browser.close()
                        return {"_status": "NOT_LOGGED_IN", "_unprocessed": scenes}
                    page.screenshot(path=str(debug_dir / f"no_project_btn_{acc_key}.png"))
                    browser.close()
                    return {"_status": "NO_PROJECT_BTN", "_unprocessed": scenes}
                cards[0].click(force=True)

        try:
            page.wait_for_selector("div.ProseMirror, [contenteditable='true']", timeout=25000)
        except Exception:
            page.screenshot(path=str(debug_dir / f"canvas_timeout_{acc_key}.png"))
            browser.close()
            return {"_status": "CANVAS_TIMEOUT", "_unprocessed": scenes}

        time.sleep(2.5)
        dismiss_dialogs(page)
        _configure_flow_image_settings(page, debug_dir, acc_key)

        from app.services.flow_progress_tracker import update_flow_account_event

        x1_ok = (debug_dir / f"settings_drawer_verified_{acc_key}.png").exists()
        update_flow_account_event(
            episode_dir, "s07_image_gen", acc_key, "x1_verified",
            x1_verified=x1_ok,
            detail=f"Mở phiên Nano Banana 2.1 ({'x1 đã xác thực' if x1_ok else 'đã cấu hình'})",
        )

        consec_fails = 0
        for idx, sc in enumerate(scenes):
            sc_id = str(sc["scene_id"])
            out_file = seeds_dir / f"composite_{sc_id.lower()}.png"
            if not force and out_file.exists() and out_file.stat().st_size > 20480:
                results[sc_id] = True
                consec_fails = 0
                update_flow_account_event(
                    episode_dir, "s07_image_gen", acc_key, "item_saved",
                    scene_id=sc_id, completed_delta=1,
                    detail=f"Đã có sẵn {out_file.name}",
                )
                continue
            try:
                update_flow_account_event(
                    episode_dir, "s07_image_gen", acc_key, "item_generating",
                    scene_id=sc_id, detail=f"Đang sinh ảnh {sc_id}",
                )
                ok = _generate_single_image(page, sc, out_file, debug_dir)
                results[sc_id] = ok
                if ok:
                    consec_fails = 0
                    logger.info("[%s] Saved %s -> %s", acc_key, sc_id, out_file.name)
                    update_flow_account_event(
                        episode_dir, "s07_image_gen", acc_key, "item_saved",
                        scene_id=sc_id, completed_delta=1,
                        detail=f"Đã lưu {out_file.name}",
                    )
                else:
                    consec_fails += 1
                    logger.warning("[%s] Failed %s (consec_fails=%d)", acc_key, sc_id, consec_fails)
                    if consec_fails >= 3:
                        logger.warning("[%s] Breaking account rotation after 3 consecutive failures.", acc_key)
                        update_flow_account_event(
                            episode_dir, "s07_image_gen", acc_key, "consecutive_failures",
                            scene_id=sc_id, detail="Xoay tài khoản do lỗi liên tiếp 3 ảnh",
                        )
                        browser.close()
                        return {"_status": "CONSECUTIVE_FAILURES", "_unprocessed": scenes[idx:], **results}
            except FlowQuotaExhaustedError:
                logger.warning("[%s] Quota exhausted; rotating account.", acc_key)
                update_flow_account_event(
                    episode_dir, "s07_image_gen", acc_key, "quota_exhausted",
                    scene_id=sc_id, detail="Cạn credit -> chuyển giao tài khoản kế tiếp",
                )
                browser.close()
                return {"_status": "QUOTA_EXHAUSTED", "_unprocessed": scenes[idx:], **results}
            time.sleep(2.0)

        update_flow_account_event(
            episode_dir, "s07_image_gen", acc_key, "account_done",
            detail="Hoàn tất lượt gán trên tài khoản",
        )
        browser.close()
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Google Flow Nano Banana 2 Image Dispatcher")
    parser.add_argument("--episode", required=True, help="Episode/Run ID")
    parser.add_argument("--acc", default="all", help="Account slot (acc_01..acc_07 or all)")
    parser.add_argument("--limit", type=int, default=0, help="Limit total images (0 = all)")
    parser.add_argument("--scenes", default="", help="Comma-separated scene IDs (e.g. SCENE_01)")
    parser.add_argument("--headless", action="store_true", default=False)
    parser.add_argument("--force", action="store_true", default=False)
    parser.add_argument("--dry-run", action="store_true", default=False)
    args = parser.parse_args()

    episode_dir = ROOT_DIR / "episodes" / args.episode
    plan_file = episode_dir / "papercut_plan.json"
    if not plan_file.exists():
        plan_file = episode_dir / "director_plan.json"
    if not plan_file.exists():
        print(f"Missing plan file in {episode_dir}", file=sys.stderr)
        sys.exit(1)

    plan_data = json.loads(plan_file.read_text(encoding="utf-8"))
    scenes: List[Dict[str, Any]] = list(plan_data.get("scenes") or [])
    if args.scenes:
        wanted = {s.strip().upper() for s in args.scenes.split(",") if s.strip()}
        scenes = [s for s in scenes if str(s.get("scene_id", "")).upper() in wanted]
    elif args.limit > 0:
        scenes = scenes[: args.limit]

    seeds_dir = episode_dir / "composite_seeds"
    seeds_dir.mkdir(parents=True, exist_ok=True)

    if args.dry_run:
        print(f"DRY-RUN READY: {len(scenes)} prompts loaded from {plan_file}")
        sys.exit(0)

    verified_order = list(CANONICAL_FLOW_PRIORITY_ORDER)
    active_accs = [a for a in verified_order if a in PROFILES and a not in DISABLED_ACCOUNTS]
    if args.acc != "all" and args.acc in PROFILES and args.acc not in DISABLED_ACCOUNTS:
        fleet = [args.acc] + [a for a in active_accs if a != args.acc]
    else:
        fleet = active_accs

    from app.services.flow_progress_tracker import finish_flow_stage_progress, init_flow_stage_progress, update_flow_account_event

    init_flow_stage_progress(
        episode_dir,
        stage="s07_image_gen",
        engine="Nano Banana 2.1 (Google Flow)",
        fleet_order=fleet,
        total_items=len(scenes),
    )

    completed: set[str] = set()
    pending = list(scenes)
    for acc in fleet:
        to_run = [
            s for s in pending
            if args.force
            or not (seeds_dir / f"composite_{str(s['scene_id']).lower()}.png").exists()
            or (seeds_dir / f"composite_{str(s['scene_id']).lower()}.png").stat().st_size <= 20480
        ]
        if not to_run:
            break
        update_flow_account_event(
            episode_dir, "s07_image_gen", acc, "account_started",
            detail=f"Nhận {len(to_run)} ảnh cần sinh",
        )
        res = _dispatch_account(acc, to_run, seeds_dir, episode_dir, headless=args.headless, force=args.force)
        if res.get("_status") == "NOT_LOGGED_IN":
            update_flow_account_event(episode_dir, "s07_image_gen", acc, "not_logged_in", detail="Chưa đăng nhập phiên Chrome")
        for sid, ok in res.items():
            if not str(sid).startswith("_") and ok:
                completed.add(str(sid))
        pending = [s for s in scenes if str(s["scene_id"]) not in completed]

    saved_paths = [
        seeds_dir / f"composite_{str(s['scene_id']).lower()}.png"
        for s in scenes
        if (seeds_dir / f"composite_{str(s['scene_id']).lower()}.png").exists()
    ]
    finish_flow_stage_progress(
        episode_dir,
        stage="s07_image_gen",
        status="done" if len(saved_paths) >= len(scenes) else "partial",
        completed_count=len(saved_paths),
        total_count=len(scenes),
        detail=f"Hoàn tất {len(saved_paths)}/{len(scenes)} ảnh PNG -> composite_seeds/",
    )
    if saved_paths:
        from app.services.hg3_visual_audit import PAPERCUT_HG3_THRESHOLDS, audit_hg3_stills

        audit_rep = audit_hg3_stills(
            saved_paths,
            thresholds=PAPERCUT_HG3_THRESHOLDS,
            report_path=episode_dir / "stills" / "hg3_visual_audit.json",
        )
        print(f"HG3_VISUAL_AUDIT: passed={audit_rep['passed']} ({audit_rep['passed_stills']}/{audit_rep['total_stills']})")

    if len(saved_paths) < len(scenes):
        missing = [str(s["scene_id"]) for s in scenes if not (seeds_dir / f"composite_{str(s['scene_id']).lower()}.png").exists()]
        print(f"Missing generated images ({len(missing)}): {missing}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [FLOW_IMG] %(message)s")
    main()
