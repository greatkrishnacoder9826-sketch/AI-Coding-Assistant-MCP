/* RepoX Interactive Client Logic */

function getSessionId() {
  const key = "repox_session_id";
  let existing = localStorage.getItem(key);
  if (!existing) {
    existing = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : `sess_${Date.now()}_${Math.random().toString(16).slice(2)}`;
    localStorage.setItem(key, existing);
  }
  return existing;
}

const state = {
  sessionId: getSessionId(),
  owner: "Krishna19960",
  repo: "test-buggy-repo",
  currentPath: "",
  activeProposalId: null,
  viewedFile: null,
  passcodeRequired: false,
};

const el = {
  cursorAura: document.getElementById("cursor-aura"),
  connectForm: document.getElementById("connect-form"),
  repoInput: document.getElementById("repo-input"),
  connectBtn: document.getElementById("connect-btn"),
  refreshBtn: document.getElementById("refresh-btn"),
  clearBtn: document.getElementById("clear-btn"),
  keysBtn: document.getElementById("keys-btn"),
  keysModal: document.getElementById("keys-modal"),
  keysCloseBtn: document.getElementById("keys-close-btn"),
  keysForm: document.getElementById("keys-form"),
  keysResetBtn: document.getElementById("keys-reset-btn"),
  customGithubInput: document.getElementById("custom-github-input"),
  customGroqInput: document.getElementById("custom-groq-input"),
  healthPill: document.getElementById("health-pill"),
  healthText: document.getElementById("health-text"),
  repoMeta: document.getElementById("repo-meta"),
  currentPath: document.getElementById("current-path"),
  fileList: document.getElementById("file-list"),
  tabBtns: document.querySelectorAll(".tab-btn"),
  tabPanes: document.querySelectorAll(".tab-pane"),
  chatFeed: document.getElementById("chat-feed"),
  chatForm: document.getElementById("chat-form"),
  chatInput: document.getElementById("chat-input"),
  chatSendBtn: document.getElementById("chat-send-btn"),
  debugForm: document.getElementById("debug-form"),
  tracebackInput: document.getElementById("traceback-input"),
  fillSampleTb: document.getElementById("fill-sample-tb"),
  debugSubmitBtn: document.getElementById("debug-submit-btn"),
  debugOutput: document.getElementById("debug-output"),
  proposeForm: document.getElementById("propose-form"),
  editPath: document.getElementById("edit-path"),
  editSummary: document.getElementById("edit-summary"),
  editContent: document.getElementById("edit-content"),
  loadCurrentFileBtn: document.getElementById("load-current-file-btn"),
  proposeBtn: document.getElementById("propose-btn"),
  proposalGate: document.getElementById("proposal-gate"),
  proposalTitle: document.getElementById("proposal-title"),
  proposalMeta: document.getElementById("proposal-meta"),
  diffView: document.getElementById("diff-view"),
  approvePrBtn: document.getElementById("approve-pr-btn"),
  rejectPrBtn: document.getElementById("reject-pr-btn"),
  applyResult: document.getElementById("apply-result"),
  viewerFilename: document.getElementById("viewer-filename"),
  viewerMeta: document.getElementById("viewer-meta"),
  viewerCode: document.getElementById("viewer-code"),
  sendToEditBtn: document.getElementById("send-to-edit-btn"),
};

// Liquid cursor distortion aura
window.addEventListener("pointermove", (e) => {
  if (!el.cursorAura) return;
  el.cursorAura.style.left = `${e.clientX}px`;
  el.cursorAura.style.top = `${e.clientY}px`;
});

