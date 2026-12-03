<script setup>
import { ref, computed, watch } from "vue";
import { useRoute } from "vue-router";
import {
  state,
  guard,
  submitSearch,
  active,
  openPaper,
  isSaved,
  toggleFavorite,
  toggleSelect,
  bulk,
  closePaper,
} from "../store";
import Icon from "../components/Icon.vue";
import Empty from "../components/Empty.vue";
import ReaderPanel from "../components/ReaderPanel.vue";
const route = useRoute(),
  advanced = ref(false),
  previewing = ref(false),
  submitting = ref(false),
  filter = ref(""),
  sort = ref("relevance"),
  status = ref("all"),
  trace = ref(false);
const library = computed(() => route.path === "/library");
const folder = computed(() =>
  state.collections.find((c) => c.id === state.collection),
);
const searchJob = computed(
  () =>
    state.jobDetails[state.searchJob]?.job ||
    state.jobs.find((j) => j.id === state.searchJob),
);
const searching = computed(() => active(searchJob.value));
const events = computed(() => state.jobDetails[state.searchJob]?.events || []);
const papers = computed(() => {
  let data = library.value
    ? [...state.library]
    : [...(state.run?.papers || [])];
  if (library.value && state.collection)
    data = data.filter((p) => p.meta?.collection_id === state.collection);
  if (status.value !== "all")
    data = data.filter(
      (p) => (p.meta?.reading_status || "unread") === status.value,
    );
  const needle = filter.value.toLowerCase().trim();
  if (needle)
    data = data.filter((p) =>
      [p.title, ...(p.authors || []), ...(p.meta?.tags || []), p.meta?.notes]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(needle),
    );
  if (sort.value === "newest")
    data.sort((a, b) => (b.year || 0) - (a.year || 0));
  else if (sort.value === "citations")
    data.sort((a, b) => (b.citation_count || 0) - (a.citation_count || 0));
  else if (sort.value === "title")
    data.sort((a, b) => a.title.localeCompare(b.title));
  return data;
});
const allSelected = computed(
  () =>
    papers.value.length > 0 &&
    papers.value.every((p) => state.selected.includes(p.id)),
);
watch(
  () => [route.path, state.collection],
  () => {
    state.selected = [];
    filter.value = "";
    status.value = "all";
  },
);
async function search(preview) {
  if (preview) previewing.value = true;
  else submitting.value = true;
  await guard(() => submitSearch(preview));
  previewing.value = false;
  submitting.value = false;
  if (!preview) trace.value = true;
}
function selectAll() {
  state.selected = allSelected.value
    ? state.selected.filter((id) => !papers.value.some((p) => p.id === id))
    : [...new Set([...state.selected, ...papers.value.map((p) => p.id)])];
}
function example(text) {
  state.search.topic = text;
  document.querySelector("#research-query")?.focus();
}
</script>
<template>
  <div
    :class="[
      'workspace-page',
      { 'has-reader': state.paper || state.readerBusy },
    ]"
  >
    <section class="workspace-content">
      <div v-if="!library" class="search-hero">
        <h1>文献检索</h1>
        <p>检索学术论文，筛选结果并加入文献库。</p>
        <form class="search-box" @submit.prevent="search(false)">
          <Icon name="Search" :size="23" /><input
            id="research-query"
            v-model="state.search.topic"
            placeholder="输入研究主题、论文标题或关键词"
            required
            minlength="2"
            maxlength="1000"
            autocomplete="off"
            aria-label="研究问题"
          /><button
            type="submit"
            class="button primary"
            :disabled="searching || submitting"
          >
            <Icon
              :name="searching || submitting ? 'LoaderCircle' : 'Search'"
              :class="{ spin: searching || submitting }"
            /><span>{{ searching ? "检索中" : "开始检索" }}</span>
          </button>
        </form>
        <div class="search-options">
          <div class="source-toggles">
            <label
              v-for="[v, n] in [
                ['openalex', 'OpenAlex'],
                ['arxiv', 'arXiv'],
                ['semantic_scholar', 'Semantic Scholar'],
              ]"
              :key="v"
              ><input
                v-model="state.search.sources"
                type="checkbox"
                :value="v"
              /><span>{{ n }}</span></label
            >
          </div>
          <button
            class="text-button"
            :aria-expanded="advanced"
            @click="advanced = !advanced"
          >
            <Icon name="SlidersHorizontal" :size="15" />筛选与排序<Icon
              :name="advanced ? 'ChevronUp' : 'ChevronDown'"
              :size="14"
            />
          </button>
        </div>
        <div v-if="advanced" class="advanced-panel">
          <div class="form-grid">
            <label class="field"
              >英文检索词 <span class="optional">可选</span
              ><input
                v-model="state.search.keywords"
                maxlength="300"
                placeholder="留空时由模型规划" /></label
            ><label class="field"
              >排除词<input
                v-model="state.search.excluded"
                placeholder="review, survey（逗号分隔）"
            /></label>
            <div class="field">
              发表年份
              <div class="year-range">
                <input
                  v-model="state.search.year_from"
                  type="number"
                  min="1900"
                  max="2100"
                  placeholder="不限"
                  aria-label="开始年份"
                /><span>—</span
                ><input
                  v-model="state.search.year_to"
                  type="number"
                  min="1900"
                  max="2100"
                  placeholder="不限"
                  aria-label="结束年份"
                />
              </div>
            </div>
            <label class="field"
              >最多返回<select v-model="state.search.limit">
                <option v-for="n in [10, 20, 30]" :key="n" :value="n">
                  {{ n }} 篇
                </option>
              </select></label
            ><label class="field"
              >相关性排序<select v-model="state.search.ranking">
                <option value="bm25">BM25 · 关键词</option>
                <option value="hybrid">BM25 + BGE · 混合排序</option>
                <option value="rerank">混合排序 + Cross-Encoder 精排</option>
              </select></label
            ><label class="field"
              >来源排序<select v-model="state.search.sort">
                <option value="relevance">相关性优先</option>
                <option value="newest">最新发表</option>
                <option value="citations">引用量优先</option>
              </select></label
            >
          </div>
          <div class="advanced-footer">
            <label class="check-label"
              ><input
                v-model="state.search.open_access_only"
                type="checkbox"
              />仅开放获取</label
            ><label class="check-label"
              ><input
                v-model="state.search.expand_search"
                type="checkbox"
              />候选不足时补充检索</label
            ><button
              class="button small"
              :disabled="previewing"
              @click="search(true)"
            >
              <Icon
                :name="previewing ? 'LoaderCircle' : 'ScanText'"
                :class="{ spin: previewing }"
                :size="16"
              />{{ previewing ? "正在规划" : "预览检索计划" }}
            </button>
          </div>
        </div>
        <div v-if="state.searchPreview" class="plan-preview">
          <div class="row-between">
            <strong><Icon name="ScanText" :size="17" />检索计划</strong
            ><button
              class="icon-button"
              aria-label="关闭检索计划"
              @click="state.searchPreview = null"
            >
              <Icon name="X" :size="15" />
            </button>
          </div>
          <code v-for="q in state.searchPreview.plan.queries" :key="q">{{
            q
          }}</code>
          <p>
            {{ state.searchPreview.plan.focus }}
            <span class="muted">· {{ state.searchPreview.mode }}</span>
          </p>
          <p
            v-for="w in state.searchPreview.warnings"
            :key="w"
            class="warning-text"
          >
            {{ w }}
          </p>
        </div>
      </div>
      <div v-else class="page-heading library-heading">
        <div>
          <h1>
            {{ folder?.name || "我的文献"
            }}<span class="heading-count">{{ papers.length }}</span>
          </h1>
          <p>管理收藏、阅读状态与论文笔记。</p>
        </div>
        <button
          class="button primary"
          @click="state.modal = { type: 'import' }"
        >
          <Icon name="Plus" />导入文献
        </button>
      </div>
      <section
        v-if="searching || state.searchJob || (!library && state.run)"
        v-show="!library"
        class="search-progress"
      >
        <button
          class="trace-toggle"
          :aria-expanded="trace"
          @click="trace = !trace"
        >
          <Icon
            :name="
              searching
                ? 'LoaderCircle'
                : searchJob?.status === 'failed'
                  ? 'CircleAlert'
                  : 'CircleCheck'
            "
            :class="{ spin: searching }"
            :size="16"
          /><strong>{{
            searching
              ? "正在查找研究线索"
              : searchJob?.status === "failed"
                ? "部分来源不可用，请查看详情"
                : "检索记录"
          }}</strong
          ><span>{{
            searching
              ? events.at(-1)?.message || "正在准备检索任务"
              : (state.run?.papers.length || 0) + " 篇文献"
          }}</span
          ><Icon :name="trace ? 'ChevronUp' : 'ChevronDown'" :size="15" />
        </button>
        <div v-if="trace" class="trace-detail">
          <p v-if="state.run?.plan">
            <strong>检索式</strong> {{ state.run.plan.queries.join(" / ") }}
            <span class="muted"
              >· {{ state.run.mode }} · {{ state.run.ranking }}</span
            >
          </p>
          <div
            v-for="e in events
              .filter((e) => e.message || e.type === 'plan')
              .slice(-12)"
            :key="e.seq"
            :class="{ 'warning-text': e.type === 'error' }"
          >
            {{ e.type === "plan" ? e.plan?.queries.join(" / ") : e.message }}
          </div>
          <p
            v-for="w in state.run?.warnings || []"
            :key="w"
            class="warning-text"
          >
            {{ w }}
          </p>
          <p
            v-for="s in (state.run?.sources || []).filter((s) => s.error)"
            :key="s.source + s.query"
            class="warning-text"
          >
            {{ s.source }}：{{ s.error }}
          </p>
        </div>
      </section>
      <div class="list-toolbar">
        <div class="list-title">
          <Icon :name="library ? 'Library' : 'ListFilter'" :size="18" />
          <h2>{{ library ? "文献库" : "检索结果" }}</h2>
          <span>{{ papers.length }} 篇</span>
        </div>
        <div class="list-controls">
          <div class="filter-input">
            <Icon name="Search" :size="15" /><input
              v-model="filter"
              placeholder="筛选当前文献"
              aria-label="筛选当前文献"
            />
          </div>
          <select v-if="library" v-model="status" aria-label="筛选阅读状态">
            <option value="all">全部状态</option>
            <option value="unread">未读</option>
            <option value="reading">在读</option>
            <option value="read">已读</option></select
          ><select v-model="sort" aria-label="列表排序">
            <option value="relevance">默认排序</option>
            <option value="newest">年份降序</option>
            <option value="citations">引用量降序</option>
            <option value="title">标题 A–Z</option>
          </select>
        </div>
      </div>
      <div v-if="papers.length" class="selection-bar">
        <label class="check-label"
          ><input
            type="checkbox"
            :checked="allSelected"
            @change="selectAll"
          />{{
            state.selected.length
              ? "已选 " + state.selected.length + " 篇"
              : "全选"
          }}</label
        ><template v-if="state.selected.length"
          ><button
            class="text-button"
            @click="guard(() => bulk({ saved: true }))"
          >
            <Icon name="BookmarkPlus" :size="15" />收藏</button
          ><select
            aria-label="批量设置阅读状态"
            value=""
            @change="
              (e) => {
                guard(() => bulk({ reading_status: e.target.value }));
                e.target.value = '';
              }
            "
          >
            <option disabled value="">阅读状态</option>
            <option value="unread">未读</option>
            <option value="reading">在读</option>
            <option value="read">已读</option></select
          ><select
            aria-label="批量移动到文献夹"
            value="__none"
            @change="
              (e) => {
                guard(() => bulk({ collection_id: e.target.value }));
                e.target.value = '__none';
              }
            "
          >
            <option disabled value="__none">移至文献夹</option>
            <option value="">移出文献夹</option>
            <option v-for="c in state.collections" :key="c.id" :value="c.id">
              {{ c.name }}
            </option></select
          ><button
            class="text-button"
            :disabled="state.selected.length < 2 || state.selected.length > 12"
            @click="state.modal = { type: 'compare' }"
          >
            <Icon name="Columns2" :size="15" />论文对照</button
          ><button
            class="button small primary report-selection"
            :disabled="state.selected.length > 12"
            @click="state.modal = { type: 'report' }"
          >
            <Icon name="Sparkles" :size="15" />生成报告
          </button></template
        ><span v-else class="muted">勾选文献，可进行对照与调研</span>
      </div>
      <div v-if="!state.ready" class="loading">
        <Icon name="LoaderCircle" class="spin" />正在打开文献工作区
      </div>
      <div
        v-else-if="searching && !papers.length"
        class="search-skeletons"
        aria-label="正在检索"
      >
        <div v-for="n in 3" :key="n" class="skeleton-card">
          <span></span><span></span><span></span>
        </div>
      </div>
      <div v-else-if="papers.length" class="paper-list">
        <article
          v-for="(p, index) in papers"
          :key="p.id"
          :class="['paper-card', { selected: state.paper?.id === p.id }]"
          @click="guard(() => openPaper(p.id))"
        >
          <div class="paper-select" @click.stop>
            <input
              type="checkbox"
              :checked="state.selected.includes(p.id)"
              :aria-label="'选择 ' + p.title"
              @change="toggleSelect(p.id)"
            />
          </div>
          <div class="paper-body">
            <div class="paper-eyebrow">
              <span class="paper-index">{{
                String(index + 1).padStart(2, "0")
              }}</span><span>{{ p.year || "年份未知" }}</span
              ><span class="dot">·</span
              ><span class="venue">{{
                p.venue || p.sources?.join(" / ") || "本地导入"
              }}</span
              ><span v-if="p.open_access" class="oa-tag"
                ><Icon name="LockOpen" :size="11" />开放获取</span
              >
            </div>
            <button
              class="paper-title"
              @click.stop="guard(() => openPaper(p.id))"
            >
              {{ p.title }}
            </button>
            <p class="paper-authors">
              {{ p.authors?.slice(0, 4).join(", ") || "作者信息待补充"
              }}{{ p.authors?.length > 4 ? " et al." : "" }}
            </p>
            <p class="paper-abstract">
              {{ p.abstract || "这篇文献尚未提供摘要。打开文献后可导入全文。" }}
            </p>
            <div class="paper-footer">
              <span v-if="p.citation_count != null" class="muted"
                >被引 {{ p.citation_count }}</span
              ><span v-if="p.document" class="badge"
                ><Icon name="FileCheck2" :size="12" />全文已入库</span
              ><span
                v-if="
                  p.meta?.reading_status && p.meta.reading_status !== 'unread'
                "
                class="badge green"
                >{{
                  p.meta.reading_status === "reading" ? "在读" : "已读"
                }}</span
              ><span
                v-for="tag in p.meta?.tags?.slice(0, 3)"
                :key="tag"
                class="tag"
                >{{ tag }}</span
              ><span class="open-hint"
                >阅读文献<Icon name="ArrowUpRight" :size="13"
              /></span>
            </div>
          </div>
          <button
            :class="['icon-button bookmark', { saved: isSaved(p) }]"
            :title="isSaved(p) ? '取消收藏' : '收藏文献'"
            :aria-label="(isSaved(p) ? '取消收藏 ' : '收藏 ') + p.title"
            @click.stop="guard(() => toggleFavorite(p))"
          >
            <Icon name="Bookmark" :size="19" />
          </button>
        </article>
      </div>
      <Empty
        v-else
        :icon="library ? 'Library' : state.run ? 'SearchX' : 'Search'"
        :title="
          library
            ? filter || status !== 'all'
              ? '没有匹配的文献'
              : '暂无文献'
            : state.run
              ? '这次检索没有返回文献'
              : '输入主题开始检索'
        "
        :text="
          library
            ? '导入 PDF、收录 DOI，或从检索结果中收藏论文。'
            : state.run
              ? '尝试简化关键词、扩大年份范围，或在检索记录中检查来源状态。'
              : '支持中英文输入；可选择数据源，或展开筛选条件。'
        "
      >
        <div v-if="!library && !state.run" class="example-queries">
          <button
            v-for="q in [
              '交通流量预测',
              'Retrieval-augmented generation',
              '图神经网络的可解释性',
            ]"
            :key="q"
            class="example-chip"
            @click="example(q)"
          >
            {{ q }}
          </button>
        </div>
        <button
          v-if="library && !filter"
          class="button"
          @click="state.modal = { type: 'import' }"
        >
          <Icon name="Plus" :size="15" />导入第一篇文献
        </button>
      </Empty>
      <footer class="workspace-footer">
        <span
          >{{ library ? "本地文献库" : "元数据来源于学术数据库" }} ·
          {{ papers.length }} 篇</span
        ><span>支持导出 BibTeX、RIS 与阅读清单</span>
      </footer>
    </section>
    <ReaderPanel v-if="state.paper || state.readerBusy" />
  </div>
</template>
