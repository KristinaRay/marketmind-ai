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
const formError = document.querySelector("#form-error");
const status = document.querySelector("#status");
const banner = document.querySelector("#banner");
const feed = document.querySelector("#feed");
const HISTORY_VISIBLE = 10;
const FEED_VISIBLE = 10;
const RESEARCH_ROSTER_AGENTS = new Set([
  "market-research",
  "competitor-intel",
  "customer-intel",
]);
const historyList = document.querySelector("#history-list");
const historyMore = document.querySelector("#history-more");
const historyMoreList = document.querySelector("#history-more-list");
const historyEmpty = document.querySelector("#history-empty");

let source = null;
let busy = false;
let activeRunId = null;
let historyRuns = [];
const agentTimings = {};
const agentUsage = {};

function label(agent) {
  return LABELS[agent] || agent;
}

function setStatus(text) {
  status.textContent = text;
}

function applyRunStatus(data) {
  const kind = data.execution || execution.value;
  if (data.error) {
    showBanner(kind, data.error);
    setStatus("");
    return;
  }
  if (data.status === "complete" || data.status === "partial" || data.status === "failed") {
    showBanner(kind, `Run ${data.status}.`);
    setStatus("");
    return;
  }
  showBanner(kind);
  if (data.status) setStatus(`Run ${data.status}.`);
}

function formatAgentDuration(durationMs) {
  const ms = Number(durationMs) || 0;
  if (ms < 1) return "";
  if (ms < 1000) return `${ms} ms`;
  const seconds = ms / 1000;
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  return `${minutes}m ${Math.round(remainder)}s`;
}

function formatAgentTokens(usage) {
  const tokensIn = Math.max(0, Number(usage?.input_tokens) || 0);
  const tokensOut = Math.max(0, Number(usage?.output_tokens) || 0);
  if (tokensIn < 1 && tokensOut < 1) return "";
  const compact = (count) => {
    if (count >= 1_000_000) return `${(count / 1_000_000).toFixed(1)}M`;
    if (count >= 1000) return `${(count / 1000).toFixed(1)}k`;
    return String(count);
  };
  return `${compact(tokensIn)} in · ${compact(tokensOut)} out`;
}

function agentStateLabel(state, usage, durationMs) {
  const base = STATE_TEXT[state] || state;
  if (state !== "done" && state !== "failed" && state !== "skipped") {
    return base;
  }
  const parts = [];
  const tokens = formatAgentTokens(usage);
  const timing = formatAgentDuration(durationMs);
  if (tokens) parts.push(tokens);
  if (timing) parts.push(timing);
  if (parts.length) return parts.join(" · ");
  return base;
}

function renderResearchRosterState(parent, state, usage, durationMs) {
  parent.replaceChildren();
  parent.className = "state state-stacked";
  const primary = document.createElement("span");
  primary.className = "state-primary";
  const secondary = document.createElement("span");
  secondary.className = "state-secondary";
  const tokens = formatAgentTokens(usage);
  const timing = formatAgentDuration(durationMs);
  if (
    (state === "done" || state === "failed" || state === "skipped") &&
    (tokens || timing)
  ) {
    primary.textContent = tokens || STATE_TEXT[state] || state;
    secondary.textContent = timing || "\u00a0";
  } else {
    primary.textContent = STATE_TEXT[state] || state;
    secondary.textContent = "\u00a0";
  }
  parent.append(primary, secondary);
}

function setState(agent, state, payload) {
  const node = document.querySelector(`[data-agent="${agent}"]`);
  if (!node) return;
  node.dataset.state = state;
  if (state === "running") {
    delete agentTimings[agent];
    delete agentUsage[agent];
  } else if (payload && typeof payload === "object") {
    if (payload.duration_ms !== undefined) {
      agentTimings[agent] = Number(payload.duration_ms) || 0;
    }
    agentUsage[agent] = {
      input_tokens: Number(payload.input_tokens) || 0,
      output_tokens: Number(payload.output_tokens) || 0,
    };
  }
  const text = node.querySelector(".state");
  if (!text) return;
  const usage = agentUsage[agent];
  const durationMs = agentTimings[agent];
  if (RESEARCH_ROSTER_AGENTS.has(agent)) {
    renderResearchRosterState(text, state, usage, durationMs);
    return;
  }
  text.className = "state";
  text.textContent = agentStateLabel(state, usage, durationMs);
}

