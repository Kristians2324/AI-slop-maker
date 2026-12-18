let currentSlug = "";
let currentProject = null;
let pairLongSlug = "";
let pairShortSlug = "";
let editMode = false;
let isBuildingNow = false;
let lastJobState = "";
let lastRenderedCount = -1;
let lastFailedAction = null;
let activeArchivePhotoKey = "";
let archiveHitsCache = [];
let activeGraphBeatId = null;

async function api(path, opts = {}) {
  const headers = opts.body instanceof FormData ? {} : { "Content-Type": "application/json" };
  const res = await fetch(path, { headers, ...opts });
  return res.json();
}

function esc(s) {
  return String(s || "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}
function escJs(s) {
  return String(s || "").replace(/\\/g, "\\\\").replace(/'/g, "\\'");
}

/* Simplify technical step messages into clean, official plain English (keeping [1/2] Full vs [2/2] Short clear!) */
function friendlyStepText(raw, stageNum) {
  const txt = String(raw || "");
  const pairPrefix = txt.includes("1/2")
    ? "Full Video (1/2): "
    : txt.includes("2/2")
      ? "Short (2/2): "
      : "";
  const mVoice = txt.match(/Synthesizing voiceover .*?Scene (\d+) of (\d+)/i);
  if (mVoice) {
    return `${pairPrefix}Creating voiceover (scene ${mVoice[1]} of ${mVoice[2]})...`;
  }
  const mBeat = txt.match(/Beat (\d+) of (\d+)/i);
  if (mBeat) {
    return `${pairPrefix}Animating 60 FPS scene ${mBeat[1]} of ${mBeat[2]}...`;
  }
  const mEnc = txt.match(/Encoding final 60 FPS MP4 \(\d+%\)/i);
  if (mEnc) {
    return `${pairPrefix}${mEnc[0]}...`;
  }
  if (/Mixing voiceover|generating thumbnail/i.test(txt)) {
    return `${pairPrefix}${txt.replace(/^\[[12]\/2[^\]]*\]\s*/, "")}`;
  }
  if (stageNum === 1 || stageNum === 2) {
    return txt || (stageNum === 1 ? "Writing documentary script..." : "Gathering archival images...");
  }
  if (stageNum === 3) {
    return `${pairPrefix}Creating voiceover and subtitles...`;
  }
  if (stageNum === 4) {
    return `${pairPrefix}Animating scenes...`;
  }
  if (stageNum === 5) {
    if (txt.toLowerCase().includes("youtube") || txt.toLowerCase().includes("uploading")) return txt;
    return `${pairPrefix}Finishing final video...`;
  }
  return txt || "Working...";
}

function formatElapsed(sec) {
  const s = Math.max(0, Math.round(Number(sec || 0)));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  const r = s % 60;
  return `${m}m ${String(r).padStart(2, "0")}s`;
}

function estimateEta(pct, elapsedSec) {
  const p = Number(pct || 0);
  const el = Number(elapsedSec || 0);
  if (p < 14 || p >= 99 || el < 8) return "";
  const estTotal = el / (p / 100);
  const rem = Math.max(2, Math.round(estTotal - el));
  return ` • ~${formatElapsed(rem)} remaining`;
}

function setViewTab(tab) {
  document.getElementById("viewTabOverview").className = "seg-item" + (tab === "overview" ? " active" : "");
  document.getElementById("viewTabScript").className = "seg-item" + (tab === "script" ? " active" : "");
  document.getElementById("viewTabGraphs").className = "seg-item" + (tab === "graphs" ? " active" : "");
  document.getElementById("viewTabLogs").className = "seg-item" + (tab === "logs" ? " active" : "");
  document.getElementById("viewTabCopilot").className = "seg-item" + (tab === "copilot" ? " active" : "");

  document.getElementById("paneOverview").style.display = tab === "overview" ? "block" : "none";
  document.getElementById("paneScript").style.display = tab === "script" ? "block" : "none";
  document.getElementById("paneGraphs").style.display = tab === "graphs" ? "block" : "none";
  document.getElementById("paneLogs").style.display = tab === "logs" ? "block" : "none";
  document.getElementById("paneCopilot").style.display = tab === "copilot" ? "block" : "none";
  if (tab === "copilot") loadCopilotHistory();
}

function appendCopilotMessage(role, content, applied) {
  const box = document.getElementById("copilotMessages");
  const empty = box.querySelector(".copilot-empty");
  if (empty) empty.remove();
  const msg = document.createElement("div");
  msg.className = `copilot-message ${role}`;
  const label = role === "user" ? "You" : "AI Copilot";
  let html = `<div class="copilot-message-label">${label}</div><div class="copilot-message-body">${esc(content).replace(/\n/g, "<br>")}</div>`;
  if (applied && applied.length) {
    html += `<div class="copilot-applied">${applied.map((x) => `✓ ${esc(x)}`).join("<br>")}</div>`;
  }
  msg.innerHTML = html;
  box.appendChild(msg);
  box.scrollTop = box.scrollHeight;
}

async function loadCopilotHistory() {
  if (!currentSlug) return;
  try {
    const data = await api(`/api/projects/${encodeURIComponent(currentSlug)}/copilot/history`);
    const box = document.getElementById("copilotMessages");
    box.innerHTML = "";
    const messages = data.messages || [];
    if (!messages.length) {
      box.innerHTML = `<div class="copilot-empty"><div class="copilot-empty-mark">AI</div><strong>Shape this video in conversation</strong><span>Try “make scene 4 more tense,” “change the chart to horizontal bars,” or “move scene 3 before scene 2.”</span></div>`;
      return;
    }
    messages.forEach((m) => appendCopilotMessage(m.role, m.content, m.applied));
  } catch (e) {
    // Leave the chat usable even if history cannot be read.
  }
}

function copilotComposerKeydown(event) {
  if (event.key === "Enter" && !event.shiftKey) {
    event.preventDefault();
    sendCopilotMessage();
  }
}

function sendCopilotPrompt(text, rebuildAfterApply = false) {
  document.getElementById("copilotInput").value = text;
  sendCopilotMessage(rebuildAfterApply);
}

async function sendCopilotMessage(rebuildAfterApply = false) {
  if (!currentSlug) return;
  const input = document.getElementById("copilotInput");
  const message = input.value.trim();
  if (!message) return;
  const sceneTarget = document.getElementById("copilotSceneTarget");
  const targetScene = sceneTarget ? sceneTarget.value : "";
  const send = document.getElementById("copilotSend");
  send.disabled = true;
  input.disabled = true;
  document.getElementById("copilotStatus").textContent = "Thinking...";
  appendCopilotMessage("user", message);
  input.value = "";
  try {
    const data = await api(`/api/projects/${encodeURIComponent(currentSlug)}/copilot/chat`, {
      method: "POST",
      body: JSON.stringify({ message, target_scene: targetScene === "" ? null : Number(targetScene) }),
    });
    if (data.error) throw new Error(data.error);
    appendCopilotMessage("assistant", data.reply, data.applied);
    document.getElementById("copilotStatus").textContent = data.applied && data.applied.length ? `${data.applied.length} edit(s) applied` : "Ready";
    if (data.project) {
      currentProject = data.project;
      renderWorkspace(data.project);
      setViewTab("copilot");
    }
    if (rebuildAfterApply && data.applied && data.applied.length) {
      document.getElementById("copilotStatus").textContent = "Edits applied — rebuilding video...";
      // Normal rebuild uses per-project/per-beat checkpoints, so unchanged audio and scenes stay cached.
      await startBuild(false);
    }
  } catch (e) {
    appendCopilotMessage("assistant", `Could not complete the request: ${e.message || e}`);
    document.getElementById("copilotStatus").textContent = "Needs attention";
  } finally {
    send.disabled = false;
    input.disabled = false;
  }
}

/* Sidebar Episodes List */
async function loadProjectsList(selectFirst = false) {
  const data = await api("/api/projects");
  const raw = data.projects || [];
  const seenPairs = new Set();
  const episodes = [];

  raw.forEach((p) => {
    if (p.pair_id) {
      if (seenPairs.has(p.pair_id)) return;
      const primary = raw.find((x) => x.pair_id === p.pair_id && x.aspect === "16:9") || p;
      seenPairs.add(p.pair_id);
      episodes.push(primary);
    } else {
      episodes.push(p);
    }
  });

  const list = document.getElementById("projList");
  list.innerHTML = "";
  const emptyView = document.getElementById("emptyProjectsView");
  if (episodes.length === 0) {
    document.getElementById("projectView").style.display = "none";
    if (emptyView) emptyView.style.display = "block";
    return;
  }
  if (emptyView) emptyView.style.display = "none";

  episodes.forEach((p, idx) => {
    const isSelected =
      p.slug === currentSlug || (currentProject && currentProject.companion_slug === p.slug);
    const div = document.createElement("div");
    div.className = "ep-item" + (isSelected ? " active" : "");
    div.innerHTML = `
      <div class="ep-item-title">${esc(p.title)}</div>
      <div class="ep-item-sub">
        <span class="status-dot ${p.has_video ? "ready" : ""}"></span>
        <span>${p.has_video ? "Ready to watch" : "Ready to create"}</span>
      </div>`;
    div.onclick = () => selectProject(p.slug);
    list.appendChild(div);
    if (selectFirst && idx === 0 && !currentSlug) {
      selectProject(p.slug);
    }
  });
}

async function selectProject(slug) {
  currentSlug = slug;
  editMode = false;
  const p = await api(`/api/projects/${encodeURIComponent(slug)}`);
  if (p.error) return;
  currentProject = p;
  lastRenderedCount = p.rendered_beats_count;
  renderWorkspace(p);
  loadProjectsList(false);
}

function updateHeroStageState() {
  if (!currentProject) return;
  const readyBox = document.getElementById("stateReadyBox");
  const buildBox = document.getElementById("stateBuildingBox");
  const doneBox = document.getElementById("stateFinishedBox");
  const earlyWrap = document.getElementById("earlyVoiceWrap");
  const earlyAudio = document.getElementById("earlyVoicePlayer");

  // Show early voiceover player whenever voiceover exists and final video isn't completed yet
  if (currentProject.voiceover_url && !currentProject.final_video_url) {
    earlyWrap.style.display = "block";
    if (earlyAudio.getAttribute("data-src") !== currentProject.voiceover_url) {
      earlyAudio.src = currentProject.voiceover_url;
      earlyAudio.setAttribute("data-src", currentProject.voiceover_url);
    }
  } else {
    earlyWrap.style.display = "none";
  }

  if (isBuildingNow) {
    readyBox.style.display = "none";
    doneBox.style.display = "none";
    buildBox.style.display = "block";
  } else if (currentProject.final_video_url) {
    readyBox.style.display = "none";
    buildBox.style.display = "none";
    doneBox.style.display = "grid";
  } else {
    buildBox.style.display = "none";
    doneBox.style.display = "none";
    readyBox.style.display = "block";

    const hasVoice = Boolean(currentProject.voiceover_url);
    const doneScenes = currentProject.rendered_beats_count || 0;
    const totScenes = currentProject.beats_count || 0;

    if (hasVoice || doneScenes > 0) {
      document.getElementById("readyHeadingTxt").textContent = "Saved progress ready to resume";
      document.getElementById("readyDescTxt").textContent =
        `Saved on disk: ${hasVoice ? "Voiceover & subtitles ✓" : "Voiceover pending"} • ${doneScenes} of ${totScenes} scenes animated. Click Continue to finish from where it left off.`;
      document.getElementById("btnGoLabel").innerHTML = "▶ &nbsp;Continue";
    } else {
      document.getElementById("readyHeadingTxt").textContent = "Ready to create";
      document.getElementById("readyDescTxt").textContent = currentProject.companion_slug
        ? "Your script and archival images are prepared. Click Go to automatically build both your Full Video and Short."
        : "Your script and archival images are prepared. Click Go to automatically build your video.";
      document.getElementById("btnGoLabel").innerHTML = "▶ &nbsp;Go";
    }
  }
}

function renderWorkspace(p) {
  const emptyView = document.getElementById("emptyProjectsView");
  if (emptyView) emptyView.style.display = "none";
  document.documentElement.dataset.videoEra = p.era_style || "contemporary";
  document.getElementById("projectView").style.display = "block";
  document.getElementById("projHeaderTitle").textContent = p.title.replace(" #Shorts", "");

  // Format Switcher (Full Video | Short)
  const pairSwitch = document.getElementById("pairFormatSwitch");
  if (p.companion_slug) {
    pairSwitch.style.display = "inline-flex";
    if (p.aspect === "16:9") {
      pairLongSlug = p.slug;
      pairShortSlug = p.companion_slug;
    } else {
      pairShortSlug = p.slug;
      pairLongSlug = p.companion_slug;
    }
    document.getElementById("tabLong").className = "seg-item" + (p.aspect === "16:9" ? " active" : "");
    document.getElementById("tabShort").className = "seg-item" + (p.aspect === "9:16" ? " active" : "");
  } else {
    pairSwitch.style.display = "none";
  }

  // Video Player & Thumbnail
  if (p.final_video_url) {
    const vPlayer = document.getElementById("videoPlayer");
    if (vPlayer.getAttribute("data-src") !== p.final_video_url) {
      vPlayer.src = p.final_video_url;
      vPlayer.setAttribute("data-src", p.final_video_url);
    }
    const tImg = document.getElementById("thumbImg");
    tImg.style.display = p.thumbnail_url ? "block" : "none";
    if (p.thumbnail_url) tImg.src = p.thumbnail_url;
  }

  document.getElementById("ytTitleHidden").value = p.title || "";
  document.getElementById("ytDescHidden").value = p.youtube_ready_description || p.description || "";
  document.getElementById("ytTagsHidden").value = (p.tags || []).join(", ");

  const rbNotice = document.getElementById("rebuildNotice");
  if (rbNotice) rbNotice.style.display = p.needs_rebuild ? "block" : "none";

  const btnPairUp = document.getElementById("btnUploadPair");
  if (btnPairUp) {
    btnPairUp.style.display = p.companion_slug && p.companion_has_video ? "inline-flex" : "none";
  }

  document.getElementById("ytReceiptLink").innerHTML =
    p.youtube_receipt && p.youtube_receipt.studio_url
      ? `<a href="${esc(p.youtube_receipt.studio_url)}" target="_blank" style="color:var(--primary);">Open in YouTube Studio →</a>`
      : "";

  updateHeroStageState();

  // Images Grid
  const pGrid = document.getElementById("photoGrid");
  pGrid.innerHTML = "";
  (p.photos || []).forEach((ph) => {
    const cleanName = ph.key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
    const tile = document.createElement("div");
    tile.className = "img-tile";
    tile.innerHTML = `
      ${ph.exists ? `<img src="${ph.url}" alt="${esc(cleanName)}">` : ""}
      <div class="img-tile-bar">
        <span class="img-caption">${esc(cleanName)}</span>
        <button class="img-replace" onclick="openArchiveBrowser('${escJs(ph.key)}', '${escJs(ph.query)}')">Replace</button>
      </div>`;
    pGrid.appendChild(tile);
  });

  renderScriptScenes(p);
  renderGraphs(p);
  const sceneTarget = document.getElementById("copilotSceneTarget");
  if (sceneTarget) {
    const previous = sceneTarget.value;
    sceneTarget.innerHTML = `<option value="">Whole project / inferred scene</option>` +
      (p.beats || []).map((beat, index) =>
        `<option value="${index}">Scene ${index + 1}: ${esc((beat.badge || beat.scene_type || "scene").slice(0, 55))}</option>`
      ).join("");
    if ([...sceneTarget.options].some((option) => option.value === previous)) {
      sceneTarget.value = previous;
    }
  }
}

function isGraphBeat(beat) {
  return ["data_chart", "altitude_gauge"].includes(beat.scene_type);
}

function graphPreviewHtml(beat) {
  if (beat.clip_url) {
    return `<video class="graph-preview-video" src="${esc(beat.clip_url)}" muted controls preload="metadata"></video>`;
  }
  if (beat.scene_type === "data_chart") {
    const bars = (beat.bars || []).slice(0, 5);
    const max = Math.max(1, ...bars.map((bar) => Number(bar.value || 0)));
    return `<div class="graph-fallback chart-fallback">
      <div class="graph-fallback-title">${esc(beat.chart_title || "Data chart")}</div>
      ${bars.map((bar) => `
        <div class="fallback-bar-row">
          <span>${esc(bar.label || "")}</span>
          <div class="fallback-bar-track"><div class="fallback-bar" style="width:${Math.max(3, Number(bar.value || 0) / max * 100)}%"></div></div>
          <strong>${esc(String(bar.value || ""))}${esc(beat.unit || "")}</strong>
        </div>`).join("")}
    </div>`;
  }
  const actual = Number(beat.gauge_actual || 0);
  const max = Math.max(actual, Number(beat.gauge_max || 100));
  return `<div class="graph-fallback gauge-fallback">
    <div class="graph-fallback-title">${esc(beat.badge || "Gauge")}</div>
    <div class="fallback-gauge-track"><div class="fallback-gauge-fill" style="width:${Math.min(100, actual / max * 100)}%"></div></div>
    <div class="fallback-gauge-labels"><span>${esc(beat.safe_label || "Safe")}</span><strong>${esc(String(actual))}${esc(beat.unit || "")}</strong></div>
  </div>`;
}

function renderGraphs(p) {
  const grid = document.getElementById("graphsGrid");
  const empty = document.getElementById("graphsEmpty");
  const count = document.getElementById("graphsCount");
  const graphs = (p.beats || []).filter(isGraphBeat);
  grid.innerHTML = "";
  count.textContent = `${graphs.length} scene${graphs.length === 1 ? "" : "s"}`;
  empty.style.display = graphs.length ? "none" : "block";
  graphs.forEach((beat) => {
    const beatId = beat.id;
    const card = document.createElement("div");
    card.className = "graph-card";
    card.innerHTML = `
      <div class="graph-preview">${graphPreviewHtml(beat)}</div>
      <div class="graph-card-body">
        <div class="graph-card-kicker">${esc(beat.scene_type === "data_chart" ? "Data chart" : "Gauge")} • Scene ${beatId + 1}</div>
        <h4>${esc(beat.chart_title || beat.badge || "Graph scene")}</h4>
        <p>${esc(beat.narration || "")}</p>
        <div class="graph-actions">
          <button class="btn-secondary" onclick="openGraphReplaceModal(${beatId})">Replace with image</button>
          <button class="btn-danger-soft" onclick="removeGraph(${beatId})">Remove graph</button>
        </div>
      </div>`;
    grid.appendChild(card);
  });
}

function openGraphReplaceModal(beatId) {
  activeGraphBeatId = beatId;
  document.getElementById("graphReplaceTitle").textContent = "Replace Graph";
  const picker = document.getElementById("graphImagePicker");
  picker.innerHTML = "";
  const photos = (currentProject.photos || []).filter((photo) => photo.exists);
  if (!photos.length) {
    picker.innerHTML = `<div class="graphs-empty">No project images are available yet.</div>`;
  } else {
    photos.forEach((photo) => {
      const cleanName = photo.key.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
      const option = document.createElement("button");
      option.className = "graph-image-option";
      option.innerHTML = `<img src="${esc(photo.url)}" alt="${esc(cleanName)}"><span>${esc(cleanName)}</span>`;
      option.onclick = () => replaceGraphWithPhoto(photo.key);
      picker.appendChild(option);
    });
  }
  document.getElementById("graphReplaceModal").classList.add("open");
}

function closeGraphReplaceModal() {
  document.getElementById("graphReplaceModal").classList.remove("open");
  activeGraphBeatId = null;
}

async function saveGraphBeatChanges(mutator) {
  if (!currentSlug || !currentProject) return;
  const beats = (currentProject.beats || []).map((beat) => {
    const copy = {
      id: beat.id,
      badge: beat.badge,
      scene_type: beat.scene_type,
      photo: beat.photo,
      narration: beat.narration,
    };
    if (mutator) mutator(copy);
    return copy;
  });
  const res = await api(`/api/projects/${encodeURIComponent(currentSlug)}/save`, {
    method: "POST",
    body: JSON.stringify({ beats }),
  });
  if (res.ok) {
    currentProject = res.project;
    renderWorkspace(res.project);
  }
}

async function replaceGraphWithPhoto(photoKey) {
  if (activeGraphBeatId === null) return;
  const beatId = activeGraphBeatId;
  closeGraphReplaceModal();
  await saveGraphBeatChanges((beat) => {
    if (beat.id === beatId) {
      beat.scene_type = "archival_photo";
      beat.photo = photoKey;
    }
  });
}

async function removeGraph(beatId) {
  if (!confirm("Remove this graph and use an existing project image in its place?")) return;
  const fallback = (currentProject.photos || []).find((photo) => photo.exists);
  await saveGraphBeatChanges((beat) => {
    if (beat.id === beatId) {
      beat.scene_type = "archival_photo";
      beat.photo = fallback ? fallback.key : "";
    }
  });
}

function renderScriptScenes(p) {
  document.getElementById("btnToggleEdit").textContent = editMode ? "Cancel" : "Edit";
  document.getElementById("btnSaveEdits").style.display = editMode ? "inline-flex" : "none";

  const bCont = document.getElementById("beatsContainer");
  bCont.innerHTML = "";
  (p.beats || []).forEach((b, idx) => {
    const card = document.createElement("div");
    card.className = "scene-card";
    const num = String(idx + 1).padStart(2, "0");
    if (!editMode) {
      card.innerHTML = `
        <div class="scene-top">
          <span class="scene-label">${num} &nbsp;${esc(b.badge || "")}</span>
          <div class="row" style="gap:8px;">
            ${b.duration_sec ? `<span>${Math.round(b.duration_sec)}s</span>` : ""}
            ${b.clip_ready ? `<span style="color:var(--green);font-size:11.5px;">✓ Saved</span>` : ""}
          </div>
        </div>
        <p class="scene-text">${esc(b.narration || "")}</p>`;
    } else {
      card.innerHTML = `
        <div style="margin-bottom:8px;">
          <input type="text" class="b-badge" value="${esc(b.badge || "")}">
        </div>
        <textarea class="b-narr" style="min-height:70px;">${esc(b.narration || "")}</textarea>`;
    }
    bCont.appendChild(card);
  });
}

function toggleEditMode() {
  if (!currentProject) return;
  editMode = !editMode;
  renderScriptScenes(currentProject);
}

async function saveProjectEdits() {
  if (!currentSlug || !currentProject) return;
  const cards = document.querySelectorAll("#beatsContainer .scene-card");
  const beats = Array.from(cards).map((c, idx) => ({
    id: idx,
    badge: c.querySelector(".b-badge").value,
    scene_type: currentProject.beats[idx].scene_type,
    photo: currentProject.beats[idx].photo,
    narration: c.querySelector(".b-narr").value,
  }));
  const res = await api(`/api/projects/${encodeURIComponent(currentSlug)}/save`, {
    method: "POST",
    body: JSON.stringify({ beats }),
  });
  if (res.ok) {
    editMode = false;
    currentProject = res.project;
    renderWorkspace(res.project);
  }
}

function switchPairTab(which) {
  const target = which === "long" ? pairLongSlug : pairShortSlug;
  if (target) selectProject(target);
}

/* Go & Cancel (Cancel ONLY exists while building!) */
async function startBuild(forceRebuild = false) {
  if (!currentSlug) return;
  const comp = currentProject ? currentProject.companion_slug : "";
  const res = await api("/api/jobs/run_stage", {
    method: "POST",
    body: JSON.stringify({
      slug: currentSlug,
      companion_slug: comp,
      action: comp ? "render_pair" : "render_full",
      force_rebuild: Boolean(forceRebuild),
    }),
  });
  if (res.error) alert(res.error);
  pollStatus();
}

async function cancelJob() {
  await api("/api/jobs/cancel", { method: "POST" });
  pollStatus();
}

/* Live Poll */
async function pollStatus() {
  try {
    const s = await api("/api/status");
    // Cancel button & Build view ONLY show when a job is actively running!
    isBuildingNow = Boolean(s.is_busy);
    const isAgentScripting = s.state === "agent_working";
    updateHeroStageState();

    // Persistent Top Progress Bar (Lights up during BOTH Stage 1-2 Script/Photo Writing AND Stage 3-5 GPU Rendering!)
    const gBanner = document.getElementById("globalProgressBanner");
    if (isBuildingNow) {
      const pct = Math.max(4, s.progress_pct || 5);
      const headline = friendlyStepText(s.current_step, s.stage_num);
      const elapsedSuffix = s.elapsed_sec > 1 ? ` • ${formatElapsed(s.elapsed_sec)} elapsed` : "";
      const etaSuffix = !isAgentScripting ? estimateEta(pct, s.elapsed_sec) : "";
      const nextSuffix = s.next_step ? ` • ${s.next_step.replace(/^Up Next:\s*/i, "Next: ")}` : "";

      if (gBanner) {
        gBanner.style.display = "block";
        document.getElementById("gpTitle").textContent = isAgentScripting
          ? `Stage ${s.stage_num || 1}/2 — ${headline}`
          : headline;
        document.getElementById("gpSub").textContent = `${pct}% complete${elapsedSuffix}${etaSuffix}${nextSuffix}`;
        document.getElementById("gpPct").textContent = `${pct}%`;
        document.getElementById("gpFill").style.width = `${pct}%`;
      }

      document.getElementById("buildHeadline").textContent = headline;
      document.getElementById("buildSubline").textContent = `${pct}% complete${elapsedSuffix}${etaSuffix}`;
      const bBadge = document.getElementById("buildPctBadge");
      if (bBadge) bBadge.textContent = `${pct}%`;
      document.getElementById("pbar").style.width = `${pct}%`;

      // Map backend stages (3=Voice/Subs, 4=Animation, 5=Final) cleanly onto 4 simple pills
      const isSubStep = s.stage_num === 3 && /whisper|caption|subtitl|translat/i.test(String(s.current_step || ""));
      const activePill = s.stage_num < 3 ? 1 : s.stage_num === 3 ? (isSubStep ? 2 : 1) : s.stage_num === 4 ? 3 : 4;
      for (let i = 1; i <= 4; i++) {
        const el = document.getElementById(`sp${i}`);
        el.className = "step-pill" + (i < activePill ? " done" : i === activePill ? " active" : "");
      }
    } else if (gBanner) {
      gBanner.style.display = "none";
    }

    // Error Notice
    const eb = document.getElementById("errorBanner");
    if (s.last_error) {
      eb.classList.add("open");
      document.getElementById("errTitle").textContent = "Build interrupted";
      document.getElementById("errDetail").textContent = s.last_error.detail || s.last_error.title || "";
      lastFailedAction = s.last_error.failed_action || null;
    } else {
      eb.classList.remove("open");
    }

    // Activity Log
    const lb = document.getElementById("logBox");
    if (s.logs && s.logs.length) {
      lb.innerHTML = s.logs
        .map((l) => `<div><span style="color:var(--subtle);margin-right:10px;">${esc(l.ts)}</span>${esc(l.text)}</div>`)
        .join("");
      lb.scrollTop = lb.scrollHeight;
    } else {
      lb.innerHTML = `<div>No recent activity.</div>`;
    }

    if (s.active_slug && s.active_slug !== currentSlug && (isBuildingNow || s.state === "waiting_approval")) {
      await loadProjectsList(false);
      await selectProject(s.active_slug);
    } else if (currentSlug && s.state !== lastJobState) {
      await loadProjectsList(false);
      const p = await api(`/api/projects/${encodeURIComponent(currentSlug)}`);
      if (!p.error) {
        currentProject = p;
        renderWorkspace(p);
      }
    }
    lastJobState = s.state;
  } catch (e) {}
}

/* Image Replacement Modal */
function openArchiveBrowser(photoKey, initialQuery) {
  activeArchivePhotoKey = photoKey;
  document.getElementById("archiveQueryInput").value = initialQuery || "";
  document.getElementById("archiveResultsGrid").innerHTML = "";
  document.getElementById("archiveModal").classList.add("open");
  execArchiveSearch();
}
function closeArchiveModal() {
  document.getElementById("archiveModal").classList.remove("open");
}

async function execArchiveSearch() {
  const q = document.getElementById("archiveQueryInput").value.trim();
  if (!q) return;
  const st = document.getElementById("archiveStatusTxt");
  const grid = document.getElementById("archiveResultsGrid");
  st.textContent = "Searching...";
  grid.innerHTML = "";
  try {
    const data = await api(`/api/archives/search?q=${encodeURIComponent(q)}&source=all`);
    archiveHitsCache = data.results || [];
    st.textContent = `${archiveHitsCache.length} images found`;
    archiveHitsCache.forEach((hit, idx) => {
      const card = document.createElement("div");
      card.className = "search-card";
      card.innerHTML = `
        <img src="${esc(hit.thumb_url)}" alt="${esc(hit.title)}" loading="lazy">
        <div class="search-card-body">
          <div style="color:var(--text);line-height:1.3;">${esc(hit.title)}</div>
          <button class="btn-secondary" style="width:100%;padding:5px;" onclick="pickArchiveCandidate(${idx})">Use Image</button>
        </div>`;
      grid.appendChild(card);
    });
  } catch (e) {
    st.textContent = "Could not load images.";
  }
}

async function pickArchiveCandidate(idx) {
  const cand = archiveHitsCache[idx];
  if (!cand || !currentSlug || !activeArchivePhotoKey) return;
  const res = await api(
    `/api/projects/${encodeURIComponent(currentSlug)}/photos/${encodeURIComponent(activeArchivePhotoKey)}/select`,
    { method: "POST", body: JSON.stringify(cand) }
  );
  if (!res.error) {
    closeArchiveModal();
    currentProject = res.project;
    renderWorkspace(res.project);
  }
}

function triggerLocalUploadFromModal() {
  closeArchiveModal();
  const inp = document.getElementById("hiddenPhotoUpload");
  inp.value = "";
  inp.click();
}

async function handleLocalPhotoUpload(ev) {
  const file = ev.target.files[0];
  if (!file || !currentSlug || !activeArchivePhotoKey) return;
  const fd = new FormData();
  fd.append("file", file);
  const res = await api(
    `/api/projects/${encodeURIComponent(currentSlug)}/photos/${encodeURIComponent(activeArchivePhotoKey)}/upload`,
    { method: "POST", body: fd }
  );
  if (!res.error) {
    currentProject = res.project;
    renderWorkspace(res.project);
  }
}

/* YouTube, System Doctor, Folder & Copy Helpers */
async function openSettings() {
  try {
    const s = await api("/api/settings");
    document.getElementById("chkPauseStages").checked = Boolean(s.pause_between_stages);
    document.getElementById("llmProvider").value = s.llm_provider || "wikipedia_offline";
    document.getElementById("geminiApiKey").value = s.gemini_api_key || "";
    document.getElementById("geminiModel").value = s.gemini_model || "";
    document.getElementById("openAIBaseUrl").value = s.openai_base_url || "";
    document.getElementById("openAIApiKey").value = s.openai_api_key || "";
    document.getElementById("openAIModel").value = s.openai_model || "";
    document.getElementById("visualImageMotion").value = s.visual_image_motion || "still";
    document.getElementById("visualCallouts").value = s.visual_callouts || "off";
    document.getElementById("visualCharts").value = s.visual_charts || "necessary";
    toggleAIProviderFields();
    const st = await api("/api/youtube/status");
    document.getElementById("ytAuthStatusTxt").textContent =
      st.message || (st.is_authenticated ? "YouTube account is connected." : "Connect once to upload Private drafts in one click.");
  } catch (e) {}
  document.getElementById("settingsModal").classList.add("open");
}

function toggleAIProviderFields() {
  const provider = document.getElementById("llmProvider").value;
  document.getElementById("geminiSettings").style.display = provider === "gemini_free" ? "block" : "none";
  document.getElementById("openaiSettings").style.display = provider === "openai_compat" ? "block" : "none";
}

async function saveAISettings(btn) {
  const status = document.getElementById("aiSettingsStatus");
  const old = btn.textContent;
  btn.textContent = "Saving...";
  status.textContent = "";
  try {
    const res = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        llm_provider: document.getElementById("llmProvider").value,
        gemini_api_key: document.getElementById("geminiApiKey").value,
        gemini_model: document.getElementById("geminiModel").value,
        openai_base_url: document.getElementById("openAIBaseUrl").value,
        openai_api_key: document.getElementById("openAIApiKey").value,
        openai_model: document.getElementById("openAIModel").value,
      }),
    });
    if (res.error) throw new Error(res.error);
    status.textContent = "Saved.";
  } catch (e) {
    status.textContent = "Could not save.";
  } finally {
    btn.textContent = old;
  }
}

