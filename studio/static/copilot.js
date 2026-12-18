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