function toolLogLine(payload) {
  const tool = String(payload?.tool || "tool").trim();
  let detail = String(payload?.detail || "").trim();
  if (detail.length > 96) detail = `${detail.slice(0, 93)}…`;
  return detail ? `${tool} ${detail}` : tool;
}

function resetAgentStateNode(node) {
  node.dataset.state = "idle";
  const text = node.querySelector(".state");
  if (!text) return;
  const agent = node.dataset.agent || "";
  if (RESEARCH_ROSTER_AGENTS.has(agent)) {
    renderResearchRosterState(text, "idle", undefined, undefined);
    return;
  }
  text.className = "state";
  text.textContent = STATE_TEXT.idle;
}

function resetDesk() {
  Object.keys(agentTimings).forEach((key) => delete agentTimings[key]);
  Object.keys(agentUsage).forEach((key) => delete agentUsage[key]);
  document.querySelectorAll(".agent").forEach(resetAgentStateNode);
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
  document.querySelector("#grounding-note").textContent = "";
}

function bannerLabel(kind) {
  if (kind === "demo") return "Demo evidence. These cards are fixtures for the walkthrough.";
  if (kind === "live") return "Live run.";
  return "";
}

function showBanner(kind, detail) {
  const label = bannerLabel(kind);
  const extra = (detail || "").replace(/\s+/g, " ").trim();
  const text = label && extra ? `${label} ${extra}` : label || extra;
  banner.hidden = !text;
  banner.textContent = text;
}

