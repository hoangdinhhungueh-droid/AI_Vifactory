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
    presetsMap: {},
  };

  const els = {
    rail: document.getElementById("left-rail"),
    btnToggleRail: document.getElementById("btn-toggle-rail"),
    btnRefresh: document.getElementById("btn-refresh-all"),
    btnOpenCreate: document.getElementById("btn-open-create"),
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
    tabScenesCount: document.getElementById("tab-scenes-count"),
    tabCuesCount: document.getElementById("tab-cues-count"),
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
    linkMasterSheet: document.getElementById("link-master-sheet"),
    linkDownloadMp4: document.getElementById("link-download-mp4"),
    finalVideoPlayer: document.getElementById("final-video-player"),
    finalVideoEmpty: document.getElementById("final-video-empty"),
    qcMetricsGrid: document.getElementById("qc-metrics-grid"),
    chaptersList: document.getElementById("chapters-list"),
    authModal: document.getElementById("auth-modal"),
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
        makeEl("span", `badge ${ep.has_final_mp4 ? "badge-ok" : "badge-neutral"}`, ep.has_final_mp4 ? "MP4" : `${ep.done_stages}/${ep.total_stages}`)
      );
      const title = makeEl("div", "ep-card-title", ep.title || ep.run_id);
      const meta = makeEl("div", "ep-card-meta");
      meta.append(
        makeEl("span", "", `${ep.market} · ${ep.scene_count || 0} cảnh`),
        makeEl("span", "", fmtDuration(ep.duration_sec))
      );
      btn.append(top, title, meta);
      btn.addEventListener("click", () => loadEpisodeDetail(ep.run_id));
      els.episodeList.appendChild(btn);
    });
  }

  function renderEpisodeDetail(detail) {
    const sum = detail.summary || {};
    const qc = detail.qc || {};
    const ren = detail.render || {};
    const sub = detail.subtitles || {};
    const scenes = detail.scenes || [];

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

    // Stage stepper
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
        makeEl("span", "stage-node-state", st.latency_sec ? `${st.status} · ${st.latency_sec}s` : st.status)
      );
      if (st.error) box.title = st.error;
      els.stageStepper.appendChild(box);
    });

    // Human Gates
    clearEl(els.humanGatesBar);
    (detail.human_gates || []).forEach((g) => {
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
        approveBtn.addEventListener("click", () => decideGate(sum.run_id, g.gate_id, "approve", true));
        chip.appendChild(approveBtn);
      }
      els.humanGatesBar.appendChild(chip);
    });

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
        makeEl("span", "badge badge-neutral", `${(b.lines || []).length} câu`)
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
        makeEl("span", "mono-tag", `${sc.scene_id} · ${fmtTimecode(sc.start)} → ${fmtTimecode(sc.end)} (${Number(sc.duration_sec || 0).toFixed(1)}s)`),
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
        makeEl("span", "cue-time", `${fmtTimecode(cue.start)}–${fmtTimecode(cue.end)}`),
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
      cell.append(makeEl("span", "stat-label", label), makeEl("strong", "", val));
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
      btn.append(makeEl("span", "mono-tag", ch.timecode), makeEl("span", "", ch.title));
      btn.addEventListener("click", () => {
        if (!els.finalVideoPlayer.hidden) {
          els.finalVideoPlayer.currentTime = Number(ch.start_sec) || 0;
          els.finalVideoPlayer.play().catch(() => {});
        }
      });
      els.chaptersList.appendChild(btn);
    });
  }

  async function loadEpisodeDetail(runId) {
    state.activeRunId = runId;
    renderEpisodeList();
    try {
      const detail = await apiJson(`/api/studio/episodes/${encodeURIComponent(runId)}`);
      state.activeDetail = detail;
      renderEpisodeDetail(detail);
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
        // Ignore non-JSON keepalive lines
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

    const targetRun = state.activeRunId && state.episodes.some((e) => e.run_id === state.activeRunId)
      ? state.activeRunId
      : (selectFirst && state.episodes.length ? state.episodes[0].run_id : null);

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
