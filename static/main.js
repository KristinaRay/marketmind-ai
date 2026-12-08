const DEFAULT_BRIEF = {
  market: "UAE",
  industry: "cloud AI infrastructure",
  idea: "Nebius competitors in the UAE",
  mode: "idea",
  execution: "live",
};

const LABELS = {
  orchestrator: "Orchestrator",
  "market-research": "Market research",
  "competitor-intel": "Competitor intelligence",
  "customer-intel": "Customer intelligence",
  "opportunity-analyst": "Opportunity analyst",
  "strategy-director": "Strategy director",
  market: "Market research",
  competitor: "Competitor intelligence",
  customer: "Customer intelligence",
};

const STATE_TEXT = {
  idle: "Idle",
  running: "Working",
  done: "Done",
  failed: "Stopped",
  skipped: "Skipped",
};

const brief = document.querySelector("#brief");
const market = document.querySelector("#market");
const industry = document.querySelector("#industry");
const idea = document.querySelector("#idea");
const mode = document.querySelector("#mode");
const execution = document.querySelector("#execution");
const runButton = document.querySelector("#run");
const sample = document.querySelector("#sample");
const formError = document.querySelector("#form-error");
const status = document.querySelector("#status");
const banner = document.querySelector("#banner");
const feed = document.querySelector("#feed");

let source = null;
let busy = false;

function label(agent) {
  return LABELS[agent] || agent;
}

function setStatus(text) {
  status.textContent = text;
}

function applyRunStatus(data) {
  if (data.error) {
    setStatus(data.error);
    return;
  }
  if (data.status === "complete") {
    setStatus("");
    return;
  }
  setStatus(`Run ${data.status}.`);
}

function setState(agent, state) {
  const node = document.querySelector(`[data-agent="${agent}"]`);
  if (!node) return;
  node.dataset.state = state;
  const text = node.querySelector(".state");
  if (text) text.textContent = STATE_TEXT[state] || state;
}

function resetDesk() {
  document.querySelectorAll(".agent").forEach((node) => setState(node.dataset.agent, "idle"));
  feed.replaceChildren();
  ["overview", "competitors", "pains", "opportunities", "strategy", "evidence", "caveats", "usage"].forEach((id) => {
    const node = document.querySelector(`#${id}`);
    node.replaceChildren();
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "Waiting for the team.";
    node.append(empty);
  });
  document.querySelector("#opportunity-note").textContent = "";
}

function showBanner(kind) {
  banner.hidden = false;
  banner.textContent = kind === "demo"
    ? "Demo evidence. These cards are fixtures for the walkthrough."
    : "Live run. Figures that were not on the collected pages were withheld.";
}

function logLine(agent, text) {
  const item = document.createElement("li");
  const who = document.createElement("span");
  who.textContent = label(agent);
  const msg = document.createElement("span");
  msg.textContent = text;
  item.append(who, msg);
  feed.prepend(item);
  while (feed.children.length > 8) feed.lastChild.remove();
}

function formatError(body) {
  if (!body) return "The request failed.";
  if (typeof body.detail === "string") return body.detail;
  if (Array.isArray(body.detail)) {
    return body.detail.map((item) => item.msg || "Check the briefing.").join(" ");
  }
  return "Check the briefing.";
}

function setUrl(parent, url) {
  parent.replaceChildren();
  if (typeof url === "string" && /^https?:\/\//i.test(url)) {
    const link = document.createElement("a");
    link.href = url;
    link.rel = "noopener noreferrer";
    link.target = "_blank";
    link.textContent = url;
    parent.append(link);
    return;
  }
  parent.textContent = url || "";
}

function addCards(root, rows, draw) {
  root.replaceChildren();
  if (!rows || !rows.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "Nothing cited yet.";
    root.append(empty);
    return;
  }
  rows.forEach(draw);
}

function evidenceIndex(rows) {
  const byId = {};
  (rows || []).forEach((row) => {
    if (row && row.id) byId[row.id] = row;
  });
  return byId;
}

function citeName(id, byId) {
  const item = byId[id];
  const title = item && item.title ? String(item.title).replace(/\s+/g, " ").trim() : "";
  if (title) {
    const shortTitle = title.length > 72 ? `${title.slice(0, 69)}…` : title;
    return `${id}: ${shortTitle}`;
  }
  return id;
}

function citeLink(id, byId) {
  const item = (byId && byId[id]) || {};
  const url = typeof item.url === "string" ? item.url : "";
  const name = citeName(id, byId);
  if (/^https?:\/\//i.test(url)) {
    const link = document.createElement("a");
    link.href = url;
    link.rel = "noopener noreferrer";
    link.target = "_blank";
    link.textContent = name;
    return link;
  }
  const text = document.createElement("span");
  text.textContent = name;
  return text;
}