function logLine(agent, text) {
  const item = document.createElement("li");
  const who = document.createElement("span");
  who.textContent = label(agent);
  const msg = document.createElement("span");
  msg.textContent = text;
  item.append(who, msg);
  feed.prepend(item);
  while (feed.children.length > FEED_VISIBLE) feed.lastChild.remove();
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

const REF_COLLAPSE_AT = 3;
const KIND_LABELS = { market: "Market", competitor: "Competitor", customer: "Customer" };

function evidenceIndex(rows) {
  const byId = {};
  (rows || []).forEach((row) => {
    if (row && row.id) byId[row.id] = row;
  });
  return byId;
}

function buildCitationIndex(rows, reportIndex) {
  if (reportIndex && typeof reportIndex === "object") return reportIndex;
  const index = {};
  (rows || []).forEach((row, pos) => {
    if (row && row.id) index[row.id] = pos + 1;
  });
  return index;
}

function domainFromUrl(url) {
  try {
    const host = new URL(url).hostname || "";
    return host.replace(/^www\./i, "");
  } catch {
    return "";
  }
}

function citationTitle(item, limit = 80) {
  if (!item || !item.title) return "";
  const title = String(item.title).replace(/\s+/g, " ").trim();
  if (!title) return "";
  return title.length > limit ? `${title.slice(0, limit - 1)}…` : title;
}

function citationMetaLine(item) {
  if (!item) return "";
  const parts = [];
  const domain = domainFromUrl(item.url || "");
  if (domain) parts.push(domain);
  const kind = item.kind ? KIND_LABELS[item.kind] || String(item.kind).charAt(0).toUpperCase() + String(item.kind).slice(1) : "";
  if (kind) parts.push(kind);
  return parts.join(" · ");
}

function referenceAnchor(ref) {
  return `reference-${ref}`;
}

function sortedEvidenceIds(ids, citationIndex) {
  const refs = (ids || []).filter(Boolean);
  if (citationIndex) {
    refs.sort((a, b) => (citationIndex[a] || 1e9) - (citationIndex[b] || 1e9));
  }
  return refs;
}

function referenceItem(id, byId, citationIndex) {
  const item = (byId && byId[id]) || {};
  const ref = citationIndex[id] || 0;
  const entry = document.createElement("div");
  entry.className = "reference-entry";
  const line = document.createElement("p");
  if (ref) {
    const num = document.createElement("span");
    num.className = "field-label";
    num.textContent = `${ref}:`;
    line.append(num, document.createTextNode(" "));
  }
  const titleText = citationTitle(item) || id;
  if (ref) {
    const titleLink = document.createElement("a");
    titleLink.className = "reference-title";
    titleLink.href = `#${referenceAnchor(ref)}`;
    titleLink.textContent = titleText;
    line.append(titleLink);
  } else {
    const titleSpan = document.createElement("span");
    titleSpan.className = "reference-title";
    titleSpan.textContent = titleText;
    line.append(titleSpan);
  }
  entry.append(line);
  const metaLine = citationMetaLine(item);
  const url = typeof item.url === "string" ? item.url : "";
  const metaNode = document.createElement("p");
  metaNode.className = "note reference-meta";
  const metaBits = [];
  if (metaLine) metaBits.push(metaLine);
  if (/^https?:\/\//i.test(url)) {
    const open = document.createElement("a");
    open.className = "reference-open";
    open.href = url;
    open.rel = "noopener noreferrer";
    open.target = "_blank";
    open.textContent = "Open";
    metaBits.push(open);
  }
  if (metaBits.length) {
    metaBits.forEach((bit, index) => {
      if (index) metaNode.append(document.createTextNode(" · "));
      if (typeof bit === "string") metaNode.append(document.createTextNode(bit));
      else metaNode.append(bit);
    });
    entry.append(metaNode);
  }
  return entry;
}

function referencesList(ids, byId, citationIndex) {
  const list = document.createElement("div");
  list.className = "references-list";
  sortedEvidenceIds(ids, citationIndex).forEach((id) => {
    list.append(referenceItem(id, byId, citationIndex));
  });
  return list;
}

function meta(ids, byId, citationIndex) {
  const refs = sortedEvidenceIds(ids, citationIndex);
  if (!refs.length) return document.createDocumentFragment();
  const wrap = document.createElement("div");
  wrap.className = "labeled-section references";
  const list = referencesList(ids, byId, citationIndex);
  if (refs.length > REF_COLLAPSE_AT) {
    const details = document.createElement("details");
    details.className = "references-collapse";
    const summary = document.createElement("summary");
    summary.className = "references-summary field-label section-label";
    summary.textContent = `References (${refs.length})`;
    details.append(summary, list);
    wrap.append(details);
  } else {
    const heading = document.createElement("p");
    const headingLabel = document.createElement("span");
    headingLabel.className = "field-label";
    headingLabel.textContent = "References:";
    heading.append(headingLabel);
    wrap.append(heading, list);
  }
  return wrap;
}

function renderOverview(rows, byId, citationIndex) {
  const root = document.querySelector("#overview");
  addCards(root, rows, (row) => {
    const card = document.createElement("article");
    card.className = "card";
    appendLabeledField(card, "Finding", row.claim);
    appendUnverifiedNote(card, row);
    card.append(meta(row.evidence_ids, byId, citationIndex));
    root.append(card);
  });
}

const COMPETITOR_FIELDS = [
  ["positioning", "Positioning"],
  ["pricing", "Pricing"],
  ["weakness", "Weakness"],
];
const UNVERIFIED_FIELD_NOTE = "Not tied to a collected source.";

function appendUnverifiedNote(parent, row) {
  if (!row || !row.unverified) return;
  const line = document.createElement("p");
  line.className = "note card-unverified";
  line.textContent = UNVERIFIED_FIELD_NOTE;
  parent.append(line);
}

function appendLabeledField(parent, label, value, { note = false } = {}) {
  const text = String(value || "").trim();
  if (!text) return;
  const line = document.createElement("p");
  if (note) line.className = "note";
  const name = document.createElement("span");
  name.className = "field-label";
  name.textContent = `${label}:`;
  line.append(name, document.createTextNode(` ${text}`));
  parent.append(line);
}

function appendCompetitorField(parent, label, value) {
  const text = String(value || "").trim();
  if (!text) return;
  appendLabeledField(parent, label, text);
}

function appendLabeledList(parent, label, items, { ordered = false, empty = "" } = {}) {
  const section = document.createElement("div");
  section.className = "labeled-section";
  const heading = document.createElement("p");
  heading.className = "field-label section-label";
  heading.textContent = label;
  section.append(heading);
  const listItems = Array.isArray(items) ? items : [];
  if (!listItems.length) {
    const none = document.createElement("p");
    none.textContent = empty;
    section.append(none);
  } else {
    const list = document.createElement(ordered ? "ol" : "ul");
    listItems.forEach((item) => {
      const row = document.createElement("li");
      row.textContent = item;
      list.append(row);
    });
    section.append(list);
  }
  parent.append(section);
}

function renderCompetitors(rows, byId, citationIndex) {
  const root = document.querySelector("#competitors");
  addCards(root, rows, (row) => {
    const card = document.createElement("article");
    card.className = "card";
    const title = document.createElement("h3");
    title.textContent = row.name;
    card.append(title);
    COMPETITOR_FIELDS.forEach(([key, label]) => appendCompetitorField(card, label, row[key]));
    appendUnverifiedNote(card, row);
    card.append(meta(row.evidence_ids, byId, citationIndex));
    root.append(card);
  });
}

function renderPains(rows, byId, citationIndex) {
  const root = document.querySelector("#pains");
  addCards(root, rows, (row) => {
    const card = document.createElement("article");
    card.className = "card";
    appendLabeledField(card, "Pain point", row.summary);
    appendUnverifiedNote(card, row);
    card.append(meta(row.evidence_ids, byId, citationIndex));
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

function renderOpportunities(rows, note, byId, citationIndex) {
  const root = document.querySelector("#opportunities");
  document.querySelector("#opportunity-note").textContent = note || "";
  addCards(root, rows, (row) => {
    const card = document.createElement("article");
    card.className = "card";
    const title = document.createElement("h3");
    title.textContent = row.title;
    card.append(title);
    appendLabeledField(card, "Segment", row.segment);
    appendLabeledField(card, "Summary", row.summary);
    appendLabeledField(card, "Evidence breadth", breadthText(row), { note: true });
    appendUnverifiedNote(card, row);
    card.append(meta(row.evidence_ids, byId, citationIndex));
    root.append(card);
  });
}

function renderStrategy(strategy, byId, citationIndex, strategyNote) {
  const root = document.querySelector("#strategy");
  root.replaceChildren();
  if (!strategy) {
    const empty = document.createElement("p");
    empty.className = "empty";
    const note = String(strategyNote || "").trim();
    if (note) {
      empty.classList.add("note");
      empty.textContent = note;
    } else {
      empty.textContent = "No grounded strategy.";
    }
    root.append(empty);
    return;
  }
  const product = document.createElement("h3");
  product.textContent = strategy.product;
  root.append(product);
  appendLabeledField(root, "Target customers", strategy.customers);
  appendLabeledList(root, "MVP", strategy.mvp, {
    ordered: true,
    empty: "No grounded MVP steps.",
  });
  appendLabeledList(root, "Challenges", strategy.challenges, {
    ordered: false,
    empty: "No grounded challenges.",
  });
  appendUnverifiedNote(root, strategy);
  root.append(meta(strategy.evidence_ids, byId, citationIndex));
}

function renderEvidence(rows, citationIndex) {
  const root = document.querySelector("#evidence");
  const index = buildCitationIndex(rows, citationIndex);
  addCards(root, rows, (row) => {
    const card = document.createElement("article");
    card.className = "evidence reference-card";
    const ref = row && row.id ? index[row.id] : 0;
    if (ref) card.id = referenceAnchor(ref);
    const titleLine = document.createElement("p");
    if (ref) {
      const num = document.createElement("span");
      num.className = "field-label";
      num.textContent = `${ref}:`;
      titleLine.append(num, document.createTextNode(" "));
    }
    const titleSpan = document.createElement("span");
    titleSpan.className = "reference-title";
    titleSpan.textContent = citationTitle(row, 120) || (row && row.title) || "";
    titleLine.append(titleSpan);
    const metaNode = document.createElement("p");
    metaNode.className = "note reference-meta";
    const metaLine = citationMetaLine(row);
    const source = row && row.source ? String(row.source) : "";
    metaNode.textContent = metaLine && source ? `${metaLine} · ${source}` : metaLine || source;
    const snippet = document.createElement("p");
    snippet.textContent = (row && row.snippet) || "";
    const url = document.createElement("p");
    setUrl(url, row.url);
    card.append(titleLine, metaNode, snippet, url);
    root.append(card);
  });
}

function renderCaveats(rows, groundingNote, withheldNote) {
  const root = document.querySelector("#caveats");
  document.querySelector("#grounding-note").textContent = groundingNote || "";
  root.replaceChildren();
  const withheld = String(withheldNote || "").trim();
  if (withheld) {
    const lead = document.createElement("p");
    lead.className = "note caveat-withheld";
    lead.textContent = withheld;
    root.append(lead);
  }
  const notes = (rows || []).filter((note) => String(note || "").trim() && note !== withheld);
  if (!notes.length) {
    if (!withheld) {
      const empty = document.createElement("p");
      empty.className = "empty";
      empty.textContent = "None.";
      root.append(empty);
    }
    return;
  }
  const list = document.createElement("ul");
  notes.forEach((note) => {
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
    line.textContent = `Model calls ${usage.llm_calls}. Tokens in ${usage.input_tokens}, out ${usage.output_tokens}. Cost ${usage.cost_usd}. LangSmith ${usage.langsmith}. Run time ${usage.latency_ms} ms.`;
  }
  root.append(line);
}

function apply(event, { rosterOnly = false } = {}) {
  if (event.kind === "agent_start") {
    setState(event.agent, "running");
  }
  if (!rosterOnly && event.kind === "tool_use") {
    logLine(event.agent, toolLogLine(event.payload || {}));
  }
  if (event.kind === "agent_end") {
    const payload = event.payload || {};
    const state = payload.skipped ? "skipped" : payload.ok ? "done" : "failed";
    setState(event.agent, state, payload);
    if (!rosterOnly) {
      const tail = payload.skipped ? "Skipped" : payload.ok ? "Finished" : "Stopped";
      logLine(event.agent, tail);
    }
  }
  if (
    !rosterOnly &&
    event.kind === "plan" &&
    event.payload &&
    event.payload.steps &&
    event.payload.steps[0]
  ) {
    logLine("orchestrator", event.payload.steps[0]);
  }
  if (!rosterOnly && event.kind === "evidence" && event.payload) {
    const filed = (event.payload.title || "").replace(/\s+/g, " ").trim() || event.payload.id || "a source";
    const who = event.agent || "evidence";
    logLine(who, `Filed ${filed}`);
  }
  if (!rosterOnly && event.kind === "done") applyRunStatus(event.payload);
}

function formatHistoryTime(iso) {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return String(iso).slice(0, 16).replace("T", " ");
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
  });
}

function historySubtitle(run) {
  if (run.mode === "discover") return "Discover opportunities";
  const text = String(run.idea || "").trim();
  if (!text) return "Evaluate an idea";
  return text.length > 72 ? `${text.slice(0, 69)}…` : text;
}

function historyMeta(run) {
  const execLabel = run.execution === "demo" ? "Demo" : "Live";
  const when = formatHistoryTime(run.created_at);
  return [execLabel, run.status || "unknown", when].filter(Boolean).join(" · ");
}

function appendHistoryItem(parent, run) {
  const item = document.createElement("li");
  item.className = "history-item";
  if (run.id === activeRunId) item.classList.add("active");
  const button = document.createElement("button");
  button.type = "button";
  button.className = "history-button";
  button.dataset.runId = run.id;
  const title = document.createElement("span");
  title.className = "history-title";
  title.textContent = `${run.market} · ${run.industry}`;
  const subtitle = document.createElement("span");
  subtitle.className = "history-subtitle";
  subtitle.textContent = historySubtitle(run);
  const meta = document.createElement("span");
  meta.className = "history-meta";
  meta.textContent = historyMeta(run);
  button.append(title, subtitle, meta);
  button.addEventListener("click", () => {
    openRunFromHistory(run.id, run.status);
  });
  item.append(button);
  parent.append(item);
}

function renderHistoryList() {
  if (!historyList || !historyEmpty) return;
  historyList.replaceChildren();
  if (historyMoreList) historyMoreList.replaceChildren();
  if (!historyRuns.length) {
    historyEmpty.hidden = false;
    historyList.hidden = true;
    if (historyMore) historyMore.hidden = true;
    return;
  }
  historyEmpty.hidden = true;
  historyList.hidden = false;
  const visible = historyRuns.slice(0, HISTORY_VISIBLE);
  const rest = historyRuns.slice(HISTORY_VISIBLE);
  visible.forEach((run) => appendHistoryItem(historyList, run));
  if (historyMore && historyMoreList) {
    if (rest.length) {
      historyMore.hidden = false;
      const summary = historyMore.querySelector("summary");
      if (summary) summary.textContent = "More";
      historyMore.open = rest.some((run) => run.id === activeRunId);
      rest.forEach((run) => appendHistoryItem(historyMoreList, run));
    } else {
      historyMore.hidden = true;
      historyMore.open = false;
    }
  }
}

async function loadHistory() {
  if (!historyList) return;
  try {
    const response = await fetch("/api/runs?limit=40");
    if (!response.ok) return;
    const body = await response.json();
    historyRuns = body.runs || [];
    renderHistoryList();
  } catch (_error) {
    /* ignore — API may be down during first paint */
  }
}

async function replayRun(id) {
  const response = await fetch(`/api/runs/${id}/events/list`);
  if (!response.ok) return;
  const body = await response.json();
  (body.events || []).forEach((event) => {
    apply(event);
  });
}

async function openRunFromHistory(id, status) {
  if (source) {
    source.close();
    source = null;
  }
  busy = false;
  runButton.disabled = false;
  activeRunId = id;
  renderHistoryList();
  resetDesk();
  try {
    if (status === "running") {
      const run = historyRuns.find((row) => row.id === id);
      busy = true;
      runButton.disabled = true;
      showBanner(run?.execution || execution.value);
      setStatus("The team is working.");
      watch(id);
      return;
    }
    await replayRun(id);
    await loadRun(id);
  } catch (_error) {
    setStatus("Could not open that run.");
  }
}

async function replayAgentRoster(id) {
  const response = await fetch(`/api/runs/${id}/events/list`);
  if (!response.ok) return;
  const body = await response.json();
  Object.keys(agentTimings).forEach((key) => delete agentTimings[key]);
  document.querySelectorAll(".agent").forEach(resetAgentStateNode);
  (body.events || []).forEach((event) => {
    if (event.kind === "agent_start" || event.kind === "agent_end") {
      apply(event, { rosterOnly: true });
    }
  });
}

async function loadRun(id) {
  activeRunId = id;
  renderHistoryList();
  const response = await fetch(`/api/runs/${id}`);
  if (!response.ok) {
    setStatus("The run could not be read.");
    return;
  }
  const data = await response.json();
  const report = data.report;
  applyRunStatus(data);
  const evidenceRows = (report && report.evidence) || data.evidence || [];
  const citationIndex = buildCitationIndex(evidenceRows, report && report.citation_index);
  if (!report) {
    renderEvidence(evidenceRows, citationIndex);
    renderUsage(data.usage);
    return;
  }
  const byId = evidenceIndex(evidenceRows);
  renderOverview(report.overview, byId, citationIndex);
  renderCompetitors(report.competitors, byId, citationIndex);
  renderPains(report.pain_points, byId, citationIndex);
  renderOpportunities(report.opportunities, report.opportunity_note, byId, citationIndex);
  renderStrategy(report.strategy, byId, citationIndex, report.strategy_note);
  renderEvidence(evidenceRows, citationIndex);
  renderCaveats(report.caveats, report.grounding_note, report.withheld_note);
  renderUsage(data.usage || report.usage);
  await replayAgentRoster(id);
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
      loadHistory();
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
  activeRunId = data.id;
  renderHistoryList();
  loadHistory();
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

mode.dispatchEvent(new Event("change"));
document.querySelectorAll(".agent").forEach(resetAgentStateNode);
loadHistory();
