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
    """Detects CAPTCHA or bot gates without ever bypassing them (Anti-CAPTCHA Iron Law)."""
    try:
        hit = page.evaluate("""() => {
            const text = (document.body ? document.body.innerText : '').toLowerCase();
            if (text.includes('verify you are human') || text.includes("i'm not a robot")) return 'human_verification';
            if (document.querySelector('iframe[src*="recaptcha"], iframe[src*="turnstile"], .g-recaptcha')) return 'captcha_iframe';
            return '';
        }""")
        return str(hit or "")
    except Exception as exc:
        logger.debug("captcha check notice: %s", exc)
        return ""


def _configure_flow_image_settings(page: Any, debug_dir: Path, acc_key: str) -> bool:
    """Switches Google Flow canvas to Image generation mode, Nano Banana 2, 16:9, x1."""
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

        # 2. Open tune / model settings drawer if available
        tune_btn = page.locator(
            "button.agent-action-button:has-text('tune'), "
            "button[aria-label*='Settings']:has-text('tune'), "
            "button[aria-label*='Cài đặt']:has-text('tune'), "
            "button:has-text('tune')"
        ).last
        if tune_btn.count() > 0 and tune_btn.is_visible():
            tune_btn.click(force=True)
            time.sleep(1.5)

            # Never ask confirmation
            never_opt = page.locator("mat-radio-button, [role='radio'], span").filter(
                has_text=re.compile(r"(Không bao giờ|Never)", re.I)
            ).first
            if never_opt.count() > 0 and never_opt.is_visible():
                never_opt.click(force=True)
                time.sleep(0.4)

            # Switch to Image tab inside settings drawer if present
            img_tab = page.locator(".cdk-overlay-pane button:has-text('Image'), .cdk-overlay-pane button:has-text('Hình ảnh')").first
            if img_tab.count() > 0 and img_tab.is_visible():
                img_tab.click(force=True)
                time.sleep(0.5)

            # Select Nano Banana 2 model if selector appears
            for model_btn_sel in [
                "button:has-text('Nano Banana')",
                "button:has-text('Imagen')",
                ".cdk-overlay-pane [role='combobox']",
            ]:
                mb = page.locator(model_btn_sel).first
                if mb.count() > 0 and mb.is_visible():
                    txt = mb.text_content() or ""
                    if "nano banana 2" not in txt.lower():
                        mb.click(force=True)
                        time.sleep(0.6)
                        opt = page.locator("[role='menuitem'], [role='option'], button, span").filter(
                            has_text=re.compile(r"Nano\s*Banana\s*2", re.I)
                        ).first
                        if opt.count() > 0 and opt.is_visible():
                            opt.click(force=True)
                            time.sleep(0.4)
                    break

            # Enforce 16:9 aspect ratio & x1 count
            ar_16_9 = page.locator("button:has-text('16:9')").first
            if ar_16_9.count() > 0 and ar_16_9.is_visible():
                ar_16_9.click(force=True)
                time.sleep(0.3)

            cnt_x1 = page.locator("button:has-text('x1'), button:has-text('1')").first
            if cnt_x1.count() > 0 and cnt_x1.is_visible():
                cnt_x1.click(force=True)
                time.sleep(0.3)

            save_btn = page.locator("button:has-text('Lưu'), button:has-text('Save')").first
            if save_btn.count() > 0 and save_btn.is_visible() and save_btn.is_enabled():
                save_btn.click(force=True)
                time.sleep(1.2)
            elif page.locator(".cdk-overlay-backdrop").count() > 0:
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


