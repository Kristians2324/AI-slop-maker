# Documentary Studio — Local 60 FPS Dual-Format Video Pipeline (`$0` Open Stack)

An open, customizable human-in-the-loop video production toolkit and native Windows desktop studio (`pywebview` + `aiohttp` + `FFmpeg NVENC`) for turning any creative concept, research topic, or story into **60 FPS motion-graphics & archival videos** (`16:9` Widescreen + `9:16` Vertical Shorts)—powered 100% locally on your GPU with zero paid API requirements.

Take it in **any creative direction you want**: history, science, biographies, architecture, computing, finance, space, nature, deep-dive explainers, or your own custom visual format.

---

## Key Capabilities

- **Bring Your Own Creative Vision (`CHANNEL_MEMORY.example.md` → `CHANNEL_MEMORY.md`):** Define your own channel brand, niche, pacing, series tags, narrator voice (`american`, `british`, or your own custom reference `.wav` in `assets/voices/`), and ambient score moods (`investigative`, `aerospace`, `tension`, `historical`).
- **Dual-Format `60 FPS` Motion-Graphics Renderer (`pipeline/rendering/vox_archival_renderer.py`):**
  - Supports both **`16:9` Widescreen (`1920×1080` @ `60 FPS`)** and **`9:16` Vertical (`1080×1920` @ `60 FPS`)**.
  - 6 mix-and-match animated scene layouts: `archival_photo` (with animated callout rings & pan/zoom), `document_highlight` (primary-source highlighter wipes), `data_chart` (animated comparison bars), `map_route` (trajectory/route telemetry), `altitude_gauge` (threshold/risk meters), and `timeline_scroll` (chronological milestones).
- **5-Archive Public-Domain & Creative Commons Image Engine (`pipeline/assets/multi_source_fetcher.py`):** Searches NASA, Wikimedia Commons, Openverse (Smithsonian/Wellcome/Flickr CC), the US Library of Congress, and the Metropolitan Museum of Art Open Access (CC0), plus supports 1-click custom local image uploads inside the app.
- **Local GPU Voiceover, Word-Level Captions & `-14 LUFS` Mastering:**
  - Local Chatterbox TTS (with CUDA `BF16` Tensor-Core + `SDPA` Flash-Attention acceleration and per-scene WAV caching) + Kokoro-82M ONNX & Edge-TTS fallbacks.
  - Local Faster-Whisper word-timestamp alignment, burned-in captions, optional multi-language `.srt` subtitle tracks, and `-14 LUFS` broadcast loudness normalization.
- **Zero Background Footprint Native Desktop App (`studio_app.py` / `Launch_Studio.bat`):**
  - Clean Preview, Script Editor, Image Swapper, live progress banner with ETA, 1-click Copy Title / Description / Tags, System Health Doctor, and `<0.3s` process-tree cancel. Uses `0%` CPU and `0 MB` VRAM when idle or closed.

---

## Architecture & Folder Structure

```text
├── Launch_Studio.bat                 # 1-Click Native Windows Desktop App Launcher
├── Connect_YouTube_Once.bat          # Optional 1-Click Local YouTube OAuth2 Setup
├── studio_app.py                     # Native Desktop Window Entrypoint (Edge WebView2)
├── run_pipeline.py                   # Headless CLI Orchestrator
├── requirements.lock.txt             # Pinned Python Dependencies (`.venv`)
├── CHANNEL_MEMORY.example.md         # Starter Template — Copy to `CHANNEL_MEMORY.md` for Your Channel
├── GEMINI.md                         # AI Co-Pilot & Supply-Chain Security Rules
│
├── studio/                           # Documentary Studio Backend & Dark-Mode UI
│   ├── server.py                     # aiohttp REST API, 5-Archive Search & System Doctor
│   ├── supervisor.py                 # Background-Priority Process Supervisor & Live Progress
│   ├── worker.py                     # Subprocess GPU Worker (Single & Dual-Pair Builds)
│   ├── agent_bridge.py               # Live Telemetry Bridge for AI Co-Pilot Workflows
│   └── static/                       # Frontend (`index.html`, `styles.css`, `app.js`)
│
├── pipeline/                         # Modular Video Production Engine
│   ├── config.py                     # Paths, Subtitle Languages & FFmpeg Discovery
│   ├── scripting/script_generator.py # Storyboard Schemas, Wikipedia Research & Auto-Chapters
│   ├── assets/multi_source_fetcher.py# 5-Archive Public-Domain & CC Image Search
│   ├── audio/                        # `tts_engine.py`, `sfx_engine.py`, `caption_engine.py`
│   ├── rendering/                    # `vox_archival_renderer.py` (60 FPS), `video_assembler.py`
│   ├── qa/                           # `script_verifier.py`, `qa_inspector.py`, `system_doctor.py`
│   └── distribution/                 # `youtube_uploader.py` (Optional Private Draft Uploader)
│
├── assets/
│   ├── voices/                       # Synthetic American & British Reference Voice Seeds (`.wav`)
│   └── sfx_library/                  # Synthesized Documentary Foley Cues (`.wav`)
└── projects/                         # Your Local Episode Workspaces (git-ignored)
```

---

## Getting Started

1. **Define Your Creative Direction:** Copy `CHANNEL_MEMORY.example.md` to `CHANNEL_MEMORY.md` and jot down your channel concept, niche, and style (or ask your AI coding assistant to set it up with you).
2. **Verify Your Environment:** Run `.\.venv\Scripts\python.exe -m pipeline.qa.system_doctor` (or open **Documentary Studio → Settings → Verify System**) to test CUDA, `h264_nvenc`, FFmpeg, and voice models.
3. **Create & Render:** Double-click `Launch_Studio.bat` (or ask your AI co-pilot to draft a new topic storyboard into `projects/`), review or customize the script and images in the UI, and click **`▶ Go`** to render locally at 60 FPS.
