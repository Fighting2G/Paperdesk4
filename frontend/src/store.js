import { reactive, computed } from "vue";

export const state = reactive({
  ready: false,
  connected: false,
  error: "",
  settings: {},
  library: [],
  collections: [],
  jobs: [],
  runs: [],
  run: null,
  searchJob: "",
  selected: [],
  paper: null,
  readerTab: "overview",
  readerBusy: false,
  chunks: [],
  conversations: [],
  collection: "",
  modal: null,
  pdf: null,
  toasts: [],
  jobDetails: {},
  search: {
    topic: "",
    keywords: "",
    year_from: "",
    year_to: "",
    excluded: "",
    limit: 20,
    sources: ["openalex", "arxiv"],
    sort: "relevance",
    ranking: "bm25",
    open_access_only: false,
    expand_search: true,
  },
  searchPreview: null,
});
export const active = (j) => ["queued", "running"].includes(j?.status);
export const runningCount = computed(() => state.jobs.filter(active).length);
export const statusLabels = {
  queued: "排队中",
  running: "进行中",
  completed: "已完成",
  failed: "失败",
  waiting_resource: "等待配置",
  interrupted: "已中断",
  cancelled: "已取消",
};
export const kindLabels = {
  search: "文献检索",
  ingest: "全文入库",
  question: "阅读问答",
  report: "调研报告",
};
export function date(v) {
  if (!v) return "";
  const d = new Date(typeof v === "number" ? v * 1000 : v);
  return Number.isNaN(+d)
    ? ""
    : d.toLocaleString("zh-CN", {
        month: "2-digit",
        day: "2-digit",
        hour: "2-digit",
        minute: "2-digit",
      });
}
export function safeUrl(v) {
  try {
    const u = new URL(v);
    return ["https:", "http:"].includes(u.protocol) ? u.href : "";
  } catch {
    return "";
  }
}
export function notify(message, type = "success") {
  const id = Date.now() + Math.random();
  state.toasts.push({ id, message, type });
  setTimeout(() => {
    state.toasts = state.toasts.filter((t) => t.id !== id);
  }, 6500);
}
export function remember(key, value) {
  try {
    if (value == null) localStorage.removeItem(key);
    else localStorage.setItem(key, JSON.stringify(value));
  } catch {
    notify("浏览器无法保存草稿，请及时保存到文献库", "error");
  }
}
export function recall(key, fallback = null) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
}
export async function api(path, options = {}) {
  const opts = { ...options, headers: { ...options.headers } };
  if (opts.body && !(opts.body instanceof FormData)) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(opts.body);
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch {
    throw new Error("无法连接本地服务，请确认 Paperdesk 已启动");
  }
  if (!res.ok) {
    let body;
    try {
      body = await res.json();
    } catch {
      /* non-JSON server failure */
    }
    const detail = body?.detail;
    throw new Error(
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail
              .map((x) => `${x.loc?.slice(1).join(".") || ""} ${x.msg}`)
              .join("；")
          : `请求失败 (${res.status})`,
    );
  }
  return res.status === 204 ? null : res.json();
}
export async function guard(fn) {
  try {
    return await fn();
  } catch (e) {
    notify(e.message, "error");
    return null;
  }
}
export async function refreshLibrary() {
  state.library = await api("/api/favorites");
  if (state.paper)
    state.paper.saved = state.library.some((p) => p.id === state.paper.id);
}
export async function refreshJobs() {
  state.jobs = await api("/api/jobs");
}
export async function refreshRuns() {
  state.runs = await api("/api/runs");
}
export async function refreshCollections() {
  state.collections = await api("/api/collections");
}
let paperVersion = 0;
export async function openPaper(id, tab = "overview") {
  const version = ++paperVersion;
  state.readerBusy = true;
  state.readerTab = tab;
  try {
    const [paper, chunks, conversations] = await Promise.all([
      api("/api/papers/" + id),
      api("/api/papers/" + id + "/chunks"),
      api("/api/papers/" + id + "/conversations"),
    ]);
    if (version !== paperVersion) return;
    state.paper = paper;
    state.chunks = chunks;
    state.conversations = conversations;
  } finally {
    if (version === paperVersion) state.readerBusy = false;
  }
}
export function closePaper() {
  paperVersion++;
  state.paper = null;
  state.readerBusy = false;
}
export function isPdf(paper) {
  return Boolean(paper?.document?.filename?.toLowerCase().endsWith(".pdf"));
}
export function openPdf(paper, page = null) {
  if (!isPdf(paper)) {
    notify("请先为这篇文献导入 PDF 全文", "error");
    return;
  }
  state.pdf = { paper, page, id: Date.now() + Math.random() };
}
export async function openEvidencePdf(evidence) {
  const paper = await api("/api/papers/" + evidence.paper_id);
  openPdf(paper, evidence.page || 1);
}
export function isSaved(p) {
  return state.library.some((x) => x.id === p.id);
}
export async function toggleFavorite(p) {
  await api("/api/favorites/" + p.id, {
    method: isSaved(p) ? "DELETE" : "POST",
  });
  await refreshLibrary();
}
export function toggleSelect(id) {
  state.selected = state.selected.includes(id)
    ? state.selected.filter((x) => x !== id)
    : [...state.selected, id];
}
export async function bulk(changes) {
  await api("/api/tools/bulk", {
    method: "POST",
    body: { paper_ids: state.selected, ...changes },
  });
  await refreshLibrary();
  if (state.paper) await openPaper(state.paper.id, state.readerTab);
  notify("已更新所选文献");
}
export function exportUrl(format) {
  const ids = state.selected.length
    ? "?ids=" + encodeURIComponent(state.selected.join(","))
    : "";
  if (format === "csl") return "/api/tools/csl" + ids;
  if (format === "md") return "/api/tools/reading-list" + ids;
  return (
    "/api/export?format=" +
    format +
    (state.selected.length
      ? "&ids=" + encodeURIComponent(state.selected.join(","))
      : "")
  );
}
export async function openRun(id) {
  state.run = await api("/api/runs/" + id);
  remember("paperdesk-run", id);
  state.selected = [];
  if (state.run.request)
    Object.assign(state.search, state.run.request, {
      excluded: (state.run.request.excluded_terms || []).join(", "),
    });
}
export function searchPayload() {
  const s = state.search;
  return {
    topic: s.topic.trim(),
    keywords: s.keywords.trim(),
    year_from: s.year_from ? Number(s.year_from) : null,
    year_to: s.year_to ? Number(s.year_to) : null,
    excluded_terms: s.excluded
      .split(/[,，\n]/)
      .map((s) => s.trim())
      .filter(Boolean),
    limit: Number(s.limit),
    sources: [...s.sources],
    sort: s.sort,
    ranking: s.ranking,
    open_access_only: s.open_access_only,
    expand_search: s.expand_search,
  };
}
export async function submitSearch(preview = false) {
  if (preview) {
    state.searchPreview = await api("/api/search/preview", {
      method: "POST",
      body: searchPayload(),
    });
    return;
  }
  const j = await api("/api/jobs/search", {
    method: "POST",
    body: searchPayload(),
  });
  state.searchJob = j.id;
  state.selected = [];
  state.searchPreview = null;
  await trackJob(j);
}
const jobReads = new Map();
export async function readJob(id) {
  if (jobReads.has(id)) return jobReads.get(id);
  const pending = (async () => {
    const events = [...(state.jobDetails[id]?.events || [])];
    let after = events.at(-1)?.seq || 0;
    let data;
    do {
      data = await api("/api/jobs/" + id + "?after=" + after);
      events.push(...data.events);
      after = events.at(-1)?.seq || after;
    } while (data.events.length === 100);
    state.jobDetails[id] = { job: data.job, events };
    return data.job;
  })();
  jobReads.set(id, pending);
  try {
    return await pending;
  } finally {
    jobReads.delete(id);
  }
}
const watchers = new Map();
export async function trackJob(job) {
  state.jobs = [job, ...state.jobs.filter((x) => x.id !== job.id)];
  if (watchers.has(job.id)) return;
  const token = {};
  watchers.set(job.id, token);
  const poll = async () => {
    if (watchers.get(job.id) !== token) return;
    try {
      const j = await readJob(job.id);
      token.errors = 0;
      const index = state.jobs.findIndex((x) => x.id === j.id);
      if (index >= 0)
        state.jobs[index] = { ...j, result: undefined, checkpoint: undefined };
      if (active(j)) {
        token.timer = setTimeout(poll, 1600);
        return;
      }
      if (j.kind === "search" && j.result && state.searchJob === j.id) {
        await openRun(j.result.id);
        await refreshRuns();
      }
      if (j.kind === "ingest") {
        await refreshLibrary();
        if (state.paper?.id === j.payload.paper_id)
          await openPaper(state.paper.id, state.readerTab);
      }
      if (
        j.kind === "question" &&
        state.paper &&
        j.payload.paper_ids.includes(state.paper.id)
      )
        state.conversations = await api(
          "/api/papers/" + state.paper.id + "/conversations",
        );
      if (j.status === "completed") notify(kindLabels[j.kind] + "已完成");
      else if (j.error) notify(j.error, "error");
      watchers.delete(job.id);
    } catch (e) {
      token.errors = (token.errors || 0) + 1;
      if (token.errors === 1) notify(e.message + "，正在重试", "error");
      token.timer = setTimeout(poll, Math.min(15000, 2000 * token.errors));
    }
  };
  await poll();
}
export async function jobAction(id, action) {
  const j = await api(`/api/jobs/${id}/${action}`, { method: "POST" });
  if (action === "cancel") {
    await readJob(id);
    await refreshJobs();
  } else {
    if (j.kind === "search") state.searchJob = j.id;
    await trackJob(j);
  }
  return j;
}
export async function locateEvidence(e, router) {
  await router.push("/library");
  state.collection = "";
  await openPaper(e.paper_id, "fulltext");
  state.highlight = e.id;
}
export async function init() {
  const results = await Promise.allSettled([
    refreshLibrary(),
    refreshCollections(),
    refreshJobs(),
    refreshRuns(),
    api("/api/settings").then((s) => {
      state.settings = s;
    }),
  ]);
  const failed = results.find((x) => x.status === "rejected");
  state.connected = !failed;
  state.error = failed?.reason.message || "";
  state.ready = true;
  if (failed) notify(state.error, "error");
  const runId = recall("paperdesk-run");
  if (runId && state.runs.some((r) => r.id === runId))
    await guard(() => openRun(runId));
  for (const job of state.jobs.filter(active)) {
    if (job.kind === "search" && !state.searchJob) state.searchJob = job.id;
    trackJob(job);
  }
}
export function stopPolling() {
  for (const t of watchers.values()) clearTimeout(t.timer);
  watchers.clear();
}