function meta(ids, byId) {
  const node = document.createElement("p");
  node.className = "meta";
  (ids || []).forEach((id, index) => {
    if (index) node.append(" · ");
    node.append(citeLink(id, byId));
  });
  return node;
}

function renderOverview(rows, byId) {
  const root = document.querySelector("#overview");
  addCards(root, rows, (row) => {
    const card = document.createElement("article");
    card.className = "card";
    const text = document.createElement("p");
    text.textContent = row.claim;
    card.append(text, meta(row.evidence_ids, byId));
    root.append(card);
  });
}

function renderCompetitors(rows, byId) {
  const root = document.querySelector("#competitors");
  addCards(root, rows, (row) => {
    const card = document.createElement("article");
    card.className = "card";
    const title = document.createElement("h3");
    title.textContent = row.name;
    card.append(title);
    ["positioning", "pricing", "weakness"].forEach((key) => {
      if (!row[key]) return;
      const line = document.createElement("p");
      line.textContent = row[key];
      card.append(line);
    });
    card.append(meta(row.evidence_ids, byId));
    root.append(card);
  });
}

function renderPains(rows, byId) {
  const root = document.querySelector("#pains");
  addCards(root, rows, (row) => {
    const card = document.createElement("article");
    card.className = "card";
    const text = document.createElement("p");
    text.textContent = row.summary;
    card.append(text, meta(row.evidence_ids, byId));
    root.append(card);
  });
}

function breadthText(row) {
  const domains = Number(row.domains) || 0;
  const pillars = Array.isArray(row.pillars)
    ? row.pillars.map((p) => String(p).charAt(0).toUpperCase() + String(p).slice(1)).join(", ")
    : "";
  if (!domains && !pillars) return "";
  const domainPart = domains ? `${domains} ${domains === 1 ? "domain" : "domains"}` : "";
  return [domainPart, pillars].filter(Boolean).join(" · ");
}

function renderOpportunities(rows, note, byId) {
  const root = document.querySelector("#opportunities");
  document.querySelector("#opportunity-note").textContent = note || "";
  addCards(root, rows, (row) => {
    const card = document.createElement("article");
    card.className = "card";
    const title = document.createElement("h3");
    title.textContent = row.title;
    const parts = [title];
    if (row.segment) {
      const segment = document.createElement("p");
      segment.textContent = row.segment;
      parts.push(segment);
    }
    if (row.summary) {
      const summary = document.createElement("p");
      summary.textContent = row.summary;
      parts.push(summary);
    }
    const breadth = breadthText(row);
    if (breadth) {
      const breadthNode = document.createElement("p");
      breadthNode.className = "note";
      breadthNode.textContent = breadth;
      parts.push(breadthNode);
    }
    parts.push(meta(row.evidence_ids, byId));
    card.append(...parts);
    root.append(card);
  });
}

function renderStrategy(strategy, byId) {
  const root = document.querySelector("#strategy");
  root.replaceChildren();
  if (!strategy) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "No grounded strategy.";
    root.append(empty);
    return;
  }
  const product = document.createElement("h3");
  product.textContent = strategy.product;
  const customers = document.createElement("p");
  customers.textContent = strategy.customers;
  root.append(product, customers);
  const steps = document.createElement("ol");
  (strategy.mvp || []).forEach((step) => {
    const item = document.createElement("li");
    item.textContent = step;
    steps.append(item);
  });
  if (!(strategy.mvp || []).length) {
    const none = document.createElement("p");
    none.textContent = "No grounded MVP steps.";
    root.append(none);
  } else {
    root.append(steps);
  }
  const challenges = document.createElement("ul");
  (strategy.challenges || []).forEach((note) => {
    const item = document.createElement("li");
    item.textContent = note;
    challenges.append(item);
  });
  root.append(challenges, meta(strategy.evidence_ids, byId));
}

function renderEvidence(rows) {
  const root = document.querySelector("#evidence");
  addCards(root, rows, (row) => {
    const card = document.createElement("article");
    card.className = "evidence";
    const id = document.createElement("p");
    id.className = "meta";
    id.textContent = [row.id, row.source].filter(Boolean).join(" · ");
    const title = document.createElement("h3");
    title.textContent = row.title || "";
    const snippet = document.createElement("p");
    snippet.textContent = row.snippet || "";
    const url = document.createElement("p");
    setUrl(url, row.url);
    card.append(id, title, snippet, url);
    root.append(card);
  });
}

