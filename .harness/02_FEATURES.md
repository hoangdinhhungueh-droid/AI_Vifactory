# 🧩 02_FEATURES.md - DANH MỤC TÍNH NĂNG PIPELINE (IN-PLACE LIVING STATE)

> **CẤM GHI NHẬT KÝ SONG SONG (ZERO APPEND-ONLY LOGS).**
> File này luôn phản ánh chính xác trạng thái sống hiện tại của các module đang chạy trong `orchestrator/run_pipeline.py`.

---

### [FT-301] Voice-First Papertrails LLM Semantic 3D Director
- **Trạng thái**: `ACTIVE`
- **File Code**: `app/services/papertrails_director.py`, `stages/s05_director_plan.py`, `config/prompts/papertrails_director.md`
- **Hàm/Service**: `direct_papertrails_timeline_with_llm`, `_run_papertrails_voice_first_director`
- **Input Contract**: `S09` audio + measured `faster-whisper`/`WordBoundary` word timestamps, `S02` Grounding claims, `S03` 5-Beat script
- **Output Contract**: `PapertrailsTimelineSpec` (`timeline.json`), `DIRECTION.md`, `director_plan.json`
- **Logic cốt lõi**:
  1. Đọc chuỗi từ vựng gắn timestamp thật từ S09 (`timing_source` tuyệt đối không giả lập ở chế độ `prod`).
  2. Gọi `ModelGateway.call_llm` với system spec tách rời tại `config/prompts/papertrails_director.md` (Rule 132/128).
  3. Cắt shot nhịp `2.0s–5.0s` trên đúng ranh giới chỉ mục từ (`word_start_idx..word_end_idx`), phủ 100% không hở khoảng thời gian.
  4. Chọn ngữ nghĩa trên toàn bộ **35 Paper Props** (`hanko-stamp`, `brass-caliper`, `forensic-loupe`, `courthouse`, `gavel`, `ledger`, `container`, `vault`, `scale`, `contract`, `megaphone`, `briefcase`, `shield` + 22 props gốc) và **5 Biomes** (`heartland`, `pinewood`, `desert`, `snow`, `blossom`), cấm lặp `prop` hoặc cặp `(biome, prop)` hoặc `camera` liền kề (kể cả khi chia shot dài).
  5. Chỉ sử dụng camera động học liên tục phi tuyến (`push`, `orbit`, `crane`, `low` với `easeInOutCubic`/`smooth` trong `motion.js`); làm sạch tiêu đề theo Rule 136 (zero `B1_L01` leak); bắt buộc gắn `note` cards từ số liệu S02 thật (`>= 25%` số shot, tối thiểu `20%` tại gate fail-closed) bằng ngôn ngữ bản địa (`KR`/`EN`/`JA`/`VN`); dùng bảng màu lưu trữ (`#7d342b` thay tím neon); đính kèm **Contact-Frame Timing Sheet (`±2f`)** + `foley_cues` và chạy cổng `audit_papertrails_timeline_antipatterns` fail-closed.

---