async function saveVisualSettings(btn) {
  const status = document.getElementById("visualSettingsStatus");
  const old = btn.textContent;
  btn.textContent = "Saving...";
  status.textContent = "";
  try {
    const res = await api("/api/settings", {
      method: "POST",
      body: JSON.stringify({
        visual_image_motion: document.getElementById("visualImageMotion").value,
        visual_callouts: document.getElementById("visualCallouts").value,
        visual_charts: document.getElementById("visualCharts").value,
      }),
    });
    if (res.error) throw new Error(res.error);
    status.textContent = "Saved.";
  } catch (e) {
    status.textContent = "Could not save.";
  } finally {
    btn.textContent = old;
  }
}

async function openYouTubeSetupGuide() {
  await api("/api/youtube/open_guide", { method: "POST" });
}

async function runDoctorCheck(btn) {
  const box = document.getElementById("doctorOutput");
  const old = btn ? btn.textContent : "";
  if (btn) btn.textContent = "Checking...";
  box.textContent = "Testing GPU, NVENC encoder, voice models, disk & YouTube auth...";
  try {
    const rep = await api("/api/doctor");
    box.innerHTML = (rep.checks || [])
      .map((c) => {
        const icon = c.ok ? (c.connected === false ? "•" : "✓") : "✕";
        const col = c.ok ? (c.connected === false ? "var(--muted)" : "var(--green)") : "#f87171";
        return `<div style="margin-top:4px;"><span style="color:${col};font-weight:700;margin-right:6px;">${icon}</span><strong style="color:var(--text);">${esc(c.name)}:</strong> ${esc(c.detail)}</div>`;
      })
      .join("");
  } catch (e) {
    box.textContent = "Could not complete system check.";
  } finally {
    if (btn) btn.textContent = old || "Verify System";
  }
}