function switchTab(name) {
  el.tabBtns.forEach((btn) => {
    const active = btn.dataset.tab === name;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
  el.tabPanes.forEach((pane) => {
    pane.classList.toggle("active", pane.id === `tab-${name}`);
  });
}

el.tabBtns.forEach((btn) => {
  btn.addEventListener("click", () => switchTab(btn.dataset.tab));
});

async function apiJson(url, options = {}) {
  const res = await fetch(url, {
    headers: {
      "Content-Type": "application/json",
      "X-RepoX-Session": state.sessionId,
      ...(options.headers || {}),
    },
    ...options,
  });
  const data = await res.json();
  if (!res.ok) {
    throw new Error(data.error || `Request failed (${res.status})`);
  }
  return data;
}

async function checkHealth() {
  try {
    const data = await apiJson("/api/health");
    state.passcodeRequired = Boolean(data.passcode_required);
    const ready = data.groq_configured && data.github_configured;
    el.healthPill.className = `status-pill ${ready ? "ready" : "warn"}`;
    if (ready) {
      el.healthText.textContent = data.using_custom_github || data.using_custom_groq
        ? "Custom Session Keys"
        : "MCP + Groq Ready";
    } else {
      const missing = [];
      if (!data.github_configured) missing.push("GITHUB_TOKEN");
      if (!data.groq_configured) missing.push("GROQ_API_KEY");
      el.healthText.textContent = `Missing: ${missing.join(", ")}`;
    }
  } catch {
    el.healthPill.className = "status-pill warn";
    el.healthText.textContent = "Server Offline";
  }
}

function renderRepoMeta(data) {
  el.repoMeta.classList.remove("empty-state");
  el.repoMeta.innerHTML = "";

  const title = document.createElement("strong");
  title.textContent = data.full_name;
  const desc = document.createElement("p");
  desc.className = "muted";
  desc.textContent = data.description || "No description provided.";

  const badges = document.createElement("div");
  badges.className = "meta-badges";
  [
    `branch: ${data.default_branch}`,
    data.language || "N/A",
    `★ ${data.stars}`,
    `issues: ${data.open_issues}`,
  ].forEach((text) => {
    const span = document.createElement("span");
    span.className = "meta-badge";
    span.textContent = text;
    badges.appendChild(span);
  });

  el.repoMeta.append(title, desc, badges);
}

function renderFileList(entries, path) {
  state.currentPath = path || "";
  el.currentPath.textContent = path ? `/${path}` : "/";
  el.fileList.innerHTML = "";

  if (path) {
    const parent = path.includes("/") ? path.slice(0, path.lastIndexOf("/")) : "";
    const backBtn = document.createElement("button");
    backBtn.className = "file-item";
    backBtn.innerHTML = `<span>..</span><span class="file-tag">up</span>`;
    backBtn.addEventListener("click", () => loadDirectory(parent));
    el.fileList.appendChild(backBtn);
  }

  if (!entries.length) {
    const empty = document.createElement("div");
    empty.className = "empty-state";
    empty.textContent = "Empty directory.";
    el.fileList.appendChild(empty);
    return;
  }

  const sorted = [...entries].sort((a, b) => {
    if (a.type === b.type) return (a.name || "").localeCompare(b.name || "");
    return a.type === "dir" ? -1 : 1;
  });

  sorted.forEach((entry) => {
    const btn = document.createElement("button");
    btn.className = "file-item";
    const icon = entry.type === "dir" ? "▸ " : "";
    const tag = entry.type === "dir" ? "dir" : `${entry.size ?? 0} B`;
    btn.innerHTML = `<span>${icon}${escapeHtml(entry.name || entry.path)}</span><span class="file-tag">${tag}</span>`;
    btn.addEventListener("click", () => {
      if (entry.type === "dir") {
        loadDirectory(entry.path);
      } else {
        openFileViewer(entry.path);
      }
    });
    el.fileList.appendChild(btn);
  });
}

async function connectRepository(repoSlug) {
  el.connectBtn.disabled = true;
  el.connectBtn.textContent = "Syncing...";
  try {
    const data = await apiJson("/api/connect", {
      method: "POST",
      body: JSON.stringify({ repo_slug: repoSlug }),
    });
    state.owner = data.owner;
    state.repo = data.repo;
    renderRepoMeta(data);
    renderFileList(data.entries || [], "");
  } catch (err) {
    el.repoMeta.className = "repo-meta";
    el.repoMeta.textContent = `Connection error: ${err.message}`;
  } finally {
    el.connectBtn.disabled = false;
    el.connectBtn.textContent = "Connect";
  }
}

async function loadDirectory(path) {
  try {
    const params = new URLSearchParams({
      owner: state.owner,
      repo: state.repo,
      path: path || "",
    });
    const data = await apiJson(`/api/files?${params}`);
    renderFileList(data.entries || [], path || "");
  } catch (err) {
    appendChatMessage("error", `Explorer error: ${err.message}`);
  }
}

async function openFileViewer(path) {
  try {
    const params = new URLSearchParams({
      owner: state.owner,
      repo: state.repo,
      path,
    });
    const file = await apiJson(`/api/file?${params}`);
    state.viewedFile = file;
    el.viewerFilename.textContent = file.path;
    el.viewerMeta.textContent = `${file.size} bytes · SHA ${file.sha.slice(0, 7)}`;
    el.viewerCode.textContent = file.content;
    el.sendToEditBtn.classList.remove("hidden");
    switchTab("viewer");
  } catch (err) {
    appendChatMessage("error", `File read error: ${err.message}`);
  }
}

function escapeHtml(text) {
  return String(text)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;");
}

function appendChatMessage(role, text, toolHistory = [], proposal = null) {
  const card = document.createElement("div");
  card.className = `msg ${role}`;

  if (toolHistory && toolHistory.length) {
    const trace = document.createElement("div");
    trace.className = "tool-trace";
    toolHistory.forEach((step) => {
      const pill = document.createElement("span");
      pill.className = "tool-pill";
      pill.textContent = step.name;
      trace.appendChild(pill);
    });
    card.appendChild(trace);
  }

  const body = document.createElement("div");
  body.textContent = text;
  card.appendChild(body);

  if (proposal) {
    const cta = document.createElement("button");
    cta.type = "button";
    cta.className = "btn btn-neon";
    cta.style.marginTop = "10px";
    cta.textContent = `Review Unified Diff for ${proposal.path} →`;
    cta.addEventListener("click", () => {
      showProposalGate(proposal);
      switchTab("edit");
    });
    card.appendChild(cta);
  }

  el.chatFeed.appendChild(card);
  el.chatFeed.scrollTop = el.chatFeed.scrollHeight;
}

function renderDiff(diffText) {
  el.diffView.innerHTML = "";
  const lines = (diffText || "").split("\n");
  lines.forEach((line) => {
    const span = document.createElement("span");
    span.className = "diff-line";
    if (line.startsWith("+") && !line.startsWith("+++")) {
      span.classList.add("diff-add");
    } else if (line.startsWith("-") && !line.startsWith("---")) {
      span.classList.add("diff-del");
    } else if (line.startsWith("@@")) {
      span.classList.add("diff-hunk");
    }
    span.textContent = line;
    el.diffView.appendChild(span);
  });
}

function showProposalGate(proposal) {
  state.activeProposalId = proposal.proposal_id;
  el.proposalTitle.textContent = `Unified Diff — ${proposal.path}`;
  el.proposalMeta.textContent =
    `Branch: ${proposal.branch_name} → ${proposal.base_branch} · Base SHA ${proposal.original_sha.slice(0, 7)}`;
  renderDiff(proposal.diff);
  el.applyResult.classList.add("hidden");
  el.approvePrBtn.disabled = false;
  el.rejectPrBtn.disabled = false;
  el.proposalGate.classList.remove("hidden");
}

// Event bindings
el.connectForm.addEventListener("submit", (e) => {
  e.preventDefault();
  connectRepository(el.repoInput.value);
});

el.refreshBtn.addEventListener("click", () => {
  connectRepository(`${state.owner}/${state.repo}`);
});

el.clearBtn.addEventListener("click", async () => {
  await apiJson("/api/clear", { method: "POST" });
  appendChatMessage("assistant", "Conversation memory cleared for this session.");
});

el.keysBtn.addEventListener("click", () => {
  el.keysModal.classList.remove("hidden");
});

el.keysCloseBtn.addEventListener("click", () => {
  el.keysModal.classList.add("hidden");
});

el.keysForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const payload = {};
  if (el.customGithubInput.value.trim()) payload.github_token = el.customGithubInput.value.trim();
  if (el.customGroqInput.value.trim()) payload.groq_api_key = el.customGroqInput.value.trim();
  await apiJson("/api/session-keys", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  el.customGithubInput.value = "";
  el.customGroqInput.value = "";
  el.keysModal.classList.add("hidden");
  await checkHealth();
  await connectRepository(`${state.owner}/${state.repo}`);
});

el.keysResetBtn.addEventListener("click", async () => {
  await apiJson("/api/session-keys", {
    method: "POST",
    body: JSON.stringify({ github_token: "", groq_api_key: "" }),
  });
  el.customGithubInput.value = "";
  el.customGroqInput.value = "";
  el.keysModal.classList.add("hidden");
  await checkHealth();
  await connectRepository(`${state.owner}/${state.repo}`);
});

document.querySelectorAll(".chip").forEach((chip) => {
  chip.addEventListener("click", () => {
    el.chatInput.value = chip.dataset.prompt || "";
    el.chatInput.focus();
  });
});

el.chatForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const msg = el.chatInput.value.trim();
  if (!msg) return;
  el.chatInput.value = "";
  appendChatMessage("user", msg);
  el.chatSendBtn.disabled = true;
  el.chatSendBtn.textContent = "Thinking...";

  try {
    const res = await apiJson("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        owner: state.owner,
        repo: state.repo,
        message: msg,
      }),
    });
    appendChatMessage("assistant", res.answer, res.tool_history || [], res.detected_proposal);
  } catch (err) {
    appendChatMessage("error", err.message);
  } finally {
    el.chatSendBtn.disabled = false;
    el.chatSendBtn.textContent = "Send";
  }
});