function renderCaveats(rows) {
  const root = document.querySelector("#caveats");
  root.replaceChildren();
  if (!rows || !rows.length) {
    const empty = document.createElement("p");
    empty.className = "empty";
    empty.textContent = "None.";
    root.append(empty);
    return;
  }
  const list = document.createElement("ul");
  rows.forEach((note) => {
    const item = document.createElement("li");
    item.textContent = note;
    list.append(item);
  });
  root.append(list);
}

function renderUsage(usage) {
  const root = document.querySelector("#usage");
  root.replaceChildren();
  const line = document.createElement("p");
  if (!usage) {
    line.className = "empty";
    line.textContent = "No usage recorded.";
  } else {
    line.textContent = `Model calls ${usage.llm_calls}. Tokens in ${usage.input_tokens}, out ${usage.output_tokens}. Cost ${usage.cost_usd}. LangSmith ${usage.langsmith}. ${usage.latency_ms} ms.`;
  }
  root.append(line);
}

function apply(event) {
  if (event.kind === "agent_start") setState(event.agent, "running");
  if (event.kind === "agent_end") {
    const payload = event.payload || {};
    const state = payload.skipped ? "skipped" : payload.ok ? "done" : "failed";
    setState(event.agent, state);
    logLine(event.agent, payload.skipped ? "Skipped" : payload.ok ? "Finished" : "Stopped");
  }
  if (event.kind === "plan" && event.payload && event.payload.steps && event.payload.steps[0]) {
    logLine("orchestrator", event.payload.steps[0]);
  }
  if (event.kind === "evidence" && event.payload) {
    const filed = (event.payload.title || "").replace(/\s+/g, " ").trim() || event.payload.id || "a source";
    logLine(event.agent, `Filed ${filed}`);
  }
  if (event.kind === "done") applyRunStatus(event.payload);
}

async function loadRun(id) {
  const response = await fetch(`/api/runs/${id}`);
  if (!response.ok) {
    setStatus("The run could not be read.");
    return;
  }
  const data = await response.json();
  showBanner(data.execution);
  const report = data.report;
  applyRunStatus(data);
  if (!report) {
    renderEvidence(data.evidence || []);
    renderUsage(data.usage);
    return;
  }
  const byId = evidenceIndex(report.evidence || data.evidence || []);
  renderOverview(report.overview, byId);
  renderCompetitors(report.competitors, byId);
  renderPains(report.pain_points, byId);
  renderOpportunities(report.opportunities, report.opportunity_note, byId);
  renderStrategy(report.strategy, byId);
  renderEvidence(report.evidence || data.evidence || []);
  renderCaveats(report.caveats);
  renderUsage(data.usage || report.usage);
}

function watch(id) {
  if (source) source.close();
  source = new EventSource(`/api/runs/${id}/events`);
  source.onmessage = (event) => {
    const data = JSON.parse(event.data);
    apply(data);
    if (data.kind === "done") {
      source.close();
      busy = false;
      runButton.disabled = false;
      loadRun(id);
    }
  };
  source.onerror = () => {
    source.close();
    busy = false;
    runButton.disabled = false;
    loadRun(id);
  };
}

async function submitRun() {
  if (busy) return;
  formError.textContent = "";
  const payload = {
    market: market.value,
    industry: industry.value,
    idea: mode.value === "discover" ? null : idea.value,
    mode: mode.value,
    execution: execution.value,
  };
  busy = true;
  runButton.disabled = true;
  resetDesk();
  showBanner(payload.execution);
  setStatus("The team is working.");
  const response = await fetch("/api/runs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) {
    let body = null;
    try { body = await response.json(); } catch (_error) { body = null; }
    formError.textContent = formatError(body);
    setStatus("The briefing was not started.");
    busy = false;
    runButton.disabled = false;
    return;
  }
  const data = await response.json();
  watch(data.id);
}

mode.addEventListener("change", () => {
  const discover = mode.value === "discover";
  idea.disabled = discover;
  idea.placeholder = discover ? "Not used in discover mode" : DEFAULT_BRIEF.idea;
});

brief.addEventListener("submit", (event) => {
  event.preventDefault();
  submitRun();
});

sample.addEventListener("click", () => {
  market.value = DEFAULT_BRIEF.market;
  industry.value = DEFAULT_BRIEF.industry;
  mode.value = DEFAULT_BRIEF.mode;
  idea.disabled = DEFAULT_BRIEF.mode === "discover";
  idea.value = DEFAULT_BRIEF.idea;
  execution.value = DEFAULT_BRIEF.execution;
  submitRun();
});

mode.dispatchEvent(new Event("change"));