async function cleanTempStorage(btn) {
  const box = document.getElementById("doctorOutput");
  const old = btn ? btn.textContent : "";
  if (btn) btn.textContent = "Cleaning...";
  try {
    const res = await api("/api/cleanup_temp", { method: "POST" });
    if (res.error) {
      box.textContent = res.error;
    } else {
      box.innerHTML = `<span style="color:var(--green);font-weight:600;">✓ Cleaned ${res.cleaned_items} temp folder(s) (${res.freed_mb} MB freed).</span> Final videos & checkpoints preserved.`;
    }
  } catch (e) {
    box.textContent = "Cleanup could not run right now.";
  } finally {
    if (btn) btn.textContent = old || "Free Temp Space";
  }
}

async function togglePauseStagesSetting() {
  await api("/api/settings", {
    method: "POST",
    body: JSON.stringify({
      pause_between_stages: document.getElementById("chkPauseStages").checked,
    }),
  });
}
function closeSettings() {
  document.getElementById("settingsModal").classList.remove("open");
}

async function authorizeYouTube() {
  const res = await api("/api/youtube/auth", { method: "POST" });
  if (res.error) {
    document.getElementById("ytAuthStatusTxt").textContent = res.error;
    await openYouTubeSetupGuide();
    return;
  }
  alert("Complete sign-in in the browser window that just opened.");
}

