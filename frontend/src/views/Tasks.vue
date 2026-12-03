<script setup>
import { ref, computed, watch, onMounted } from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  state,
  api,
  guard,
  refreshJobs,
  readJob,
  jobAction,
  active,
  statusLabels,
  kindLabels,
  date,
  openRun,
  openPaper,
  locateEvidence,
} from "../store";
import Icon from "../components/Icon.vue";
import Empty from "../components/Empty.vue";
import AnswerView from "../components/AnswerView.vue";
import MarkdownView from "../components/MarkdownView.vue";
const route = useRoute(),
  router = useRouter(),
  filter = ref("all"),
  query = ref(""),
  loading = ref(false),
  acting = ref(false);
const list = computed(() =>
  state.jobs.filter(
    (j) =>
      (filter.value === "all" ||
        (filter.value === "active" ? active(j) : j.kind === filter.value)) &&
      [
        j.payload?.topic,
        j.payload?.question,
        j.payload?.filename,
        kindLabels[j.kind],
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(query.value.toLowerCase()),
  ),
);
const detail = computed(() => state.jobDetails[route.query.id]),
  job = computed(() => detail.value?.job);
function title(j) {
  return (
    j.payload?.topic || j.payload?.question || j.payload?.filename || "全文处理"
  );
}
async function choose(id) {
  await router.replace({ path: "/tasks", query: { id } });
}
watch(
  () => route.query.id,
  async (id) => {
    if (!id) return;
    loading.value = true;
    await guard(() => readJob(id));
    loading.value = false;
  },
  { immediate: true },
);
onMounted(() =>
  guard(async () => {
    await refreshJobs();
    if (!route.query.id && state.jobs.length) choose(state.jobs[0].id);
  }),
);
async function action(a) {
  acting.value = true;
  try {
    const j = await jobAction(job.value.id, a);
    if (j.id !== job.value.id) choose(j.id);
  } finally {
    acting.value = false;
  }
}
async function results() {
  await openRun(job.value.result.id);
  router.push("/search");
}
async function paper() {
  await openPaper(job.value.result.paper_id, "fulltext");
  router.push("/library");
}
</script>
<template>
  <div class="tasks-page">
    <div class="page-heading">
      <div>
        <h1>任务与报告</h1>
        <p>查看检索、全文处理、问答和调研报告的执行情况。</p>
      </div>
      <button class="button" @click="guard(refreshJobs)">
        <Icon name="RefreshCw" :size="16" />刷新任务
      </button>
    </div>
    <div class="task-workbench">
      <section class="task-list-panel">
        <div class="task-list-tools">
          <div class="filter-input">
            <Icon name="Search" :size="16" /><input
              v-model="query"
              placeholder="查找任务"
              aria-label="查找任务"
            />
          </div>
          <select v-model="filter" aria-label="任务类型">
            <option value="all">全部任务</option>
            <option value="active">进行中</option>
            <option value="search">文献检索</option>
            <option value="question">阅读问答</option>
            <option value="report">调研报告</option>
            <option value="ingest">全文入库</option>
          </select>
        </div>
        <div class="task-list">
          <button
            v-for="j in list"
            :key="j.id"
            :class="['task-item', { selected: route.query.id === j.id }]"
            @click="choose(j.id)"
          >
            <div class="task-item-top">
              <span :class="['status-label', j.status]"
                ><i></i>{{ statusLabels[j.status] || j.status }}</span
              ><Icon
                :name="
                  j.kind === 'report'
                    ? 'NotebookText'
                    : j.kind === 'question'
                      ? 'MessagesSquare'
                      : j.kind === 'search'
                        ? 'Search'
                        : 'FileText'
                "
                :size="15"
              />
            </div>
            <h3>{{ title(j) }}</h3>
            <p>
              {{ kindLabels[j.kind] }}<span>{{ date(j.created) }}</span>
            </p></button
          ><Empty
            v-if="!list.length"
            icon="Workflow"
            title="暂无任务"
            text="检索、导入或提问后，会在这里留下记录。"
          />
        </div>
      </section>
      <section class="task-detail">
        <div v-if="loading && !job" class="loading">
          <Icon name="LoaderCircle" class="spin" />正在打开任务
        </div>
        <Empty
          v-else-if="!job"
          icon="NotebookText"
          title="选择一个任务查看详情"
          text="在左侧选择任务，查看进度、原文证据和调研报告。"
        /><template v-else
          ><div class="task-detail-heading">
            <div class="eyebrow">
              {{ kindLabels[job.kind] }} / {{ statusLabels[job.status] }}
            </div>
            <h2>{{ title(job) }}</h2>
            <div class="task-actions">
              <button
                v-if="active(job)"
                class="button small danger"
                :disabled="acting"
                @click="guard(() => action('cancel'))"
              >
                <Icon name="Square" :size="14" />取消任务</button
              ><button
                v-if="
                  [
                    'failed',
                    'waiting_resource',
                    'interrupted',
                    'cancelled',
                  ].includes(job.status)
                "
                class="button small primary"
                :disabled="acting"
                @click="guard(() => action('resume'))"
              >
                <Icon name="Play" :size="15" />继续任务</button
              ><button
                v-if="
                  job.status === 'completed' &&
                  ['question', 'report'].includes(job.kind)
                "
                class="button small"
                :disabled="acting"
                @click="guard(() => action('rerun'))"
              >
                <Icon name="RotateCcw" :size="15" />重新运行</button
              ><a
                v-if="job.kind === 'report' && job.result"
                class="button small primary"
                :href="'/api/jobs/' + job.id + '/export'"
                ><Icon name="Download" :size="15" />导出 Markdown</a
              ><button
                v-if="job.kind === 'search' && job.result"
                class="button small primary"
                @click="guard(results)"
              >
                查看检索结果<Icon name="ArrowUpRight" :size="15" /></button
              ><button
                v-if="job.kind === 'ingest' && job.result"
                class="button small primary"
                @click="guard(paper)"
              >
                阅读原文<Icon name="ArrowUpRight" :size="15" />
              </button>
            </div>
          </div>
          <div class="task-detail-body">
            <div v-if="job.error" class="callout error">
              <Icon name="CircleAlert" :size="18" /><span>{{ job.error }}</span
              ><RouterLink
                v-if="job.status === 'waiting_resource'"
                to="/settings"
                >配置模型</RouterLink
              >
            </div>
            <details class="task-timeline" :open="!job.result || active(job)">
              <summary>
                <Icon name="Workflow" :size="16" />执行记录<span
                  >{{ detail.events.length }} 条</span
                >
              </summary>
              <ol>
                <li
                  v-for="e in detail.events.filter(
                    (e) => e.message || e.type === 'plan',
                  )"
                  :key="e.seq"
                  :class="{ error: e.type === 'error' }"
                >
                  <i></i>{{ e.message || e.plan?.queries.join(" / ") }}
                </li>
                <li v-if="active(job)">
                  <Icon
                    name="LoaderCircle"
                    class="spin"
                    :size="14"
                  />任务仍在后台运行，可离开页面
                </li>
              </ol>
            </details>
            <AnswerView
              v-if="job.kind === 'question' && job.result"
              :answer="job.result"
            /><template v-else-if="job.kind === 'report' && job.result"
              ><div class="report-label">
                <Icon name="NotebookText" :size="17" />研究报告<span
                  class="badge"
                  >{{ job.result.mode }}</span
                >
              </div>
              <MarkdownView
                :text="job.result.markdown"
                :evidence="job.result.evidence"
                @evidence="(e) => guard(() => locateEvidence(e, router))" />
              <p v-if="job.result.limitations" class="callout">
                {{ job.result.limitations }}
              </p>
              <AnswerView
                v-if="job.result.evidence?.length"
                :answer="{
                  question: '报告引用与原文证据',
                  evidence: job.result.evidence,
                  claims: [],
                }"
            /></template>
            <div
              v-else-if="job.kind === 'ingest' && job.result"
              class="ingest-result"
            >
              <span class="success-symbol"
                ><Icon name="FileCheck2" :size="32"
              /></span>
              <h3>
                {{
                  job.result.document?.status === "image_only"
                    ? "PDF 原文已保存"
                    : "全文已经准备好"
                }}
              </h3>
              <p>
                {{ job.result.document?.pages }} 页 ·
                {{ job.result.document?.chunk_count }} 个正文片段
              </p>
              <p class="muted">
                {{
                  job.result.document?.warning ||
                  "可返回文献进行阅读、笔记和带证据的问答。"
                }}
              </p>
            </div>
            <div
              v-else-if="job.kind === 'search' && job.result"
              class="ingest-result"
            >
              <span class="success-symbol"
                ><Icon name="Search" :size="30"
              /></span>
              <h3>找到 {{ job.result.papers?.length || 0 }} 篇文献</h3>
              <p class="muted">{{ job.result.plan?.queries?.join(" / ") }}</p>
              <p
                v-for="w in job.result.warnings || []"
                :key="w"
                class="callout warning"
              >
                {{ w }}
              </p>
              <p
                v-for="s in (job.result.sources || []).filter((s) => s.error)"
                :key="s.source + s.query"
                class="callout warning"
              >
                {{ s.source }}：{{ s.error }}
              </p>
            </div>
          </div></template
        >
      </section>
    </div>
  </div>
</template>
