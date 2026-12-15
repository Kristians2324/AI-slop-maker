# Educational AI Video Studio — Workspace Rules

## Co-Pilot Studio & Customizable Dual-Video Pipeline
- **Creator-Driven Channel Memory (`CHANNEL_MEMORY.md`):**
  - At the start of every new conversation, ALWAYS check for and read `CHANNEL_MEMORY.md` first so you honor the creator's chosen channel identity, niche, storytelling rules, voice/music preferences, and past video ledger (never repeat an already-covered topic).
  - If `CHANNEL_MEMORY.md` does not exist yet (fresh clone), copy `CHANNEL_MEMORY.example.md` to `CHANNEL_MEMORY.md` and ask the creator what channel concept, niche, tone, and visual framing they want to build—never force a predetermined theme.
  - Update `CHANNEL_MEMORY.md` whenever a new video (or dual-video pair) is created.
- Whenever the user gives a topic prompt (or asks for a topic idea) to make a video, activate the `edu-video-pipeline` skill (`.agents/skills/edu-video-pipeline/SKILL.md`).
- **Linked Dual-Video Pair Support (`"pair_id"` + `"companion_slug"`):**
  Unless the creator specifies a different format or duration in `CHANNEL_MEMORY.md` or their prompt, produce a linked Dual-Video Pair per topic:
  1. **Full Widescreen Video (`16:9`, `1920x1080` @ `60 FPS`, `8.5–10.5 minutes` / `28–38 beats`)** — Mid-roll ad eligible (`>= 8:00`), multi-chapter deep dive.
  2. **Companion Vertical Short (`9:16`, `1080x1920` @ `60 FPS`, `60–100 seconds` / `7–11 beats`)** — High-discovery hook & condensed summary designed to funnel viewers to the `16:9` video.
- **Token-Efficient Co-Pilot Handoff (`studio/agent_bridge.py`):**
  - Push live progress milestones to Documentary Studio (`http://127.0.0.1:8765`), write the `project.json` spec(s), fetch & visually verify photos from the 5 public-domain/CC archives (`pipeline/assets/multi_source_fetcher.py`), and trigger the **`WAITING_APPROVAL` Gate** (`python -m studio.agent_bridge gate ...`) so the creator can inspect/edit scripts and photos and click **`▶ Go`** locally without burning chat tokens on GPU rendering loops.
- Default YouTube API upload visibility (when used) is `private` so creators can inspect videos in YouTube Studio before publishing.
- **No Unsolicited Cartoon Mascots:** Follow the archival/motion-graphics documentary aesthetic defined by the creator rather than inserting recurring cartoon mascots unless a creator explicitly designs their own project around one.

## Supply-Chain & Anti-Slopsquatting Security Policy (MANDATORY)
- **Never guess or install unverified packages:** Never run `pip install`, `npm install`, `winget install`, `uvx`, or download remote scripts/binaries without first verifying the canonical package ID, official publisher/repository URL, and release history to prevent slopsquatting and typosquatting.
- **Ask before installing new dependencies:** Reuse the existing locked environment (`requirements.lock.txt` in `.venv`). If any new third-party package, CLI binary, or model download is ever needed, present the exact package name, publisher, and official repository URL to the user and get explicit approval before installing.
- **Verify hashes on external weights:** Pin and verify SHA-256 checksums for downloaded model binaries.