el.fillSampleTb.addEventListener("click", () => {
  el.tracebackInput.value =
    'Traceback (most recent call last):\n  File "dummy.py", line 4, in <module>\n    z = print("z",z)\nNameError: name \'z\' is not defined';
});

el.debugForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  const tb = el.tracebackInput.value.trim();
  if (!tb) return;
  el.debugSubmitBtn.disabled = true;
  el.debugSubmitBtn.textContent = "Diagnosing...";
  el.debugOutput.classList.remove("hidden");
  el.debugOutput.textContent = "Inspecting traceback via MCP...";

  try {
    const res = await apiJson("/api/debug", {
      method: "POST",
      body: JSON.stringify({
        owner: state.owner,
        repo: state.repo,
        traceback_text: tb,
      }),
    });
    el.debugOutput.innerHTML = "";
    if (res.tool_history && res.tool_history.length) {
      const trace = document.createElement("div");
      trace.className = "tool-trace";
      res.tool_history.forEach((s) => {
        const pill = document.createElement("span");
        pill.className = "tool-pill";
        pill.textContent = s.name;
        trace.appendChild(pill);
      });
      el.debugOutput.appendChild(trace);
    }
    const textDiv = document.createElement("div");
    textDiv.style.whiteSpace = "pre-wrap";
    textDiv.textContent = res.diagnosis;
    el.debugOutput.appendChild(textDiv);
  } catch (err) {
    el.debugOutput.textContent = `Diagnosis error: ${err.message}`;
  } finally {
    el.debugSubmitBtn.disabled = false;
    el.debugSubmitBtn.textContent = "Diagnose Error";
  }
});