async function uploadToYouTubePrivate(uploadPair = false) {
  if (!currentSlug) return;
  const yt = await api("/api/youtube/status");
  if (!yt.is_authenticated) {
    await openSettings();
    return;
  }
  const comp = currentProject ? currentProject.companion_slug : "";
  const res = await api("/api/jobs/run_stage", {
    method: "POST",
    body: JSON.stringify({
      slug: currentSlug,
      companion_slug: uploadPair ? comp : "",
      action: uploadPair && comp ? "upload_pair" : "upload_youtube",
      privacy: "private",
    }),
  });
  if (res.error) alert(res.error);
  pollStatus();
}

async function openOutputFolder() {
  if (!currentSlug) return;
  await api(`/api/projects/${encodeURIComponent(currentSlug)}/open_folder`, { method: "POST" });
}

/* Delete Project + Confirmation Modal */
function openDeleteModal() {
  if (!currentSlug || !currentProject) return;
  if (isBuildingNow) {
    alert("Cancel or wait for the active build to finish before deleting a project.");
    return;
  }
  const cleanTitle = (currentProject.title || currentSlug).replace(" #Shorts", "");
  document.getElementById("deleteModalDesc").innerHTML =
    `Are you sure you want to permanently delete <strong>${esc(cleanTitle)}</strong>?`;
  const pairWrap = document.getElementById("deletePairWrap");
  const chkPair = document.getElementById("chkDeletePair");
  if (currentProject.companion_slug) {
    pairWrap.style.display = "block";
    chkPair.checked = true;
  } else {
    pairWrap.style.display = "none";
    chkPair.checked = false;
  }
  document.getElementById("deleteConfirmModal").classList.add("open");
}

