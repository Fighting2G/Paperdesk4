<script setup>
import { ref, computed, watch, nextTick, onMounted, onUnmounted } from "vue";
import {
  state,
  api,
  guard,
  closePaper,
  toggleFavorite,
  isSaved,
  refreshLibrary,
  trackJob,
  active,
  notify,
  safeUrl,
  remember,
  recall,
  isPdf,
  openPdf,
} from "../store";
import Icon from "./Icon.vue";
import AnswerView from "./AnswerView.vue";
import Empty from "./Empty.vue";
const query = ref(""),
  question = ref(""),
  busy = ref(false),
  saving = ref(false),
  draft = ref({}),
  dirty = ref(false),
  draftReady = ref(false),
  chunkRoot = ref(),
  saveState = ref("");
const p = computed(() => state.paper);
const chunks = computed(() =>
  state.chunks.filter(
    (c) =>
      !query.value.trim() ||
      c.text.toLowerCase().includes(query.value.trim().toLowerCase()),
  ),
);
const asking = computed(
  () =>
    busy.value ||
    state.jobs.some(
      (j) =>
        j.kind === "question" &&
        active(j) &&
        j.payload?.paper_ids?.includes(p.value?.id),
    ),
);
const processing = computed(() =>
  state.jobs.some(
    (j) =>
      j.kind === "ingest" && active(j) && j.payload?.paper_id === p.value?.id,
  ),
);
watch(
  () => p.value?.id,
  () => {
    draftReady.value = false;
    query.value = "";
    question.value = "";
    saveState.value = "";
    const meta = p.value?.meta || {};
    const saved = recall("paperdesk-draft-" + p.value?.id);
    draft.value = saved || {
      notes: meta.notes || "",
      tags: (meta.tags || []).join(", "),
      reading_status: meta.reading_status || "unread",
      collection_id: meta.collection_id || "",
    };
    dirty.value = Boolean(saved);
    nextTick(() => {
      draftReady.value = true;
    });
  },
  { immediate: true },
);
watch(
  draft,
  (value) => {
    if (!draftReady.value || !p.value) return;
    dirty.value = true;
    saveState.value = "草稿已保存在当前浏览器";
    remember("paperdesk-draft-" + p.value.id, value);
  },
  { deep: true, flush: "sync" },
);
watch(
  () => p.value?.meta,
  (meta) => {
    if (!meta || dirty.value) return;
    draftReady.value = false;
    draft.value = {
      notes: meta.notes || "",
      tags: (meta.tags || []).join(", "),
      reading_status: meta.reading_status || "unread",
      collection_id: meta.collection_id || "",
    };
    draftReady.value = true;
  },
);
watch(
  () => [state.highlight, state.readerTab, state.paper?.id],
  async ([id, tab]) => {
    if (!id || tab !== "fulltext") return;
    query.value = "";
    await nextTick();
    const target = [
      ...(chunkRoot.value?.querySelectorAll("[data-chunk]") || []),
    ].find((x) => x.dataset.chunk === id);
    target?.scrollIntoView({ block: "center", behavior: "smooth" });
  },
  { flush: "post" },
);
async function saveNotes() {
  if (saving.value || !p.value) return;
  saving.value = true;
  const id = p.value.id,
    snapshot = JSON.stringify(draft.value);
  try {
    const data = JSON.parse(snapshot);
    const updated = await api("/api/papers/" + id + "/meta", {
      method: "PATCH",
      body: {
        ...data,
        tags: data.tags
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
      },
    });
    await refreshLibrary();
    if (p.value?.id === id && snapshot === JSON.stringify(draft.value)) {
      state.paper = updated;
      dirty.value = false;
      saveState.value = "已保存到文献库";
      remember("paperdesk-draft-" + id, null);
    }
    notify("阅读笔记已保存");
  } finally {
    saving.value = false;
  }
}
async function ask() {
  const id = p.value.id;
  busy.value = true;
  try {
    const job = await api("/api/jobs/question", {
      method: "POST",
      body: {
        question: question.value.trim(),
        paper_ids: [id],
        history: state.conversations
          .slice(-6)
          .map((a) => ({ question: a.question })),
      },
    });
    question.value = "";
    await trackJob(job);
  } finally {
    busy.value = false;
  }
}
async function documentAction(action) {
  const job = await api("/api/papers/" + p.value.id + "/" + action, {
    method: "POST",
  });
  await trackJob(job);
  notify("已提交全文处理任务");
}
function shortcut(e) {
  if (
    (e.ctrlKey || e.metaKey) &&
    e.key.toLowerCase() === "s" &&
    state.readerTab === "notes"
  ) {
    e.preventDefault();
    guard(saveNotes);
  }
}
onMounted(() => window.addEventListener("keydown", shortcut));
onUnmounted(() => window.removeEventListener("keydown", shortcut));
</script>
<template>
  <aside class="reader-panel" aria-label="文献阅读面板">
    <header class="reader-topline">
      <span><Icon name="PanelRight" :size="16" />阅读工作区</span
      ><button
        class="icon-button"
        aria-label="关闭阅读面板"
        @click="closePaper"
      >
        <Icon name="X" />
      </button>
    </header>
    <div v-if="state.readerBusy" class="loading">
      <Icon name="LoaderCircle" class="spin" />正在加载文献
    </div>
    <template v-else-if="p"
      ><div class="reader-heading">
        <div class="row-between">
          <span class="eyebrow"
            >{{ p.year || "PAPER" }} /
            {{ p.publication_type || p.sources?.[0] || "LOCAL" }}</span
          ><button
            :class="['icon-button bookmark', { saved: isSaved(p) }]"
            :aria-label="isSaved(p) ? '取消收藏当前文献' : '收藏当前文献'"
            @click="guard(() => toggleFavorite(p))"
          >
            <Icon name="Bookmark" />
          </button>
        </div>
        <h2>{{ p.title }}</h2>
        <p class="reader-authors">
          {{ p.authors?.join(", ") || "本地导入文献" }}
        </p>
        <div class="reader-links">
          <a
            v-if="safeUrl(p.url)"
            :href="safeUrl(p.url)"
            class="button small"
            target="_blank"
            rel="noopener noreferrer"
            ><Icon name="ExternalLink" :size="14" />来源</a
          ><button v-if="isPdf(p)" class="button small" @click="openPdf(p)">
            <Icon name="BookOpen" :size="14" />阅读 PDF</button
          ><a
            v-else-if="p.document"
            :href="'/api/papers/' + p.id + '/file'"
            class="button small"
            target="_blank"
            rel="noopener"
            ><Icon name="FileText" :size="14" />打开原文</a
          ><button
            v-else-if="p.pdf_url || p.arxiv_id"
            class="button small"
            :disabled="processing"
            @click="guard(() => documentAction('download'))"
          >
            <Icon
              :name="processing ? 'LoaderCircle' : 'Download'"
              :class="{ spin: processing }"
              :size="14"
            />获取全文</button
          ><button
            class="button small"
            @click="state.modal = { type: 'import', paper: p }"
          >
            <Icon name="Upload" :size="14" />{{
              p.document ? "替换全文" : "导入全文"
            }}
          </button>
        </div>
      </div>
      <nav class="reader-tabs" aria-label="文献详情">
        <button
          v-for="[tab, name, icon] in [
            ['overview', '概览', 'AlignLeft'],
            ['fulltext', '全文', 'FileText'],
            ['chat', '问答', 'MessagesSquare'],
            ['notes', '笔记', 'NotebookPen'],
          ]"
          :key="tab"
          :class="{ active: state.readerTab === tab }"
          @click="state.readerTab = tab"
        >
          <Icon :name="icon" :size="15" />{{ name
          }}<i v-if="tab === 'notes' && dirty"></i>
        </button>
      </nav>
      <div class="reader-scroll">
        <section v-if="state.readerTab === 'overview'" class="reader-overview">
          <div class="section-caption">
            <h3>论文摘要</h3>
          </div>
          <p class="abstract-text">
            {{
              p.abstract ||
              "这篇文献暂时没有摘要。你可以导入 PDF 或粘贴正文，继续阅读和问答。"
            }}
          </p>
          <div v-if="p.document" class="document-card">
            <Icon name="FileCheck2" :size="25" />
            <div>
              <strong>{{
                p.document.status === "image_only"
                  ? "PDF 原文已保存"
                  : "全文已准备好"
              }}</strong>
              <p>
                {{ p.document.pages }} 页 ·
                {{ p.document.chunk_count }} 个原文片段
              </p>
            </div>
            <button
              class="text-button"
              @click="
                p.document.status === 'image_only'
                  ? openPdf(p)
                  : (state.readerTab = 'fulltext')
              "
            >
              {{ p.document.status === "image_only" ? "阅读 PDF" : "开始阅读"
              }}<Icon name="ArrowRight" :size="15" />
            </button>
          </div>
          <p v-if="p.document?.warning" class="callout warning">
            {{ p.document.warning }}
          </p>
          <div class="section-caption">
            <h3>文献信息</h3>
          </div>
          <dl class="metadata">
            <dt>发表年份</dt>
            <dd>{{ p.year || "—" }}</dd>
            <dt>来源</dt>
            <dd>{{ p.venue || p.sources?.join(" / ") || "本地导入" }}</dd>
            <dt>DOI</dt>
            <dd>{{ p.doi || "—" }}</dd>
            <dt>arXiv ID</dt>
            <dd>{{ p.arxiv_id || "—" }}</dd>
            <dt>被引次数</dt>
            <dd>{{ p.citation_count ?? "—" }}</dd>
            <dt>获取方式</dt>
            <dd>{{ p.open_access ? "开放获取" : "以来源网站为准" }}</dd>
          </dl>
          <p v-if="p.reason" class="callout">{{ p.reason }}</p>
        </section>
        <section
          v-else-if="state.readerTab === 'fulltext'"
          ref="chunkRoot"
          class="fulltext-view"
        >
          <div class="row-between fulltext-toolbar">
            <div class="filter-input">
              <Icon name="Search" :size="15" /><input
                v-model="query"
                placeholder="查找原文片段"
                aria-label="查找原文片段"
              />
            </div>
            <button v-if="isPdf(p)" class="button small" @click="openPdf(p)">
              <Icon name="BookOpen" :size="14" />阅读 PDF
            </button>
            <button
              v-if="p.document"
              class="icon-button"
              :disabled="processing"
              title="重建全文索引"
              aria-label="重建全文索引"
              @click="guard(() => documentAction('reindex'))"
            >
              <Icon name="RefreshCw" :class="{ spin: processing }" :size="17" />
            </button>
          </div>
          <p v-if="p.document?.partial" class="callout warning">
            当前文档仅完成部分解析。原始文件仍可通过「打开原文」查看。
          </p>
          <p v-if="p.document?.warning" class="callout warning">
            {{ p.document.warning }}
          </p>
          <p v-if="state.chunks.length" class="muted small-text">
            {{
              query
                ? "匹配 " + chunks.length + " 个片段"
                : "保留原始页码 · " + state.chunks.length + " 个片段"
            }}
          </p>
          <article
            v-for="(c, i) in chunks"
            :key="c.id"
            :data-chunk="c.id"
            :class="['fulltext-chunk', { highlight: state.highlight === c.id }]"
          >
            <header>
              <span>{{ c.page ? "第 " + c.page + " 页" : "正文" }}</span><small
                >片段 {{ i + 1 }}</small
              ><button
                v-if="isPdf(p) && c.page"
                class="text-button"
                @click="openPdf(p, c.page)"
              >
                PDF 第 {{ c.page }} 页<Icon
                  name="ArrowUpRight"
                  :size="12"
                /></button
              ><a
                v-else-if="p.document && c.page"
                :href="'/api/papers/' + p.id + '/file#page=' + c.page"
                target="_blank"
                rel="noopener"
                class="text-button"
                >原文<Icon name="ArrowUpRight" :size="12"
              /></a>
            </header>
            <p>{{ c.text }}</p>
          </article>
          <Empty
            v-if="!chunks.length"
            icon="FileSearch"
            :title="
              query
                ? '没有匹配的正文片段'
                : p.document?.status === 'image_only'
                  ? '此 PDF 暂无可检索文字'
                  : '先为这篇文献准备全文'
            "
            :text="
              query
                ? '试试英文关键词或更短的词组。'
                : p.document?.status === 'image_only'
                  ? '可以阅读原始 PDF；需要全文问答时，请先进行 OCR 或补充正文。'
                  : '导入文本型 PDF 或粘贴正文，系统会保留可引用的片段。'
            "
            ><button
              v-if="!query"
              class="button"
              @click="state.modal = { type: 'import', paper: p }"
            >
              {{
                p.document?.status === "image_only" ? "补充正文" : "导入全文"
              }}
            </button></Empty
          >
        </section>
        <section v-else-if="state.readerTab === 'chat'" class="chat-view">
          <div class="chat-context">
            <Icon name="ShieldCheck" :size="17" /><span
              >根据{{
                state.chunks.length
                  ? "全文片段"
                  : p.abstract
                    ? "论文摘要"
                    : "当前资料"
              }}回答，引用可追溯</span
            >
          </div>
          <Empty
            v-if="!state.conversations.length"
            icon="MessagesSquare"
            title="带着问题读论文"
            text="询问研究方法、实验设置或评价指标，回答会附上原文证据。"
            ><div class="question-suggestions">
              <button
                v-for="q in [
                  '这篇论文使用了哪些评价指标？',
                  '这项研究的核心方法是什么？',
                  '实验结果与局限性是什么？',
                ]"
                :key="q"
                @click="question = q"
              >
                {{ q }}<Icon name="ArrowUpRight" :size="13" />
              </button></div></Empty
          ><AnswerView
            v-for="(a, i) in [...state.conversations].reverse()"
            :key="i"
            :answer="a"
          />
          <div v-if="asking" class="loading">
            <Icon name="LoaderCircle" class="spin" />正在检索证据并组织回答…
          </div>
        </section>
        <form
          v-else-if="state.readerTab === 'notes'"
          class="notes-form"
          @submit.prevent="guard(saveNotes)"
        >
          <div class="row-between">
            <h3>阅读笔记</h3>
            <span :class="['save-indicator', { dirty }]">{{
              dirty ? "有未提交草稿" : "已保存"
            }}</span>
          </div>
          <label class="field"
            >阅读状态<select v-model="draft.reading_status">
              <option value="unread">未读</option>
              <option value="reading">在读</option>
              <option value="read">已读</option>
            </select></label
          ><label class="field"
            >归属文献夹<select v-model="draft.collection_id">
              <option value="">未分组</option>
              <option v-for="c in state.collections" :key="c.id" :value="c.id">
                {{ c.name }}
              </option>
            </select></label
          ><label class="field"
            >标签<input
              v-model="draft.tags"
              placeholder="方法、数据集、待读（逗号分隔）" /></label
          ><label class="field"
            >笔记内容<textarea
              v-model="draft.notes"
              rows="14"
              maxlength="30000"
              placeholder="记下核心方法、关键发现和你的思考…"
            ></textarea>
          </label>
          <div class="row-between">
            <small class="muted">{{
              saveState || "Ctrl / ⌘ S 保存笔记"
            }}</small><button class="button primary" :disabled="saving">
              <Icon
                :name="saving ? 'LoaderCircle' : 'Save'"
                :class="{ spin: saving }"
                :size="16"
              />{{ saving ? "正在保存" : "保存笔记" }}
            </button>
          </div>
        </form>
      </div>
      <form
        v-if="state.readerTab === 'chat'"
        class="chat-composer"
        @submit.prevent="guard(ask)"
      >
        <label class="sr-only" for="reader-question">向论文提问</label
        ><textarea
          id="reader-question"
          v-model="question"
          rows="2"
          required
          minlength="2"
          maxlength="2000"
          placeholder="向这篇论文提问…"
          @keydown.ctrl.enter.prevent="
            question.trim().length >= 2 && !asking && guard(ask)
          "
        ></textarea>
        <div>
          <span>Ctrl + Enter 发送</span
          ><button
            class="button primary small"
            :disabled="asking || question.trim().length < 2"
          >
            <Icon
              :name="asking ? 'LoaderCircle' : 'ArrowUp'"
              :class="{ spin: asking }"
              :size="17"
            />提问
          </button>
        </div>
      </form></template
    >
  </aside>
</template>