### [FT-302] Papertrails Stills Gate, Mắt Thần HG3 & Macro Option-C Parallel VPS Renderer (`--quality vox`)
- **Trạng thái**: `ACTIVE`
- **File Code**: `app/services/papertrails_vps_bridge.py`, `app/services/hg3_visual_audit.py`, `stages/s08_video_gen.py`, `vox/papertrails_engine/scripts/render.mjs`, `vox/papertrails_engine/scripts/render_parallel.mjs`, `vox/papertrails_engine/scripts/lib/renderer.mjs`, `vox/papertrails_engine/engine/src/core/config/render.js`, `vox/papertrails_engine/engine/src/video/motion.js`, `vox/papertrails_engine/engine/src/video/print_textures.js`, `vox/papertrails_engine/engine/src/video/forensic_desk.js`, `vox/papertrails_engine/engine/src/video/props.js`, `vox/papertrails_engine/engine/src/video/index.js`, `vox/papertrails_engine/engine/video.html`
- **Hàm/Service**: `render_papertrails_stills_on_vps`, `audit_hg3_stills`, `analyze_still_frame`, `render_papertrails_on_vps`, `_run_papertrails_3d_stage`, `createForensicDesk`, `createPrintedPaperMaterial`
- **Input Contract**: `timeline.json` (`1920x1080`, `stageMode: "forensic_desk"`) & `voice_narration.mp3` (EBU R128 normalized)
- **Output Contract**: `stills/*.png` + `stills/hg3_visual_audit.json` (Mắt Thần HG3 Gate) + `master_papertrails.mp4` (`1920x1080`, `vox`, `15->30fps CFR`, `jpeg` pipe, `2 workers`, H.264/AAC)
- **Logic cốt lõi**:
  1. Sân khấu **Vox 3D Forensic Paper Desk** (`forensic_desk.js`) sử dụng mặt bàn hồ sơ lưu trữ ấm sáng ban ngày (`#b89c74` / 5 `DESK_PALETTES`, `BEAT_STUDIO_MOOD` cân bằng không tối đen không cháy trắng), chồng hồ sơ giấy đa lớp, ghim đồng & sợi chỉ đỏ nối bằng chứng (`H4_TETHER`).
  2. `print_textures.js` tạo Dynamic Canvas2D Print Textures in tiêu đề cảnh, nguồn báo, ảnh minh họa cắt dán và con số kiểm chứng từ `timeline.json` trực tiếp lên mặt 3D kèm font CJK (`Noto Sans CJK KR`/`JP`).
  3. Camera 3D giữ **Side-Aware Card Framing** (dịch tâm chiếu sang phía đối diện khi có Note Card để không che prop), nâng góc `low`, `closeExposure: 0.94`, và nhịp động học `motion.js`.
  4. Chạy `--stills-only` kết xuất 12 ảnh PNG đại diện (`quality=vox`), sau đó **Mắt Thần HG3 (`audit_hg3_stills`)** tự động kiểm định fail-closed từng khung hình (chặn tối đen `crushed_black_pct <= 18%`, `mean_luma >= 78`, `top30_luma >= 45`; chặn cháy trắng `blown_white_pct <= 16%`, `mean_luma <= 208`; kiểm dải tương phản & chi tiết cạnh) và xuất `hg3_visual_audit.json` trước khi cho phép `render_parallel.mjs`.

---

### [FT-303] Voice-First Real ASR, Procedural Foley SFX Mixer & Lossless Master Assembly
- **Trạng thái**: `ACTIVE`
- **File Code**: `stages/s09_voice_tts.py`, `vox/ffmpeg_utils.py`, `stages/s10_render.py`
- **Hàm/Service**: `_synthesize_edge_tts_stream`, `_resolve_tts_voice`, `normalize_audio_ebur128`, `_measure_words_with_faster_whisper`, `_reconcile_script_casing_onto_whisper`, `build_procedural_foley_inputs_and_filter`, `mix_papertrails_foley_sfx`, `_validate_and_assemble_video`
- **Input Contract**: `S03` narration script, `timeline.json` (`foley_cues`) & `master_papertrails.mp4`
- **Output Contract**: `audio/voice_narration.mp3` + `word_timestamps.json` + `transcript_segments.json`, `10_render/final.mp4` + `chapters.txt`
- **Logic cốt lõi**:
  1. S09 chọn giọng theo đúng `market` (cấm preset EN ghi đè KR/JA/VN), bắt `WordBoundary` thật của Edge-TTS, chuẩn hóa EBU R128 hai bước (`-15.5 LUFS`, `TP <= -2.5 dBTP`), truyền `initial_prompt` vào `faster-whisper` (`small`, `int8`, FFmpeg 16kHz float32 PCM) và đối chiếu many-to-one theo trọng số ký tự với kịch bản S03 đã duyệt để giữ 100% chính tả tên riêng mà không lệch thời gian thực.
  2. S10 giữ nguyên video stream `-c:v copy` từ `master_papertrails.mp4`, tổng hợp Procedural FFmpeg Foley SFX biến thiên theo `seed` đặt đúng `adelay` millisecond theo `foley_cues`, chạy hai bước `loudnorm` (`-15.5 LUFS, -2.5 dBTP`), và đồng bộ `remotion_props.json` & `chapters.txt`.

---

### [FT-205] Ground-Truth Timeline & Forensic QC Gate
- **Trạng thái**: `ACTIVE`
- **File Code**: `stages/s11_qc.py`, `vox/qa/gates.py`
- **Hàm/Service**: `run`, `verify_final_video_gates`
- **Input Contract**: `10_render/final.mp4`, `director_plan.json`, `remotion_props.json`
- **Output Contract**: `s11_qc/artifact.json` (`qc_verdict: "PASS"`)
- **Logic cốt lõi**: Kiểm toán stream H.264/AAC, 0 khung hình đen, không đứng hình > 1.2s (`Rule 140`), âm lượng EBU R128 `[-17.0, -15.0] LUFS` & `<= -2.0 dBTP`, và đối khớp thời lượng giọng đọc.