function closeDeleteModal() {
  document.getElementById("deleteConfirmModal").classList.remove("open");
}

async function confirmDeleteProject() {
  if (!currentSlug) return;
  const btn = document.getElementById("btnConfirmDelete");
  const oldTxt = btn.textContent;
  btn.disabled = true;
  btn.textContent = "Deleting...";

  // Release any Windows WebView2 HTML5 media file locks before rmtree runs
  for (const mediaId of ["videoPlayer", "earlyVoicePlayer"]) {
    const el = document.getElementById(mediaId);
    if (el) {
      try {
        el.pause();
        el.removeAttribute("src");
        el.removeAttribute("data-src");
        el.load();
      } catch (e) {}
    }
  }

  try {
    const deletePair = Boolean(currentProject && currentProject.companion_slug && document.getElementById("chkDeletePair").checked);
    const res = await api(`/api/projects/${encodeURIComponent(currentSlug)}/delete`, {
      method: "POST",
      body: JSON.stringify({ delete_pair: deletePair }),
    });
    if (res.error) {
      alert(res.error);
      return;
    }
    closeDeleteModal();
    currentSlug = "";
    currentProject = null;
    pairLongSlug = "";
    pairShortSlug = "";
    await loadProjectsList(true);
  } catch (e) {
    alert("Could not delete project right now.");
  } finally {
    btn.disabled = false;
    btn.textContent = oldTxt;
  }
}

async function dismissError() {
  await api("/api/error/dismiss", { method: "POST" });
  pollStatus();
}
async function retryFailedAction() {
  if (!lastFailedAction || !lastFailedAction.slug) return;
  await dismissError();
  await api("/api/jobs/run_stage", { method: "POST", body: JSON.stringify(lastFailedAction) });
}
async function clearLogs() {
  await api("/api/logs/clear", { method: "POST" });
  pollStatus();
}

function copyValue(id, btn) {
  navigator.clipboard.writeText(document.getElementById(id).value);
  const old = btn.textContent;
  btn.textContent = "Copied ✓";
  setTimeout(() => (btn.textContent = old), 1400);
}

let _pollTimer = null;
function scheduleNextPoll() {
  if (_pollTimer) clearTimeout(_pollTimer);
  // Zero background polling while minimized/hidden & idle; fast 1s during active builds, calm 5s when idle
  if (document.hidden && !isBuildingNow) return;
  const delay = isBuildingNow ? 1000 : 5000;
  _pollTimer = setTimeout(async () => {
    await pollStatus();
    scheduleNextPoll();
  }, delay);
}

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) {
    pollStatus().then(scheduleNextPoll);
  }
});

loadProjectsList(true);
pollStatus().then(scheduleNextPoll);