el.loadCurrentFileBtn.addEventListener("click", async () => {
  const path = el.editPath.value.trim();
  if (!path) return;
  try {
    const params = new URLSearchParams({ owner: state.owner, repo: state.repo, path });
    const file = await apiJson(`/api/file?${params}`);
    el.editContent.value = file.content;
  } catch (err) {
    el.applyResult.classList.remove("hidden");
    el.applyResult.textContent = `Could not load file: ${err.message}`;
  }
});

el.sendToEditBtn.addEventListener("click", () => {
  if (!state.viewedFile) return;
  el.editPath.value = state.viewedFile.path;
  el.editContent.value = state.viewedFile.content;
  switchTab("edit");
});

el.proposeForm.addEventListener("submit", async (e) => {
  e.preventDefault();
  el.proposeBtn.disabled = true;
  el.proposeBtn.textContent = "Generating Diff...";
  try {
    const proposal = await apiJson("/api/propose-edit", {
      method: "POST",
      body: JSON.stringify({
        owner: state.owner,
        repo: state.repo,
        path: el.editPath.value.trim(),
        proposed_content: el.editContent.value,
        summary: el.editSummary.value.trim(),
      }),
    });
    showProposalGate(proposal);
  } catch (err) {
    el.proposalGate.classList.remove("hidden");
    el.diffView.textContent = "";
    el.applyResult.classList.remove("hidden");
    el.applyResult.textContent = `Proposal error: ${err.message}`;
  } finally {
    el.proposeBtn.disabled = false;
    el.proposeBtn.textContent = "Preview Unified Diff (Read-Only)";
  }
});

async function submitApproval(approved) {
  if (!state.activeProposalId) return;
  let passcode = "";
  if (approved && state.passcodeRequired) {
    passcode = window.prompt("Enter PR Approval Passcode (REPOX_PR_PASSCODE):") || "";
    if (!passcode.trim()) {
      el.applyResult.classList.remove("hidden");
      el.applyResult.textContent = "PR creation cancelled (passcode required).";
      return;
    }
  }

  el.approvePrBtn.disabled = true;
  el.rejectPrBtn.disabled = true;
  el.applyResult.classList.remove("hidden");
  el.applyResult.textContent = approved ? "Creating branch, committing, and opening PR..." : "Cancelling...";

  try {
    const res = await apiJson("/api/apply-edit", {
      method: "POST",
      body: JSON.stringify({
        proposal_id: state.activeProposalId,
        approved,
        passcode,
      }),
    });
    if (!approved) {
      el.applyResult.textContent = `Cancelled: ${res.message || "Repository left untouched."}`;
      state.activeProposalId = null;
    } else {
      el.applyResult.innerHTML =
        `PR #${escapeHtml(res.pr_number)} created on branch <code>${escapeHtml(res.branch)}</code>: ` +
        `<a href="${escapeHtml(res.pr_url)}" target="_blank" rel="noopener noreferrer">${escapeHtml(res.pr_url)}</a>`;
      state.activeProposalId = null;
    }
  } catch (err) {
    el.applyResult.textContent = `Apply error: ${err.message}`;
    el.approvePrBtn.disabled = false;
    el.rejectPrBtn.disabled = false;
  }
}

el.approvePrBtn.addEventListener("click", () => submitApproval(true));
el.rejectPrBtn.addEventListener("click", () => submitApproval(false));

// Initialize on load
checkHealth();
connectRepository(el.repoInput.value);