---

### [FT-401] 2.5D Multi-Subject Story Papercut Stop-Motion Director (`papercut_stopmotion` Track V3.1)
- **Trạng thái**: `ACTIVE`
- **File Code**: `app/services/papercut_director.py`, `stages/s05_director_plan.py`, `config/prompts/papercut_stopmotion_image.md`, `config/prompts/papercut_stopmotion_video.md`, `config/presets/papercut_stopmotion.yaml`
- **Hàm/Service**: `segment_transcript_into_beats`, `direct_papercut_stopmotion_plan`, `audit_papercut_plan`, `write_papercut_outputs`, `_run_papercut_stopmotion_director`
- **Input Contract**: `S09` audio + real `faster-whisper`/`WordBoundary` timestamps (`--max-duration` optional pilot cap), `S02` grounding claims, `S03` script (`market` bất kỳ: `EN`, `KR`, `VN`, `JP`...)
- **Output Contract**: `papercut_plan.json` (`engine_version: "3.1"`, `generation_source`, `chapter_title` bản địa), `flow_video_manifest.json`, `bulk_image_prompts.txt`, `director_plan.json`, `s05_director_plan/artifact.json`
- **Logic cốt lõi**: Phân đoạn nhịp nhanh thuận chiều (`2.4s–3.85s`); chia lô `chunk_size=3` kèm **Missing-Beat Recovery Retry** giúp loại bỏ rơi fallback; prompt & fallback **trung tính phi thiên kiến chủ đề** (dùng được cho Công nghệ, Kinh tế, Y tế, Địa chính trị, Lịch sử); bắt buộc `chapter_title` theo đúng ngôn ngữ EP (không cắt cụt giữa từ), hỗ trợ trích xuất số liệu đa thị trường và giữ 4 tầng chiều sâu Z-depth với 2–3 chủ thể & 3–5 đạo cụ tương tác.

---

### [FT-402] Google Flow Multi-Account Nano Banana 2 16:9 Image Dispatcher & Mắt Thần HG3
- **Trạng thái**: `ACTIVE`
- **File Code**: `scripts/flow_image_dispatcher.py`, `stages/s07_image_gen.py`, `app/services/hg3_visual_audit.py`
- **Hàm/Service**: `run_dispatcher`, `_dispatch_scene`, `run`
- **Input Contract**: `papercut_plan.json` / `bulk_image_prompts.txt`
- **Output Contract**: `composite_seeds/composite_<scene_id>.png` (`1920x1080` 16:9) + `hg3_visual_audit.json` + `s07_image_gen/artifact.json`
- **Logic cốt lõi**: Luân phiên 5 profile Chrome thật đã xác thực (`acc_04`, `acc_02`, `acc_07`, `acc_03`, `acc_01`), ép chế độ `Image / Nano Banana 2 / 16:9 / x1`, tải ảnh độ phân giải cao, dừng fail-closed nếu gặp CAPTCHA/hết quota, kiểm định pixel Mắt Thần HG3.

---

### [FT-403] Google Flow I2V 5-Account Video Dispatcher (`papercut_flow_i2v`)
- **Trạng thái**: `ACTIVE`
- **File Code**: `scripts/flow_video_dispatcher.py`, `stages/s08_video_gen.py`
- **Hàm/Service**: `_run_papercut_flow_video_stage`, `validate_video_motion_temporal_delta`
- **Input Contract**: `papercut_plan.json`, `flow_video_manifest.json`, `composite_seeds/composite_<scene_id>.png`
- **Output Contract**: `video_clips/clip_<scene_id>.mp4` (`> 200KB`, verified motion delta) + `s08_video_gen/artifact.json`
- **Logic cốt lõi**: Điều phối I2V khóa camera qua Google Flow (`--model omni`) sử dụng prompt động học xếp giấy từ `papercut_stopmotion_video.md`, kiểm tra delta chuyển động thời gian thực fail-closed.

---

