---
name: edu-video-pipeline
description: >-
  Token-efficient Co-Pilot Dual-Format 60 FPS Video Pipeline ($0 local GPU stack:
  Chatterbox American/British/custom voices + 5-archive public-domain photos + 60 FPS motion graphics + Documentary Studio UI).
  Adapts to each creator's unique niche and vision defined in CHANNEL_MEMORY.md.
  Activate whenever the user gives a topic or asks for an idea to create a video or dual-video pair.
---

# Customizable Dual-Format 60 FPS Documentary & Explainer Pipeline (`vox_archival` + Documentary Studio)

When the user sends a topic prompt (or asks for topic ideas matching their channel), read `CHANNEL_MEMORY.md` first (or help them initialize one from `CHANNEL_MEMORY.example.md` if missing), execute **Stages 1 & 2** autonomously using the locked `.venv`, and hand off **Stages 3–5** cleanly to the **Documentary Studio UI (`http://127.0.0.1:8765`)** so zero chat tokens are wasted polling local GPU renders.

## 1. Adapt to the Creator's Channel Identity (`CHANNEL_MEMORY.md`)
- Always follow the channel brand, niche, tone, framing rules (e.g., standalone vs. serialized, custom `series_tag` headers, target lengths), and past-episode ledger recorded in the creator's local `CHANNEL_MEMORY.md`.
- Keep `"series_tag"` customizable to fit the creator's brand and story flavor (or `""` if they prefer no top series label).

## 2. Live Co-Pilot Workflow (`studio/agent_bridge.py`)

1. **Auto-Launch Native Desktop App & Stream Granular Stage 1–2 Progress to the App's Top Progress Banner**:
   - Push live percentage milestones at **each sub-step** of script writing and photo verification so the creator sees a smooth live progress bar inside Documentary Studio the entire time:
   ```powershell
   # Milestone A (15%): Research & fact-checking started
   .\.venv\Scripts\python.exe -m studio.agent_bridge push --stage 1 --pct 15 --reset-cancel --step "Researching & fact-checking primary sources..." --next "Drafting 16:9 Full Video script"
   # Milestone B (40%): Writing 16:9 project.json
   .\.venv\Scripts\python.exe -m studio.agent_bridge push --stage 1 --pct 40 --slug <long_slug> --step "Writing 16:9 Full Video storyboard..." --next "Writing paired 9:16 Short"
   # Milestone C (65%): Writing 9:16 Short + starting 5-archive photo download
   .\.venv\Scripts\python.exe -m studio.agent_bridge push --stage 2 --pct 65 --slug <long_slug> --step "Fetching public-domain photographs across 5 archives..." --next "Visually inspecting photos & running QA verifier"
   # Milestone D (88%): Visual multimodal audit & script_verifier
   .\.venv\Scripts\python.exe -m studio.agent_bridge push --stage 2 --pct 88 --slug <long_slug> --step "Auditing archival photos & verifying script accuracy..." --next "Activating GO button"
   ```
2. **Write Linked Dual-Format Storyboards (`projects/<long_slug>/project.json` & `projects/<short_slug>/project.json`)**:
   - Link both specs via `"pair_id": "pair_<slug>"` and `"companion_slug"`.
   - **`16:9` Full Video (`1920x1080` @ `60 FPS`):** Unless customized by the creator, vary scene count organically between `28 and 38 beats` (~1,350–1,600 spoken words -> **`8.5 to 10.5 minutes`**, above YouTube's `8:00` Mid-Roll Ad cutoff), organized into clear narrative chapters.
   - **`9:16` Companion Short (`1080x1920` @ `60 FPS`):** Vary scene count organically between `7 and 11 beats` (~190–250 spoken words -> **`70 to 100 seconds`**), newly condensed punchy script sharing the verified `archival/` photo pool.
   - **Topic-Matched Visual Theme (`"visual_theme"`) — NEVER Reuse Generic Sci-Fi Visuals on Non-Space Stories:**
     Always set `"visual_theme"` in `project.json` to match the exact subject domain (and vary per-episode diagrams/labels so YouTube never sees repetitive templated visuals):
     - `"blueprint"` — Architecture, skyscrapers, bridges, civil & structural engineering (drafting cyanotype grid, structural wind/floorplan diagrams).
     - `"aerospace"` — Spaceflight, NASA, telescopes, rockets, satellites (**strictly** for space topics; varies palette per episode!).
     - `"maritime"` — Aviation, ships, oceans, weather, expeditions (nautical storm chart, coastal radar tracks).
     - `"financial"` — Computing, Wall Street, software bugs, economics (terminal charcoal-emerald ledger, system schematics).
     - `"industrial"` — Manufacturing, energy, mechanical systems, rail, infrastructure (gunmetal plate & hazard amber).
     - `"archival"` — Classic history, biographies, medicine, general science (warm museum walnut & parchment mattes).
   - **Multi-Geometry Charts, Gauges, Photos & Documents (Never Repeat One Box Template):**
     - Vary `"chart_style"` across `"vertical_columns"`, `"donut_versus"`, `"trend_line"`, and `"horizontal_bars"`.
     - Vary `"gauge_style"` across `"radial_dial"`, `"horizontal_meter"`, and `"vertical_scale"` with explicit topic-accurate `"safe_label"` and `"actual_label"`.
     - Vary `"photo_style"` across `"cinema_bleed"`, `"technical_frame"`, and `"museum_matte"`, and vary `"doc_style"` across `"dark_dossier"`, `"newspaper_clip"`, and `"archival_report"`.
     - Set `"diagram_mode"` on `map_route` beats to `"structural_wind"`, `"storm_track"`, `"system_flow"`, or `"orbital_arc"` (space only).
   - **Narrator Voice, Subtle Varied Music & Motion-Synced SFX:** Set `"voice_profile": "american"` or `"british"`, vary `"bgm_mood"` across `"investigative"`, `"aerospace"`, `"tension"`, and `"historical"`, and leverage `pipeline/audio/sfx_engine.py`'s automatic animation-synced sound choreography (`graph_rise`, `graph_drop`, `callout_pop`, `target_lock`, `paper_slide`, `marker`, `milestone_chime`, `telemetry`, `sub_pulse`, `typewriter`, `archive_stamp`, `shutter`).
   - **Fact Verification & Pre-Render Audit:** Cross-verify dates, measurements, quotes, and claims against primary sources/Wikipedia before saving `project.json`, and run `.\.venv\Scripts\python.exe -m pipeline.qa.script_verifier projects/<long_slug>` (and `<short_slug>`) to automatically diversify sub-layouts, attach direction-aware SFX, and enforce visual variety (`<= 3` identical consecutive scene types) and image integrity.
3. **Fetch & Visually Inspect 5-Archive Public-Domain Photos (`pipeline/assets/multi_source_fetcher.py`)**:
   - Run `.\.venv\Scripts\python.exe run_pipeline.py --project projects/<long_slug> --stage archival` (searches NASA, Wikimedia Commons, Openverse, US Library of Congress, and Met Museum CC0) and copy `archival/` into `projects/<short_slug>/archival/`.
   - Inspect downloaded images via `read_file` to verify crispness and relevance; replace any weak match before gating.
4. **Activate the Documentary Studio `[ GO / CANCEL ]` Gate & Stop Polling**:
   ```powershell
   .\.venv\Scripts\python.exe -m studio.agent_bridge gate --long-slug <long_slug> --short-slug <short_slug> --msg "Scripts & 5-Archive Photos verified! Click GO to render locally (0 tokens)."
   ```
   - Immediately end your turn and direct the user to click **`▶ Go`** inside the **Documentary Studio** desktop window.
