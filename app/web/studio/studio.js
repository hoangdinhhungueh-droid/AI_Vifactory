(() => {
  "use strict";

  const state = {
    overview: null,
    episodes: [],
    activeRunId: null,
    activeDetail: null,
    marketFilter: "ALL",
    searchText: "",
    sceneFilter: "",
    showVideoAll: false,
    activeJobId: null,
    jobSource: null,
    progressSource: null,
    presetsMap: {},
  };

  const els = {
    rail: document.getElementById("left-rail"),
    btnToggleRail: document.getElementById("btn-toggle-rail"),
    btnRefresh: document.getElementById("btn-refresh-all"),
    btnOpenCreate: document.getElementById("btn-open-create"),
    tgSyncPill: document.getElementById("tg-sync-pill"),
    tgSyncDot: document.getElementById("tg-sync-dot"),
    tgSyncText: document.getElementById("tg-sync-text"),
    fleetPillText: document.getElementById("fleet-pill-text"),
    fleetList: document.getElementById("fleet-list"),
    fleetModelBadge: document.getElementById("fleet-model-badge"),
    epCount: document.getElementById("ep-count"),
    epSearch: document.getElementById("ep-search"),
    episodeList: document.getElementById("episode-list"),
    activeRunId: document.getElementById("active-run-id"),
    activeMarketBadge: document.getElementById("active-market-badge"),
    activePresetBadge: document.getElementById("active-preset-badge"),
    activeQcBadge: document.getElementById("active-qc-badge"),
    activeTitle: document.getElementById("active-title"),
    activeMeta: document.getElementById("active-meta"),
    statDuration: document.getElementById("stat-duration"),
    statScenes: document.getElementById("stat-scenes"),
    statSubkara: document.getElementById("stat-subkara"),
    stageStepper: document.getElementById("stage-stepper"),
    humanGatesBar: document.getElementById("human-gates-bar"),
    tabBtns: Array.from(document.querySelectorAll(".tab-btn")),
    tabPanels: Array.from(document.querySelectorAll(".tab-panel")),
    tabLineageCount: document.getElementById("tab-lineage-count"),
    tabScenesCount: document.getElementById("tab-scenes-count"),
    tabCuesCount: document.getElementById("tab-cues-count"),
    lineageSyncBadge: document.getElementById("lineage-sync-badge"),
    hgSyncCards: document.getElementById("hg-sync-cards"),
    rotS07Badge: document.getElementById("rot-s07-badge"),
    rotS07Body: document.getElementById("rot-s07-body"),
    rotS08Badge: document.getElementById("rot-s08-badge"),
    rotS08Body: document.getElementById("rot-s08-body"),
    lineageDirBadge: document.getElementById("lineage-dir-badge"),
    lineageChainList: document.getElementById("lineage-chain-list"),
    launchForm: document.getElementById("launch-form"),
    inputKeyword: document.getElementById("input-keyword"),
    selectMarket: document.getElementById("select-market"),
    selectPreset: document.getElementById("select-preset"),
    presetInfoLine: document.getElementById("preset-info-line"),
    chkBurnSub: document.getElementById("chk-burn-sub"),
    chkAutoMode: document.getElementById("chk-auto-mode"),
    btnLaunch: document.getElementById("btn-launch-pipeline"),
    launchFeedback: document.getElementById("launch-feedback"),
    selectJob: document.getElementById("select-job"),
    btnStopJob: document.getElementById("btn-stop-job"),
    jobLogConsole: document.getElementById("job-log-console"),
    manualScanForm: document.getElementById("manual-scan-form"),
    scanMarket: document.getElementById("scan-market"),
    scanMode: document.getElementById("scan-mode"),
    scanCustomTerm: document.getElementById("scan-custom-term"),
    btnRunManualScan: document.getElementById("btn-run-manual-scan"),
    btnSendVnTgCard: document.getElementById("btn-send-vn-tg-card"),
    scanFeedback: document.getElementById("scan-feedback"),
    scriptStatsBadge: document.getElementById("script-stats-badge"),
    scriptBeatsList: document.getElementById("script-beats-list"),
    sceneSearch: document.getElementById("scene-search"),
    btnShowImages: document.getElementById("btn-play-all-clips"),
    btnShowVideos: document.getElementById("btn-switch-to-videos"),
    storyboardGrid: document.getElementById("storyboard-grid"),
    subkaraFontBadge: document.getElementById("subkara-font-badge"),
    subkaraKfBadge: document.getElementById("subkara-kf-badge"),
    linkDownloadAss: document.getElementById("link-download-ass"),
    voicePlayer: document.getElementById("voice-player"),
    activeKaraokeBanner: document.getElementById("active-karaoke-banner"),
    subkaraCueList: document.getElementById("subkara-cue-list"),
    renderPreviewBadge: document.getElementById("render-preview-badge"),
    linkReviewBundle: document.getElementById("link-review-bundle"),
    linkMasterSheet: document.getElementById("link-master-sheet"),
    linkDownloadMp4: document.getElementById("link-download-mp4"),
    finalVideoPlayer: document.getElementById("final-video-player"),
    finalVideoEmpty: document.getElementById("final-video-empty"),
    qcMetricsGrid: document.getElementById("qc-metrics-grid"),
    chaptersList: document.getElementById("chapters-list"),
    authModal: document.getElementById("auth-modal"),
    btnCloseAuth: document.getElementById("btn-close-auth"),
    authForm: document.getElementById("auth-form"),
    inputApiToken: document.getElementById("input-api-token"),
    authError: document.getElementById("auth-error"),
  };

  function fmtDuration(sec) {
    if (sec === null || sec === undefined || Number.isNaN(Number(sec))) return "--";
    const s = Math.max(0, Math.round(Number(sec)));
    const m = Math.floor(s / 60);
    const r = s % 60;
    return `${m}:${String(r).padStart(2, "0")}`;
  }

  function fmtTimecode(sec) {
    if (sec === null || sec === undefined) return "0:00.0";
    const val = Math.max(0, Number(sec));
    const m = Math.floor(val / 60);
    const s = (val % 60).toFixed(1).padStart(4, "0");
    return `${m}:${s}`;
  }

  function fmtBytes(bytes) {
    const n = Number(bytes || 0);
    if (!n) return "";
    if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
    if (n >= 1024) return `${Math.round(n / 1024)} KB`;
    return `${n} B`;
  }

  function clearEl(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
  }

  function makeEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  async function apiJson(url, opts = {}) {
    const resp = await fetch(url, opts);
    if (resp.status === 401) {
      els.authModal.hidden = false;
      throw new Error("Unauthorized");
    }
    if (!resp.ok) {
      const txt = await resp.text();
      throw new Error(txt || `HTTP ${resp.status}`);
    }
    return resp.json();
  }

  function switchTab(tabName) {
    els.tabBtns.forEach((btn) => {
      const active = btn.dataset.tab === tabName;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-selected", active ? "true" : "false");
    });
    els.tabPanels.forEach((panel) => {
      const active = panel.id === `panel-${tabName}`;
      panel.classList.toggle("is-active", active);
      panel.hidden = !active;
    });
  }

  function renderOverview() {
    const ov = state.overview;
    if (!ov) return;
    const fleet = ov.flow_fleet || {};
    els.fleetPillText.textContent = `Omni Fleet: ${fleet.active_count || 0} Acc · ${fleet.output_mode || "x1"}`;
    els.fleetModelBadge.textContent = fleet.video_model || "Omni 1.2 Flash";

    clearEl(els.fleetList);
    (fleet.accounts || []).forEach((acc) => {
      const row = makeEl("div", "fleet-row");
      const left = makeEl("span", "fleet-id", acc.account_id);
      const badgeClass = acc.status === "active" ? "badge badge-ok" : "badge badge-neutral";
      const badgeLabel = acc.status === "active" ? `Active · ${acc.output_quota}` : "Đã tắt (hết Pro)";
      const right = makeEl("span", badgeClass, badgeLabel);
      if (acc.reason) row.title = acc.reason;
      row.append(left, right);
      els.fleetList.appendChild(row);
    });

    const curPreset = els.selectPreset.value || "papercut_stopmotion";
    clearEl(els.selectPreset);
    state.presetsMap = {};
    (ov.presets || []).forEach((p) => {
      state.presetsMap[p.name] = p;
      const opt = makeEl("option", "", `${p.name} (${Math.round(p.duration_min_s / 60)}–${Math.round(p.duration_max_s / 60)} phút)`);
      opt.value = p.name;
      els.selectPreset.appendChild(opt);
    });
    if (state.presetsMap["papercut_stopmotion"]) {
      els.selectPreset.value = state.presetsMap[curPreset] ? curPreset : "papercut_stopmotion";
    }
    updatePresetBanner();
  }

  function updatePresetBanner() {
    const p = state.presetsMap[els.selectPreset.value];
    if (!p) {
      els.presetInfoLine.textContent = "Chọn preset để xem thông số thời lượng & Subkara.";
      return;
    }
    els.presetInfoLine.textContent =
      `Mục tiêu: ${fmtDuration(p.duration_target_s)} (khung ${fmtDuration(p.duration_min_s)}–${fmtDuration(p.duration_max_s)}) · ` +
      `Nhịp cảnh: ${p.beat_duration_min_s}s–${p.beat_duration_max_s}s · Subkara mặc định: ${p.burn_subtitles_default ? "Bật" : "Tắt"}`;
    els.chkBurnSub.checked = Boolean(p.burn_subtitles_default);
  }

  function renderEpisodeList() {
    const q = state.searchText.trim().toLowerCase();
    const filtered = state.episodes.filter((ep) => {
      if (state.marketFilter !== "ALL" && ep.market !== state.marketFilter) return false;
      if (q) {
        const hay = `${ep.run_id} ${ep.title} ${ep.market}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
    els.epCount.textContent = String(filtered.length);
    clearEl(els.episodeList);

    if (!filtered.length) {
      els.episodeList.appendChild(makeEl("div", "empty-box", "Không tìm thấy tập nào khớp bộ lọc."));
      return;
    }

    filtered.forEach((ep) => {
      const btn = makeEl("button", `ep-card ${ep.run_id === state.activeRunId ? "is-selected" : ""}`);
      btn.type = "button";
      const top = makeEl("div", "ep-card-top");
      top.append(
        makeEl("span", "ep-card-id", ep.run_id),
        makeEl("span", `badge ${ep.has_final_mp4 ? "badge-ok" : "badge-neutral"} tabular`, ep.has_final_mp4 ? "MP4" : `${ep.done_stages}/${ep.total_stages}`)
      );
      const title = makeEl("div", "ep-card-title", ep.title || ep.run_id);
      const meta = makeEl("div", "ep-card-meta tabular");
      meta.append(
        makeEl("span", "", `${ep.market} · ${ep.scene_count || 0} cảnh`),
        makeEl("span", "", fmtDuration(ep.duration_sec))
      );
      btn.append(top, title, meta);
      btn.addEventListener("click", () => loadEpisodeDetail(ep.run_id));
      els.episodeList.appendChild(btn);
    });
  }

  function renderHumanGateControls(runId, gates) {
    clearEl(els.humanGatesBar);
    clearEl(els.hgSyncCards);

    (gates || []).forEach((g) => {
      // Compact top bar badge
      const chip = makeEl("div", "gate-chip");
      const statusBadge = g.status === "approved"
        ? makeEl("span", "badge badge-ok", `${g.gate_id}: Đã duyệt`)
        : g.status === "rejected"
          ? makeEl("span", "badge badge-fail", `${g.gate_id}: Từ chối`)
          : g.status === "awaiting_approval"
            ? makeEl("span", "badge badge-warn", `${g.gate_id}: Chờ duyệt`)
            : makeEl("span", "badge badge-neutral", `${g.gate_id}: Khóa`);
      chip.appendChild(statusBadge);
      if (g.status === "awaiting_approval") {
        const approveBtn = makeEl("button", "btn btn-primary btn-compact", "Duyệt & Tiếp");
        approveBtn.type = "button";
        approveBtn.addEventListener("click", () => decideGate(runId, g.gate_id, "approve", true));
        chip.appendChild(approveBtn);
      }
      els.humanGatesBar.appendChild(chip);

      // Detailed sync card inside Lineage tab
      const card = makeEl("div", "hg-sync-card");
      const top = makeEl("div", "hg-sync-top");
      const badgeCls = g.status === "approved" ? "badge-ok" : g.status === "rejected" ? "badge-fail" : g.status === "awaiting_approval" ? "badge-warn" : "badge-neutral";
      const badgeTxt = g.status === "approved" ? "Đã duyệt" : g.status === "rejected" ? "Từ chối" : g.status === "awaiting_approval" ? "Chờ duyệt" : "Đang khóa";
      top.append(makeEl("strong", "", `${g.gate_id} · ${g.label}`), makeEl("span", `badge ${badgeCls}`, badgeTxt));

      const srcTxt = g.source ? `Nguồn: ${g.source}` : "Nguồn: Chưa duyệt";
      const timeTxt = g.updated_at ? ` · ${g.updated_at}` : "";
      const meta = makeEl("div", "hg-sync-meta", `${srcTxt}${timeTxt}`);
      if (g.note) meta.textContent += ` · Ghi chú: ${g.note}`;

      const actions = makeEl("div", "inline-actions");
      const btnApprove = makeEl("button", "btn btn-primary btn-compact", "Duyệt & Tiếp");
      btnApprove.type = "button";
      btnApprove.disabled = !runId || g.status === "locked";
      btnApprove.addEventListener("click", () => decideGate(runId, g.gate_id, "approve", true));

      const btnReject = makeEl("button", "btn btn-danger btn-compact", "Từ Chối");
      btnReject.type = "button";
      btnReject.disabled = !runId || g.status === "locked";
      btnReject.addEventListener("click", () => decideGate(runId, g.gate_id, "reject", false));

      const btnPushTg = makeEl("button", "btn btn-secondary btn-compact", "Gửi Lên Telegram");
      btnPushTg.type = "button";
      btnPushTg.disabled = !runId;
      btnPushTg.addEventListener("click", () => pushGateToTelegram(runId, g.gate_id, btnPushTg));

      actions.append(btnApprove, btnReject, btnPushTg);
      card.append(top, meta, actions);
      els.hgSyncCards.appendChild(card);
    });
  }

  function renderRotationPanel(badgeEl, bodyEl, rot) {
    clearEl(bodyEl);
    if (!rot) {
      badgeEl.textContent = "Chưa chạy";
      badgeEl.className = "badge badge-neutral";
      bodyEl.appendChild(makeEl("div", "empty-box", "Chưa có telemetry vòng quay Playwright."));
      return;
    }

    const total = Number(rot.total_items || 0);
    const done = Number(rot.completed_items || 0);
    const pct = total > 0 ? Math.min(100, Math.round((done / total) * 100)) : 0;
    const st = rot.status || "pending";
    badgeEl.textContent = `${st.toUpperCase()} · ${done}/${total} (${pct}%)`;
    badgeEl.className = `badge tabular ${st === "done" ? "badge-ok" : st === "running" || st === "partial" ? "badge-warn" : "badge-neutral"}`;

    const wrap = makeEl("div", "rot-progress-wrap");
    const infoRow = makeEl("div", "scene-meta-row");
    infoRow.append(
      makeEl("span", "mono-tag", `Active: ${rot.active_account || "--"}${rot.current_scene_id ? " → " + rot.current_scene_id : ""}`),
      makeEl("span", "badge badge-ok", `Quota: ${rot.output_quota || "x1"}`)
    );
    const track = makeEl("div", "rot-progress-track");
    const fill = makeEl("div", "rot-progress-fill");
    fill.style.width = `${pct}%`;
    track.appendChild(fill);
    wrap.append(infoRow, track);
    bodyEl.appendChild(wrap);

    const accGrid = makeEl("div", "rot-acc-grid");
    const fleetOrder = rot.fleet_order || Object.keys(rot.accounts || {});
    fleetOrder.forEach((accId) => {
      const a = (rot.accounts || {})[accId] || { account_id: accId, status: "queued", completed_count: 0 };
      const cell = makeEl("div", "rot-acc-cell");
      const top = makeEl("div", "scene-meta-row");
      const stCls = a.status === "done" || a.status === "active" ? "badge-ok" : a.status === "quota_exhausted" || a.status === "offline" ? "badge-fail" : "badge-neutral";
      top.append(makeEl("strong", "fleet-id", accId), makeEl("span", `badge ${stCls}`, a.status || "queued"));
      const stats = makeEl("div", "tabular", `Đã xử lý: ${a.completed_count || 0}${a.x1_verified ? " · x1 OK" : ""}`);
      const evTxt = makeEl("div", "stat-label", a.last_event || "");
      cell.append(top, stats, evTxt);
      accGrid.appendChild(cell);
    });
    bodyEl.appendChild(accGrid);

    const events = rot.recent_events || [];
    if (events.length) {
      const evBox = makeEl("div", "rot-events-list");
      events.slice(-8).reverse().forEach((ev) => {
        evBox.appendChild(makeEl("div", "", `[${ev.account_id || "-"}] ${ev.scene_id ? ev.scene_id + ": " : ""}${ev.detail || ev.event}`));
      });
      bodyEl.appendChild(evBox);
    }
  }

  function renderAssetLineage(detail) {
    const lineage = detail.lineage || [];
    const fp = (detail.flow_progress || {}).stages || {};
    els.tabLineageCount.textContent = String(lineage.length);
    els.lineageDirBadge.textContent = `episodes/${detail.summary.run_id}/`;

    renderRotationPanel(els.rotS07Badge, els.rotS07Body, fp.s07_image_gen);
    renderRotationPanel(els.rotS08Badge, els.rotS08Body, fp.s08_video_gen);

    clearEl(els.lineageChainList);
    if (!lineage.length) {
      els.lineageChainList.appendChild(makeEl("div", "empty-box", "Chưa có dữ liệu chuỗi chuyển giao."));
      return;
    }

    lineage.forEach((step) => {
      const row = makeEl("div", "lineage-row");

      // Col 1: Stage & Runner
      const cStage = makeEl("div", "lineage-col");
      const stCls = step.status === "done" ? "badge-ok" : step.status === "running" ? "badge-warn" : step.status === "failed" ? "badge-fail" : "badge-neutral";
      cStage.append(
        makeEl("span", "lineage-col-label", "BƯỚC & MÔI TRƯỜNG"),
        makeEl("strong", "", step.label || step.stage),
        makeEl("span", `badge ${stCls}`, `${step.status}${step.latency_sec ? " · " + step.latency_sec + "s" : ""}`),
        makeEl("span", "stat-label", step.runner || "")
      );

      // Col 2: Inputs loaded
      const cIn = makeEl("div", "lineage-col");
      cIn.appendChild(makeEl("span", "lineage-col-label", "NẠP TỪ BƯỚC TRƯỚC (INPUT)"));
      const inList = makeEl("div", "asset-chip-list");
      (step.inputs || []).forEach((inp) => {
        const label = inp.count !== undefined ? `${inp.label} (${inp.count})` : inp.label;
        const chip = inp.url ? makeEl("a", "asset-chip", label) : makeEl("span", `asset-chip ${inp.exists ? "" : "asset-chip-missing"}`, label);
        if (inp.url) {
          chip.href = inp.url;
          chip.target = "_blank";
          chip.rel = "noopener";
        }
        inList.appendChild(chip);
      });
      cIn.appendChild(inList);

      // Col 3: Outputs stored
      const cOut = makeEl("div", "lineage-col");
      cOut.appendChild(makeEl("span", "lineage-col-label", `ASSET SINH RA & LƯU (${step.storage_dir})`));
      const outList = makeEl("div", "asset-chip-list");
      (step.outputs || []).forEach((out) => {
        const sizeNote = out.size_bytes ? ` · ${fmtBytes(out.size_bytes)}` : "";
        const cntNote = out.count !== undefined ? ` (${out.count})` : "";
        const txt = `${out.label}${cntNote}${sizeNote}`;
        const chip = out.url ? makeEl("a", "asset-chip", txt) : makeEl("span", `asset-chip ${out.exists ? "" : "asset-chip-missing"}`, txt);
        if (out.url) {
          chip.href = out.url;
          chip.target = "_blank";
          chip.rel = "noopener";
        }
        outList.appendChild(chip);
      });
      cOut.appendChild(outList);

      // Col 4: Handoff + Human Gate
      const cNext = makeEl("div", "lineage-col");
      cNext.append(
        makeEl("span", "lineage-col-label", "CHUYỂN GIAO & DUYỆT"),
        makeEl("span", "hg-sync-meta", step.handoff || "")
      );
      if (step.gate_after) {
        const g = step.gate_after;
        const gCls = g.status === "approved" ? "badge-ok" : g.status === "awaiting_approval" ? "badge-warn" : g.status === "rejected" ? "badge-fail" : "badge-neutral";
        cNext.appendChild(makeEl("span", `badge ${gCls}`, `${g.gate_id}: ${g.status}`));
      }

      row.append(cStage, cIn, cOut, cNext);
      els.lineageChainList.appendChild(row);
    });
  }

  function renderEpisodeDetail(detail) {
    const sum = detail.summary || {};
    const qc = detail.qc || {};
    const ren = detail.render || {};
    const sub = detail.subtitles || {};
    const tg = detail.telegram_sync || {};
    const scenes = detail.scenes || [];

    els.tgSyncText.textContent = tg.enabled
      ? `Telegram HG: Đồng bộ (${tg.poller_active ? "Poller ON" : "Broadcast ON"})`
      : "Telegram HG: Offline (Chưa bật bot)";
    els.tgSyncPill.className = `status-pill ${tg.enabled ? "status-pill-ok" : "status-pill-neutral"}`;
    els.tgSyncDot.className = `dot ${tg.enabled ? "dot-ok" : "dot-neutral"}`;

    els.activeRunId.textContent = sum.run_id || "--";
    els.activeMarketBadge.textContent = sum.market || "--";
    els.activePresetBadge.textContent = sum.preset || "--";
    els.activeQcBadge.textContent = qc.verdict ? `QC: ${qc.verdict}` : "QC: Chưa chạy";
    els.activeQcBadge.className = `badge ${qc.verdict === "PASS" ? "badge-ok" : qc.verdict ? "badge-fail" : "badge-neutral"}`;
    els.activeTitle.textContent = sum.title || sum.run_id || "AI Video Factory";
    els.activeMeta.textContent = `Cập nhật: ${sum.updated_at || "--"} · Tiến độ ${sum.done_stages || 0}/${sum.total_stages || 11} mốc`;

    els.statDuration.textContent = fmtDuration(qc.duration_sec || sum.duration_sec);
    els.statScenes.textContent = `${scenes.length} cảnh`;
    els.statSubkara.textContent = sub.has_karaoke_kf ? "Karaoke {\\kf}" : (sub.cues || []).length ? "ASS Tĩnh" : "Chưa có";
    els.tabScenesCount.textContent = String(scenes.length);
    els.tabCuesCount.textContent = String((sub.cues || []).length);

    clearEl(els.stageStepper);
    (detail.stages || []).forEach((st) => {
      const cls = st.status === "done"
        ? "stage-node stage-node-done"
        : st.status === "running"
          ? "stage-node stage-node-running"
          : st.status === "failed"
            ? "stage-node stage-node-failed"
            : "stage-node";
      const box = makeEl("div", cls);
      box.setAttribute("role", "listitem");
      box.append(
        makeEl("span", "stage-node-name", st.label),
        makeEl("span", "stage-node-state tabular", st.latency_sec ? `${st.status} · ${st.latency_sec}s` : st.status)
      );
      if (st.error) box.title = st.error;
      els.stageStepper.appendChild(box);
    });

    renderHumanGateControls(sum.run_id, detail.human_gates || []);
    renderAssetLineage(detail);
    renderScriptBeats(detail.script || {});
    renderStoryboard(scenes);
    renderSubkaraRoom(sub);
    renderFinalExport(ren, qc);
  }

  function renderScriptBeats(script) {
    const beats = script.beats || [];
    els.scriptStatsBadge.textContent = script.total_words ? `${script.total_words} units · ${fmtDuration(script.est_duration_s)}` : "--";
    clearEl(els.scriptBeatsList);
    if (!beats.length) {
      els.scriptBeatsList.appendChild(makeEl("div", "empty-box", "Tập này chưa có artifact kịch bản S03."));
      return;
    }
    beats.forEach((b) => {
      const box = makeEl("div", "beat-box");
      const head = makeEl("div", "scene-meta-row");
      head.append(
        makeEl("span", "mono-tag", b.beat_id || "BEAT"),
        makeEl("span", "badge badge-neutral tabular", `${(b.lines || []).length} câu`)
      );
      box.appendChild(head);
      (b.lines || []).forEach((ln) => {
        box.appendChild(makeEl("p", "beat-line", ln.text || ""));
      });
      els.scriptBeatsList.appendChild(box);
    });
  }

  function renderStoryboard(scenes) {
    const q = state.sceneFilter.trim().toLowerCase();
    const list = scenes.filter((sc) => {
      if (!q) return true;
      const hay = `${sc.scene_id} ${sc.narration} ${sc.hero_object || ""} ${sc.choreography_mode || ""}`.toLowerCase();
      return hay.includes(q);
    });
    clearEl(els.storyboardGrid);
    if (!list.length) {
      els.storyboardGrid.appendChild(makeEl("div", "empty-box", "Chưa có dữ liệu phân cảnh hoặc không khớp bộ lọc."));
      return;
    }

    list.forEach((sc) => {
      const card = makeEl("article", "scene-card");
      const mediaBox = makeEl("div", "scene-media-box");
      let showingClip = state.showVideoAll && Boolean(sc.clip_url);

      function paintMedia() {
        clearEl(mediaBox);
        if (showingClip && sc.clip_url) {
          const vid = document.createElement("video");
          vid.src = sc.clip_url;
          vid.controls = true;
          vid.loop = true;
          vid.playsInline = true;
          vid.preload = "metadata";
          mediaBox.appendChild(vid);
        } else if (sc.image_url) {
          const img = document.createElement("img");
          img.src = sc.image_url;
          img.alt = sc.scene_id;
          img.loading = "lazy";
          mediaBox.appendChild(img);
        } else {
          mediaBox.appendChild(makeEl("div", "empty-box", "Chưa có ảnh/clip"));
        }
      }
      paintMedia();

      const body = makeEl("div", "scene-body");
      const metaRow = makeEl("div", "scene-meta-row");
      metaRow.append(
        makeEl("span", "mono-tag tabular", `${sc.scene_id} · ${fmtTimecode(sc.start)} → ${fmtTimecode(sc.end)} (${Number(sc.duration_sec || 0).toFixed(1)}s)`),
        makeEl("span", "badge badge-neutral", sc.beat ? `Beat ${sc.beat}` : "Scene")
      );

      const narr = makeEl("p", "scene-narration", sc.narration || "(Không có lời thoại)");
      const hero = makeEl("p", "scene-hero", `${sc.choreography_mode || ""} · ${sc.hero_object || ""}`);

      const actionsRow = makeEl("div", "inline-actions");
      if (sc.clip_url) {
        const toggleBtn = makeEl("button", "btn btn-secondary btn-compact", showingClip ? "Xem Ảnh PNG" : "Phát Clip MP4");
        toggleBtn.type = "button";
        toggleBtn.addEventListener("click", () => {
          showingClip = !showingClip;
          toggleBtn.textContent = showingClip ? "Xem Ảnh PNG" : "Phát Clip MP4";
          paintMedia();
        });
        actionsRow.appendChild(toggleBtn);
      }

      const details = makeEl("details", "scene-details");
      details.appendChild(makeEl("summary", "", "Xem Prompt Ảnh & Video"));
      if (sc.image_prompt) details.appendChild(makeEl("pre", "prompt-pre", `IMAGE:\n${sc.image_prompt}`));
      if (sc.video_prompt) details.appendChild(makeEl("pre", "prompt-pre", `VIDEO:\n${sc.video_prompt}`));

      body.append(metaRow, narr, hero, actionsRow, details);
      card.append(mediaBox, body);
      els.storyboardGrid.appendChild(card);
    });
  }

  function renderSubkaraRoom(sub) {
    els.subkaraFontBadge.textContent = `Font: ${sub.font || "--"}`;
    els.subkaraKfBadge.textContent = sub.has_karaoke_kf ? "Karaoke {\\kf}: Bật" : "ASS Tĩnh (Chưa {\\kf})";
    els.subkaraKfBadge.className = `badge ${sub.has_karaoke_kf ? "badge-ok" : "badge-warn"}`;

    if (sub.ass_url) {
      els.linkDownloadAss.href = sub.ass_url;
      els.linkDownloadAss.hidden = false;
    } else {
      els.linkDownloadAss.hidden = true;
    }

    if (sub.audio_url) {
      if (els.voicePlayer.getAttribute("src") !== sub.audio_url) {
        els.voicePlayer.src = sub.audio_url;
      }
    } else {
      els.voicePlayer.removeAttribute("src");
    }

    const cues = sub.cues || [];
    clearEl(els.subkaraCueList);
    if (!cues.length) {
      els.subkaraCueList.appendChild(makeEl("div", "empty-box", "Chưa có dữ liệu subtitles.ass cho tập này."));
      return;
    }
    cues.forEach((cue) => {
      const btn = makeEl("button", "cue-row");
      btn.type = "button";
      btn.dataset.start = String(cue.start);
      btn.dataset.end = String(cue.end);
      btn.append(
        makeEl("span", "cue-time tabular", `${fmtTimecode(cue.start)}–${fmtTimecode(cue.end)}`),
        makeEl("span", "", cue.text || "")
      );
      btn.addEventListener("click", () => {
        if (els.voicePlayer.src) {
          els.voicePlayer.currentTime = Number(cue.start) || 0;
          els.voicePlayer.play().catch(() => {});
        }
      });
      els.subkaraCueList.appendChild(btn);
    });
  }

  function renderFinalExport(ren, qc) {
    if (ren.final_mp4_url) {
      if (els.finalVideoPlayer.getAttribute("src") !== ren.final_mp4_url) {
        els.finalVideoPlayer.src = ren.final_mp4_url;
      }
      els.finalVideoPlayer.hidden = false;
      els.finalVideoEmpty.hidden = true;
      els.linkDownloadMp4.href = ren.final_mp4_url;
      els.linkDownloadMp4.hidden = false;
    } else {
      els.finalVideoPlayer.removeAttribute("src");
      els.finalVideoPlayer.hidden = true;
      els.finalVideoEmpty.hidden = false;
      els.linkDownloadMp4.hidden = true;
    }

    const sheetUrl = ren.master_sheet_html_url || ren.master_sheet_png_url;
    if (sheetUrl) {
      els.linkMasterSheet.href = sheetUrl;
      els.linkMasterSheet.hidden = false;
    } else {
      els.linkMasterSheet.hidden = true;
    }

    if (state.activeRunId && els.linkReviewBundle) {
      els.linkReviewBundle.href = `/api/studio/episodes/${encodeURIComponent(state.activeRunId)}/review-bundle`;
      els.linkReviewBundle.hidden = false;
    } else if (els.linkReviewBundle) {
      els.linkReviewBundle.hidden = true;
    }

    if (els.renderPreviewBadge) {
      const mkt = ((state.activeDetail && state.activeDetail.summary && state.activeDetail.summary.market) || "").toUpperCase();
      els.renderPreviewBadge.hidden = mkt !== "VN";
    }

    const sizeMb = ren.file_size_bytes ? `${(ren.file_size_bytes / (1024 * 1024)).toFixed(1)} MB` : "Chưa có";
    const metrics = [
      ["Verdict QC", qc.verdict || "Chưa có"],
      ["Thời Lượng", qc.duration_sec ? fmtDuration(qc.duration_sec) : "Chưa có"],
      ["Dung Lượng MP4", sizeMb],
      ["Mean Motion", qc.mean_motion !== null && qc.mean_motion !== undefined ? `${qc.mean_motion}%` : "N/A"],
      ["Max Freeze", qc.max_freeze !== null && qc.max_freeze !== undefined ? `${qc.max_freeze}s` : "N/A"],
      ["Loudness", qc.loudness_lufs !== null && qc.loudness_lufs !== undefined ? `${qc.loudness_lufs} LUFS` : "N/A"],
    ];
    clearEl(els.qcMetricsGrid);
    metrics.forEach(([label, val]) => {
      const cell = makeEl("div", "qc-cell");
      cell.append(makeEl("span", "stat-label", label), makeEl("strong", "tabular", val));
      els.qcMetricsGrid.appendChild(cell);
    });

    const chapters = ren.chapters || [];
    clearEl(els.chaptersList);
    if (!chapters.length) {
      els.chaptersList.appendChild(makeEl("div", "empty-box", "Chưa có chapters.txt"));
      return;
    }
    chapters.forEach((ch) => {
      const btn = makeEl("button", "chapter-btn");
      btn.type = "button";
      btn.append(makeEl("span", "mono-tag tabular", ch.timecode), makeEl("span", "", ch.title));
      btn.addEventListener("click", () => {
        if (!els.finalVideoPlayer.hidden) {
          els.finalVideoPlayer.currentTime = Number(ch.start_sec) || 0;
          els.finalVideoPlayer.play().catch(() => {});
        }
      });
      els.chaptersList.appendChild(btn);
    });
  }

  function attachEpisodeProgressStream(runId) {
    if (state.progressSource) {
      state.progressSource.close();
      state.progressSource = null;
    }
    if (!runId) return;
    const es = new EventSource(`/api/studio/episodes/${encodeURIComponent(runId)}/progress/stream`);
    state.progressSource = es;
    es.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "progress" && state.activeRunId === runId && state.activeDetail) {
          const fp = (msg.flow_progress || {}).stages || {};
          renderRotationPanel(els.rotS07Badge, els.rotS07Body, fp.s07_image_gen);
          renderRotationPanel(els.rotS08Badge, els.rotS08Body, fp.s08_video_gen);
          if (msg.human_gates) renderHumanGateControls(runId, msg.human_gates);
          els.lineageSyncBadge.textContent = "SSE Live Active";
          els.lineageSyncBadge.className = "badge badge-ok";
        }
      } catch (_parseErr) {
        // Ignore non-JSON keepalive
      }
    };
    es.onerror = () => {
      es.close();
    };
  }

  async function loadEpisodeDetail(runId) {
    state.activeRunId = runId;
    renderEpisodeList();
    try {
      const detail = await apiJson(`/api/studio/episodes/${encodeURIComponent(runId)}`);
      state.activeDetail = detail;
      renderEpisodeDetail(detail);
      attachEpisodeProgressStream(runId);
    } catch (err) {
      if (err.message !== "Unauthorized") {
        els.activeMeta.textContent = `Lỗi tải tập ${runId}: ${err.message}`;
      }
    }
  }

  async function refreshJobs(autoAttachId = null) {
    try {
      const data = await apiJson("/api/studio/jobs");
      const jobs = data.jobs || [];
      clearEl(els.selectJob);
      if (!jobs.length) {
        els.selectJob.appendChild(makeEl("option", "", "Không có job"));
        els.btnStopJob.disabled = true;
        return;
      }
      jobs.forEach((j) => {
        const opt = makeEl("option", "", `${j.run_id} (${j.status})`);
        opt.value = j.job_id;
        els.selectJob.appendChild(opt);
      });
      const targetId = autoAttachId || state.activeJobId || jobs[0].job_id;
      els.selectJob.value = targetId;
      attachJobStream(targetId);
    } catch (err) {
      if (err.message !== "Unauthorized") {
        els.jobLogConsole.textContent = `Không tải được danh sách job: ${err.message}`;
      }
    }
  }

  function attachJobStream(jobId) {
    if (!jobId) return;
    if (state.jobSource) {
      state.jobSource.close();
      state.jobSource = null;
    }
    state.activeJobId = jobId;
    els.btnStopJob.disabled = false;
    els.jobLogConsole.textContent = "";

    const es = new EventSource(`/api/studio/jobs/${encodeURIComponent(jobId)}/stream`);
    state.jobSource = es;
    es.onmessage = (ev) => {
      try {
        const msg = JSON.parse(ev.data);
        if (msg.type === "log") {
          els.jobLogConsole.textContent += `${msg.line}\n`;
          els.jobLogConsole.scrollTop = els.jobLogConsole.scrollHeight;
        } else if (msg.type === "done") {
          els.jobLogConsole.textContent += `\n[JOB FINISHED] status=${msg.status} exit_code=${msg.exit_code}\n`;
          els.btnStopJob.disabled = true;
          es.close();
          loadAll(false);
        }
      } catch (_parseErr) {
        // Ignore non-JSON keepalive
      }
    };
    es.onerror = () => {
      els.btnStopJob.disabled = true;
      es.close();
    };
  }

  async function decideGate(runId, gateId, action, resume) {
    try {
      const res = await apiJson(`/api/studio/episodes/${encodeURIComponent(runId)}/gates/${encodeURIComponent(gateId)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, resume }),
      });
      if (res.job && res.job.job_id) {
        await refreshJobs(res.job.job_id);
        switchTab("create");
      } else {
        await loadEpisodeDetail(runId);
      }
    } catch (err) {
      els.launchFeedback.textContent = `Lỗi duyệt gate ${gateId}: ${err.message}`;
    }
  }

  async function pushGateToTelegram(runId, gateId, btn) {
    const prev = btn.textContent;
    btn.disabled = true;
    btn.textContent = "Đang gửi...";
    try {
      const res = await apiJson(`/api/studio/episodes/${encodeURIComponent(runId)}/gates/${encodeURIComponent(gateId)}/notify-telegram`, {
        method: "POST",
      });
      btn.textContent = res.sent ? "Đã gửi Telegram" : "Bot chưa bật";
      setTimeout(() => {
        btn.textContent = prev;
        btn.disabled = false;
      }, 2200);
    } catch (_err) {
      btn.textContent = "Lỗi gửi";
      setTimeout(() => {
        btn.textContent = prev;
        btn.disabled = false;
      }, 2200);
    }
  }

  async function loadAll(selectFirst = true) {
    const auth = await apiJson("/api/studio/auth/status");
    if (!auth.authenticated) {
      els.authModal.hidden = false;
      return;
    }
    els.authModal.hidden = true;

    const [ov, eps] = await Promise.all([
      apiJson("/api/studio/overview"),
      apiJson("/api/studio/episodes"),
    ]);
    state.overview = ov;
    state.episodes = eps.episodes || [];
    renderOverview();
    renderEpisodeList();

    const preferred = state.episodes.find((e) => e.run_id === "KR_EP0012_dl_midnight_summons");
    const targetRun = state.activeRunId && state.episodes.some((e) => e.run_id === state.activeRunId)
      ? state.activeRunId
      : (selectFirst ? ((preferred || state.episodes[0] || {}).run_id || null) : null);

    if (targetRun) {
      await loadEpisodeDetail(targetRun);
    }
    await refreshJobs();
  }

  // Event bindings
  els.btnToggleRail.addEventListener("click", () => {
    const open = els.rail.classList.toggle("is-open");
    els.btnToggleRail.setAttribute("aria-expanded", open ? "true" : "false");
  });

  els.btnRefresh.addEventListener("click", () => loadAll(false));
  els.btnOpenCreate.addEventListener("click", () => {
    switchTab("create");
    els.inputKeyword.focus();
  });

  els.tabBtns.forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  document.querySelectorAll(".filter-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll(".filter-chip").forEach((c) => c.classList.remove("is-active"));
      chip.classList.add("is-active");
      state.marketFilter = chip.dataset.market || "ALL";
      renderEpisodeList();
    });
  });

  els.epSearch.addEventListener("input", (e) => {
    state.searchText = e.target.value || "";
    renderEpisodeList();
  });

  els.sceneSearch.addEventListener("input", (e) => {
    state.sceneFilter = e.target.value || "";
    if (state.activeDetail) renderStoryboard(state.activeDetail.scenes || []);
  });

  els.btnShowImages.addEventListener("click", () => {
    state.showVideoAll = false;
    if (state.activeDetail) renderStoryboard(state.activeDetail.scenes || []);
  });

  els.btnShowVideos.addEventListener("click", () => {
    state.showVideoAll = true;
    if (state.activeDetail) renderStoryboard(state.activeDetail.scenes || []);
  });

  els.selectPreset.addEventListener("change", updatePresetBanner);

  els.voicePlayer.addEventListener("timeupdate", () => {
    const t = els.voicePlayer.currentTime || 0;
    const rows = Array.from(els.subkaraCueList.querySelectorAll(".cue-row"));
    let activeText = "";
    rows.forEach((row) => {
      const s = Number(row.dataset.start || 0);
      const e = Number(row.dataset.end || 0);
      const on = t >= s && t <= e;
      row.classList.toggle("is-playing", on);
      if (on) {
        activeText = row.lastElementChild ? row.lastElementChild.textContent : "";
      }
    });
    if (activeText) els.activeKaraokeBanner.textContent = activeText;
  });

  els.launchForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const keyword = (els.inputKeyword.value || "").trim();
    if (!keyword) return;
    els.btnLaunch.disabled = true;
    els.launchFeedback.textContent = "Đang khởi tạo pipeline...";
    try {
      const res = await apiJson("/api/studio/runs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          keyword,
          market: els.selectMarket.value,
          preset: els.selectPreset.value,
          burn_subtitles: els.chkBurnSub.checked,
          auto_mode: els.chkAutoMode.checked,
        }),
      });
      els.launchFeedback.textContent = `Đã khởi chạy ${res.run_id}`;
      await refreshJobs(res.job_id);
      await loadAll(false);
    } catch (err) {
      els.launchFeedback.textContent = `Lỗi khởi chạy: ${err.message}`;
    } finally {
      els.btnLaunch.disabled = false;
    }
  });

  els.btnStopJob.addEventListener("click", async () => {
    if (!state.activeJobId) return;
    try {
      await apiJson(`/api/studio/jobs/${encodeURIComponent(state.activeJobId)}/stop`, { method: "POST" });
      els.btnStopJob.disabled = true;
    } catch (err) {
      els.launchFeedback.textContent = `Không dừng được job: ${err.message}`;
    }
  });

  els.selectJob.addEventListener("change", (e) => attachJobStream(e.target.value));

  if (els.manualScanForm) {
    els.manualScanForm.addEventListener("submit", async (e) => {
      e.preventDefault();
      els.btnRunManualScan.disabled = true;
      els.scanFeedback.textContent = "Đang khởi chạy quét thủ công...";
      try {
        const res = await apiJson("/api/studio/scans", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            market: els.scanMarket.value || "VN",
            mode: els.scanMode.value || "discover",
            preset: els.selectPreset.value || "papercut_stopmotion",
            custom_term: (els.scanCustomTerm.value || "").trim() || null,
          }),
        });
        els.scanFeedback.textContent = `Đã kích hoạt ${res.run_id}`;
        await refreshJobs(res.job_id);
      } catch (err) {
        els.scanFeedback.textContent = `Lỗi quét: ${err.message}`;
      } finally {
        els.btnRunManualScan.disabled = false;
      }
    });
  }

  if (els.btnSendVnTgCard) {
    els.btnSendVnTgCard.addEventListener("click", async () => {
      els.btnSendVnTgCard.disabled = true;
      els.scanFeedback.textContent = "Đang gửi thẻ quét VN lên Telegram...";
      try {
        const res = await apiJson("/api/studio/scans/telegram-card", { method: "POST" });
        els.scanFeedback.textContent = res.sent
          ? `Đã gửi thẻ Telegram (msg_id=${res.telegram_message_id})`
          : "Bot Telegram chưa bật hoặc thiếu cấu hình token/chat_id.";
      } catch (err) {
        els.scanFeedback.textContent = `Lỗi gửi Telegram: ${err.message}`;
      } finally {
        els.btnSendVnTgCard.disabled = false;
      }
    });
  }

  els.btnCloseAuth.addEventListener("click", () => {
    els.authModal.hidden = true;
  });

  window.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !els.authModal.hidden) {
      els.authModal.hidden = true;
    }
  });

  els.authForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    els.authError.textContent = "";
    try {
      await apiJson("/api/studio/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: els.inputApiToken.value }),
      });
      els.inputApiToken.value = "";
      els.authModal.hidden = true;
      await loadAll(true);
    } catch (err) {
      els.authError.textContent = err.message === "Unauthorized" ? "Token không hợp lệ." : err.message;
    }
  });

  loadAll(true).catch((err) => {
    if (err.message !== "Unauthorized") {
      els.activeMeta.textContent = `Lỗi kết nối Studio API: ${err.message}`;
    }
  });
})();