### [FT-404] Snappy 8fps Forward-Only Stop-Motion + Watermark-Safe Overscan + Adaptive Luma Guard Assembler
- **Trạng thái**: `ACTIVE`
- **File Code**: `app/services/papercut_assembler.py`, `stages/s10_render.py`, `stages/s11_qc.py`
- **Hàm/Service**: `assemble_papercut_stopmotion_video`, `_estimate_clip_luma`, `_trim_chapter_title`, `_render_stat_stamp_png`, `_render_torn_wipe_strip_png`, `_synthesize_doc_pulse_bed_wav`, `_build_ground_truth_chapters`, `_encode_normalized_aac`
- **Input Contract**: `clip_*.mp4`, `papercut_plan.json` (`engine_version: "3.1"`), `voice_narration.mp3` (`burn_subtitles: false`, `enable_stat_stamps: false` mặc định)
- **Output Contract**: `10_render/final.mp4` (`1920x1080`, `30fps` CFR mang nhịp `8fps` giật stop-motion, `-16.0 LUFS`, `<= -2.0 dBTP`), `10_render/chapters.txt` (bản địa hóa, nguyên từ)
- **Logic cốt lõi**: Dùng `_detect_corner_watermark_delogo` (matched-filter nhận diện 4-point Flow/AI star) kết hợp biên an toàn `0.97` và `ffmpeg delogo` triệt tiêu watermark góc dưới-phải mà không cắt xén bố cục; **Adaptive Luma Exposure Guard** (`mean_luma < 76.0`) tự nâng sáng (`gamma=1.18`, `brightness<=0.065`) cho các cảnh tối; lượng tử hóa `8fps`, stepped depth reframe (`step_zoom_in/out`, `step_drift_right/left`), chuyển cảnh xé giấy `whip`/`flash`/`blink`, 3 nhịp Foley + EBU R128.

---

## Legacy Quarantined Engines (`FT-201` / `FT-203` / `FT-204` / `FT-206` / `FT-207`)
- **Trạng thái**: `QUARANTINED_LEGACY`
- **Ghi chú**: Đã bị bỏ qua hoàn toàn trong luồng `prod` (`PAPERTRAILS_VOICE_FIRST_STAGES`). Các hàm helper cũ trong `stages/s05_director_plan.py` và `stages/s10_render.py` chỉ giữ lại cho bộ kiểm thử `e2e_min` / tương thích ngược unit test cho tới khi dọn bỏ hoàn toàn.

---

### [FT-501] On-Demand Manual-Only `VN` Market Preview & Agent Review Bundle
- **Trạng thái**: `ACTIVE` (`MANUAL_ONLY`, `PREVIEW_ONLY_NO_AUTO_UPLOAD`)
- **File Code**: `app/services/market_scheduler.py`, `app/services/daily_market_lock.py`, `app/services/trend_engine_b1.py`, `app/services/trend_free_signals.py`, `app/services/competitor_recon_b15.py`, `app/services/grounding_layer_b15.py`, `app/services/hhtech_reasoner.py`, `app/services/story_engine_b2.py`, `app/services/story_gate.py`, `app/services/text_metrics.py`, `app/services/prompt_forge.py`, `app/services/jurisdiction_router.py`, `app/services/editorial_briefing_generator.py`, `app/services/unified_vox_director.py`, `app/services/vox_automated_director.py`, `app/services/seo_package_forge.py`, `stages/s05_director_plan.py`, `stages/s09_voice_tts.py`, `app/services/youtube_upload.py`, `app/services/youtube_upload_market_ext.py`, `app/services/telegram_buttons.py`, `app/services/telegram_actions.py`, `app/services/telegram_poller.py`, `app/routes/studio.py`, `app/web/studio/index.html`, `app/web/studio/studio.js`
- **Hàm/Service**: `send_vn_scan_card`, `_spawn_manual_vn_scan`, `studio_trigger_manual_scan`, `studio_list_review_episodes`, `studio_episode_review_bundle`
- **Logic cốt lõi**: Kích hoạt đầy đủ tiếng Việt (`vi`/`VN`) trên toàn pipeline để đánh giá & tinh chỉnh 3 thị trường chính (`EN`, `KR`, `JP`). Không chạy cron tự động, chặn tự upload YouTube, tách biệt khỏi `cross_channel_promoter.py`, có thẻ Telegram tương tác (`/scan_vn`), nút quét trên Web Studio, và Review Bundle JSON cho Agent kiểm định.