def _generate_single_image(page: Any, scene: Dict[str, Any], out_file: Path, debug_dir: Path) -> bool:
    scene_id = str(scene["scene_id"])
    prompt_text = str(scene["image_prompt"])

    captcha = _detect_captcha_or_block(page)
    if captcha:
        page.screenshot(path=str(debug_dir / f"blocked_{scene_id}.png"))
        raise RuntimeError(f"Blocked by anti-bot / CAPTCHA gate ({captcha}) on scene {scene_id}")

    prompt_box = page.locator("div.ProseMirror, [contenteditable='true']").first
    if prompt_box.count() == 0:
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
    prompt_box.fill(prompt_text)
    time.sleep(0.8)

    is_exh, q_msg = detect_flow_quota_exhausted(page)
    if is_exh:
        raise FlowQuotaExhaustedError(f"Pre-image quota exhausted: {q_msg}")

    start_btn = page.locator(
        "button[aria-label*='Bắt đầu tạo'], "
        "button[aria-label*='Start generation' i], "
        "button[aria-label*='Generate' i], "
        "button:has-text('arrow_forward')"
    ).first
    if start_btn.count() == 0 or not start_btn.is_visible() or start_btn.is_disabled():
        page.screenshot(path=str(debug_dir / f"start_disabled_{scene_id}.png"))
        return False

    start_btn.click(force=True)
    time.sleep(2.5)

    for appr_sel in ["[aria-label*='Always approve']", "[aria-label*='Approve']", "button:has-text('Phê duyệt')", "button:has-text('Approve')"]:
        appr = page.locator(appr_sel).first
        if appr.count() > 0 and appr.is_visible():
            appr.click(force=True)
            time.sleep(1.0)
            break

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
        time.sleep(2.5)

        if "/about" in page.url or "signin" in page.url or "accounts.google.com" in page.url:
            page.screenshot(path=str(debug_dir / f"not_logged_in_{acc_key}.png"))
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

        time.sleep(2.0)
        dismiss_dialogs(page)
        _configure_flow_image_settings(page, debug_dir, acc_key)

        for idx, sc in enumerate(scenes):
            sc_id = str(sc["scene_id"])
            out_file = seeds_dir / f"composite_{sc_id.lower()}.png"
            if not force and out_file.exists() and out_file.stat().st_size > 20480:
                results[sc_id] = True
                continue
            try:
                results[sc_id] = _generate_single_image(page, sc, out_file, debug_dir)
            except FlowQuotaExhaustedError:
                browser.close()
                return {"_status": "QUOTA_EXHAUSTED", "_unprocessed": scenes[idx:], **results}
            time.sleep(2.0)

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

    verified_order = ["acc_04", "acc_02", "acc_07", "acc_03", "acc_01"]
    active_accs = [a for a in verified_order if a in PROFILES and a not in DISABLED_ACCOUNTS]
    if args.acc != "all" and args.acc in PROFILES and args.acc not in DISABLED_ACCOUNTS:
        fleet = [args.acc] + [a for a in active_accs if a != args.acc]
    else:
        fleet = active_accs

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
        res = _dispatch_account(acc, to_run, seeds_dir, episode_dir, headless=args.headless, force=args.force)
        for sid, ok in res.items():
            if not str(sid).startswith("_") and ok:
                completed.add(str(sid))
        pending = [s for s in scenes if str(s["scene_id"]) not in completed]

    saved_paths = [
        seeds_dir / f"composite_{str(s['scene_id']).lower()}.png"
        for s in scenes
        if (seeds_dir / f"composite_{str(s['scene_id']).lower()}.png").exists()
    ]
    if saved_paths:
        from app.services.hg3_visual_audit import audit_hg3_stills

        audit_rep = audit_hg3_stills(saved_paths, report_path=episode_dir / "stills" / "hg3_visual_audit.json")
        print(f"HG3_VISUAL_AUDIT: passed={audit_rep['passed']} ({audit_rep['passed_stills']}/{audit_rep['total_stills']})")

    if len(saved_paths) < len(scenes):
        missing = [str(s["scene_id"]) for s in scenes if not (seeds_dir / f"composite_{str(s['scene_id']).lower()}.png").exists()]
        print(f"Missing generated images ({len(missing)}): {missing}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [FLOW_IMG] %(message)s")
    main()
