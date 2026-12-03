<script setup>
import {
  ref,
  onMounted,
  onUnmounted,
  computed,
  defineAsyncComponent,
} from "vue";
import { useRoute, useRouter } from "vue-router";
import {
  state,
  init,
  stopPolling,
  runningCount,
  guard,
  api,
  refreshCollections,
  exportUrl,
} from "./store";
import Icon from "./components/Icon.vue";
import GlobalModals from "./components/GlobalModals.vue";
const PdfReader = defineAsyncComponent(
  () => import("./components/PdfReader.vue"),
);
const route = useRoute(),
  router = useRouter(),
  menu = ref(false),
  exporting = ref(false);
const nav = [
  { path: "/search", title: "文献检索", icon: "Search" },
  { path: "/library", title: "我的文献", icon: "Library" },
  { path: "/tasks", title: "任务与报告", icon: "Workflow" },
  { path: "/history", title: "检索历史", icon: "History" },
  { path: "/tools", title: "实用工具", icon: "PanelsTopLeft" },
];
const activeCollection = computed(() =>
  state.collections.find((x) => x.id === state.collection),
);
function go(path) {
  if (path === "/library") state.collection = "";
  menu.value = false;
  router.push(path);
}
function collection(c) {
  state.collection = c.id;
  menu.value = false;
  router.push("/library");
}
function shortcuts(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    router
      .push("/search")
      .then(() => document.querySelector("#research-query")?.focus());
  }
  if (e.key === "Escape") {
    menu.value = false;
    exporting.value = false;
  }
  if (
    e.key === "/" &&
    !/INPUT|TEXTAREA|SELECT/.test(e.target.tagName) &&
    !e.target.isContentEditable
  ) {
    const field = document.querySelector('[aria-label="筛选当前文献"]');
    if (field) {
      e.preventDefault();
      field.focus();
    }
  }
}
onMounted(() => {
  init();
  window.addEventListener("keydown", shortcuts);
});
onUnmounted(() => {
  stopPolling();
  window.removeEventListener("keydown", shortcuts);
});
</script>
<template>
  <div class="app-shell" @click="exporting && (exporting = false)">
    <div v-if="menu" class="sidebar-scrim" @click="menu = false"></div>
    <aside :class="['sidebar', { 'is-open': menu }]">
      <a class="brand" href="#/search" @click="menu = false"
        ><span class="brand-symbol"><Icon name="BookOpen" :size="23" /></span
        ><span>Paperdesk</span></a
      >
      <div class="workspace-label">
        <span>个人工作区</span><span class="version">本地</span>
      </div>
      <p class="nav-caption">工作台</p>
      <nav aria-label="主导航">
        <button
          v-for="n in nav"
          :key="n.path"
          :class="[
            'nav-link',
            {
              active:
                route.path === n.path &&
                !(n.path === '/library' && state.collection),
            },
          ]"
          @click="go(n.path)"
        >
          <Icon :name="n.icon" /><span>{{ n.title }}</span
          ><b v-if="n.path === '/library'" class="nav-count">{{
            state.library.length
          }}</b
          ><b
            v-if="n.path === '/tasks' && runningCount"
            class="nav-count live"
            >{{ runningCount }}</b
          >
        </button>
      </nav>
      <div class="nav-caption folders-title">
        文献夹
        <button
          class="sidebar-icon"
          title="新建文献夹"
          aria-label="新建文献夹"
          @click="state.modal = { type: 'collection' }"
        >
          <Icon name="Plus" :size="16" />
        </button>
      </div>
      <div class="folders">
        <button
          v-for="c in state.collections"
          :key="c.id"
          :class="[
            'folder-link',
            { active: route.path === '/library' && state.collection === c.id },
          ]"
          @click="collection(c)"
        >
          <Icon name="Folder" :size="16" /><span>{{ c.name }}</span>
        </button>
        <p v-if="!state.collections.length" class="folder-hint">
          按课题整理你的文献
        </p>
      </div>
      <div class="sidebar-bottom">
        <button
          :class="['nav-link', { active: route.path === '/settings' }]"
          @click="go('/settings')"
        >
          <Icon name="Settings2" /><span>模型与数据源</span>
        </button>
        <div class="connection">
          <i :class="{ online: state.connected }"></i
          ><span>{{
            !state.ready
              ? "正在连接工作区"
              : !state.connected
                ? "服务连接异常"
                : state.settings.GENERATION_MODE === "local"
                  ? "本地 Qwen · 生成服务"
                  : state.settings.LLM_MODEL || "本地服务已连接"
          }}</span>
        </div>
      </div>
    </aside>
    <main class="main-shell">
      <header class="topbar">
        <div class="breadcrumbs">
          <button
            class="icon-button mobile-menu"
            aria-label="展开导航"
            @click="menu = !menu"
          >
            <Icon name="Menu" /></button
          ><span>工作台</span><Icon name="ChevronRight" :size="13" /><strong>{{
            route.meta.title
          }}</strong
          ><template v-if="route.path === '/library' && activeCollection"
            ><Icon name="ChevronRight" :size="13" /><span>{{
              activeCollection.name
            }}</span></template
          >
        </div>
        <div class="top-actions">
          <button class="button subtle shortcut-button" @click="go('/search')">
            <Icon name="Search" :size="15" /><span>检索</span
            ><kbd>Ctrl K</kbd></button
          ><span class="top-divider"></span
          ><button class="button" @click="state.modal = { type: 'import' }">
            <Icon name="Plus" :size="16" /><span>导入文献</span>
          </button>
          <div class="dropdown" @click.stop>
            <button
              class="button"
              :aria-expanded="exporting"
              @click="exporting = !exporting"
            >
              <Icon name="Download" :size="16" /><span>导出</span
              ><Icon name="ChevronDown" :size="13" />
            </button>
            <div v-if="exporting" class="dropdown-menu">
              <small>{{
                state.selected.length
                  ? `已选 ${state.selected.length} 篇`
                  : "导出收藏文献"
              }}</small><a
                v-for="[f, label] in [
                  ['bib', 'BibTeX 引用'],
                  ['ris', 'RIS 引用'],
                  ['json', 'JSON 数据'],
                  ['csl', 'CSL-JSON'],
                  ['md', 'Markdown 阅读清单'],
                ]"
                :key="f"
                :href="exportUrl(f)"
                @click="exporting = false"
                >{{ label }}</a
              >
            </div>
          </div>
        </div>
      </header>
      <div
        v-if="state.ready && state.error"
        class="connection-error"
        role="alert"
      >
        <Icon name="WifiOff" />{{ state.error
        }}<button class="text-button" @click="guard(init)">重新连接</button>
      </div>
      <RouterView />
    </main>
    <div class="toast-stack" aria-live="polite">
      <div
        v-for="t in state.toasts"
        :key="t.id"
        :class="['toast', t.type]"
        role="status"
      >
        <Icon
          :name="t.type === 'error' ? 'CircleAlert' : 'CircleCheck'"
        /><span>{{ t.message }}</span
        ><button
          class="icon-button"
          aria-label="关闭提示"
          @click="state.toasts = state.toasts.filter((x) => x.id !== t.id)"
        >
          <Icon name="X" :size="15" />
        </button>
      </div>
    </div>
    <GlobalModals />
    <PdfReader
      v-if="state.pdf"
      :key="state.pdf.id"
      :request="state.pdf"
      @close="state.pdf = null"
    />
  </div>
</template>
