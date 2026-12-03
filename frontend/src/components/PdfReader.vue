<script setup>
import {
  ref,
  computed,
  watch,
  nextTick,
  onMounted,
  onBeforeUnmount,
} from "vue";
import {
  getDocument,
  GlobalWorkerOptions,
  AnnotationMode,
  PasswordResponses,
} from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import "pdfjs-dist/web/pdf_viewer.css";
import Icon from "./Icon.vue";
import { recall, remember } from "../store";
import "../pdf-reader.css";

const props = defineProps({ request: { type: Object, required: true } });
const emit = defineEmits(["close"]);
const dialog = ref(),
  container = ref(),
  pagesElement = ref(),
  findInput = ref();
const ready = ref(false),
  loading = ref(true),
  error = ref(""),
  progress = ref(0);
const pageNumber = ref(1),
  pageInput = ref(1),
  pageCount = ref(0),
  scale = ref(100),
  scaleChoice = ref("page-width");
const sidebar = ref(window.innerWidth > 1000),
  sidebarTab = ref("outline"),
  outline = ref([]);
const expanded = ref(true),
  findOpen = ref(false),
  query = ref(""),
  matches = ref({ current: 0, total: 0 }),
  findPending = ref(false);
const passwordRequired = ref(false),
  password = ref(""),
  passwordError = ref("");
const paper = computed(() => props.request.paper);
const fileUrl = computed(
  () => "/api/papers/" + encodeURIComponent(paper.value.id) + "/file",
);
const matchLabel = computed(() =>
  findPending.value
    ? "查找中…"
    : !query.value.trim()
      ? ""
      : matches.value.total
        ? `${matches.value.current} / ${matches.value.total}`
        : "未找到",
);
let loadingTask,
  pdfDocument,
  viewer,
  linkService,
  eventBus,
  resizeObserver,
  previousFocus,
  updatePassword;
let disposed = false,
  searchTimer,
  resizeTimer;
const abort = new AbortController();
const progressKey = "paperdesk-pdf-" + paper.value.id;

function jump(value) {
  if (!ready.value) return;
  const n = Number(value);
  const page = Number.isFinite(n)
    ? Math.max(1, Math.min(pageCount.value, Math.round(n)))
    : pageNumber.value;
  viewer.currentPageNumber = page;
  pageInput.value = page;
}
function zoom(direction) {
  if (!ready.value) return;
  const next = Math.max(
    0.25,
    Math.min(4, viewer.currentScale * (direction > 0 ? 1.2 : 1 / 1.2)),
  );
  viewer.currentScale = next;
  scaleChoice.value = "custom";
}
function setScale(value) {
  if (!ready.value || value === "custom") return;
  viewer.currentScaleValue = value;
}
function find(again = false, backwards = false) {
  if (!ready.value) return;
  if (!again) matches.value = { current: 0, total: 0 };
  findPending.value = Boolean(query.value.trim());
  eventBus.dispatch("find", {
    source: dialog.value,
    type: again ? "again" : "",
    query: query.value.trim(),
    caseSensitive: false,
    entireWord: false,
    highlightAll: true,
    findPrevious: backwards,
    matchDiacritics: false,
  });
}
watch(query, () => {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => find(), 200);
});
async function openFind() {
  findOpen.value = true;
  await nextTick();
  findInput.value?.focus();
  findInput.value?.select();
}
function closeFind() {
  findOpen.value = false;
  query.value = "";
  eventBus?.dispatch("findbarclose", { source: dialog.value });
}
function rotate() {
  if (ready.value) viewer.pagesRotation = (viewer.pagesRotation + 90) % 360;
}
function choosePage(n) {
  jump(n);
  if (window.innerWidth <= 700) sidebar.value = false;
}
function applyPassword() {
  if (updatePassword) {
    updatePassword(password.value);
    password.value = "";
    passwordRequired.value = false;
  }
}
function close() {
  emit("close");
}
function keydown(e) {
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
    e.preventDefault();
    openFind();
    return;
  }
  const editing =
    /INPUT|TEXTAREA|SELECT/.test(e.target.tagName) ||
    e.target.isContentEditable;
  if (!ready.value || editing) return;
  if (e.key === "PageDown" || e.key === "ArrowRight") {
    e.preventDefault();
    jump(pageNumber.value + 1);
  }
  if (e.key === "PageUp" || e.key === "ArrowLeft") {
    e.preventDefault();
    jump(pageNumber.value - 1);
  }
  if ((e.ctrlKey || e.metaKey) && ["+", "=", "-"].includes(e.key)) {
    e.preventDefault();
    zoom(e.key === "-" ? -1 : 1);
  }
  if ((e.ctrlKey || e.metaKey) && e.key === "0") {
    e.preventDefault();
    scaleChoice.value = "page-width";
    setScale("page-width");
  }
}
function flattenOutline(items, depth = 0) {
  return (items || []).flatMap((item) => [
    { title: item.title || "未命名章节", dest: item.dest, depth },
    ...flattenOutline(item.items, depth + 1),
  ]);
}
async function openOutline(item) {
  if (item.dest) await linkService.goToDestination(item.dest);
  if (window.innerWidth <= 700) sidebar.value = false;
}
async function retry() {
  error.value = "";
  await load();
}
async function load() {
  loading.value = true;
  ready.value = false;
  error.value = "";
  progress.value = 0;
  viewer.setDocument(null);
  linkService.setDocument(null);
  if (loadingTask) await loadingTask.destroy().catch(() => {});
  if (disposed) return;
  const resources = import.meta.env.BASE_URL + "pdfjs/";
  loadingTask = getDocument({
    url: fileUrl.value,
    cMapUrl: resources + "cmaps/",
    cMapPacked: true,
    standardFontDataUrl: resources + "standard_fonts/",
    wasmUrl: resources + "wasm/",
    iccUrl: resources + "iccs/",
    isEvalSupported: false,
    enableXfa: false,
  });
  loadingTask.onProgress = ({ loaded, total }) => {
    if (!disposed && total > 0)
      progress.value = Math.min(100, Math.round((loaded / total) * 100));
  };
  loadingTask.onPassword = (callback, reason) => {
    if (disposed) return;
    updatePassword = callback;
    passwordError.value =
      reason === PasswordResponses.INCORRECT_PASSWORD
        ? "密码不正确，请重试"
        : "";
    passwordRequired.value = true;
  };
  try {
    pdfDocument = await loadingTask.promise;
    if (disposed) return;
    pageCount.value = pdfDocument.numPages;
    linkService.setDocument(pdfDocument);
    viewer.setDocument(pdfDocument);
    pdfDocument
      .getOutline()
      .then((items) => {
        if (!disposed) outline.value = flattenOutline(items);
      })
      .catch(() => {});
  } catch (e) {
    if (disposed) return;
    loading.value = false;
    error.value =
      e.name === "InvalidPDFException"
        ? "PDF 文件损坏或格式无效，请重新导入。"
        : e.status === 404
          ? "找不到这篇文献的 PDF 文件，请重新导入全文。"
          : "PDF 无法加载，请检查本地服务或重新导入文件。";
  }
}
onMounted(async () => {
  previousFocus = document.activeElement;
  dialog.value.showModal();
  try {
    GlobalWorkerOptions.workerSrc = workerUrl;
    // The viewer consumes the PDF.js API registered by the core module.
    const {
      EventBus,
      PDFViewer,
      PDFLinkService,
      PDFFindController,
      FindState,
    } = await import("pdfjs-dist/web/pdf_viewer.mjs");
    if (disposed) return;
    eventBus = new EventBus();
    linkService = new PDFLinkService({
      eventBus,
      externalLinkTarget: 2,
      externalLinkRel: "noopener noreferrer",
    });
    const findController = new PDFFindController({ eventBus, linkService });
    viewer = new PDFViewer({
      container: container.value,
      viewer: pagesElement.value,
      eventBus,
      linkService,
      findController,
      annotationMode: AnnotationMode.ENABLE,
      imageResourcesPath: import.meta.env.BASE_URL + "pdfjs/web/images/",
      maxCanvasPixels: 12 * 1024 * 1024,
      enableDetailCanvas: false,
      abortSignal: abort.signal,
    });
    linkService.setViewer(viewer);
    eventBus.on("pagesinit", () => {
      if (disposed) return;
      viewer.currentScaleValue = "page-width";
      ready.value = true;
      loading.value = false;
      const saved = recall(progressKey);
      jump(props.request.page ?? saved?.page ?? 1);
    });
    eventBus.on("pagechanging", ({ pageNumber: n }) => {
      if (!disposed) {
        pageNumber.value = n;
        pageInput.value = n;
        remember(progressKey, { page: n });
      }
    });
    eventBus.on("scalechanging", ({ scale: value, presetValue }) => {
      if (!disposed) {
        scale.value = Math.round(value * 100);
        scaleChoice.value = presetValue || "custom";
      }
    });
    eventBus.on("updatefindmatchescount", ({ matchesCount }) => {
      if (!disposed) matches.value = matchesCount;
    });
    eventBus.on("updatefindcontrolstate", ({ state: status, matchesCount }) => {
      if (!disposed) {
        matches.value = matchesCount;
        findPending.value = status === FindState.PENDING;
      }
    });
    eventBus.on("pagerendered", ({ error: renderError }) => {
      if (renderError && !disposed)
        error.value = "当前 PDF 页面渲染失败，可重试或下载原文件查看。";
    });
    resizeObserver = new ResizeObserver(() => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (
          !disposed &&
          ready.value &&
          ["page-width", "page-fit"].includes(scaleChoice.value)
        )
          viewer.currentScaleValue = scaleChoice.value;
      }, 100);
    });
    resizeObserver.observe(container.value);
    await load();
  } catch {
    if (!disposed) {
      loading.value = false;
      error.value = "PDF 阅读器初始化失败，请刷新页面后重试。";
    }
  }
});
onBeforeUnmount(() => {
  disposed = true;
  clearTimeout(searchTimer);
  clearTimeout(resizeTimer);
  resizeObserver?.disconnect();
  viewer?.setDocument(null);
  linkService?.setDocument(null);
  abort.abort();
  loadingTask?.destroy().catch(() => {});
  dialog.value?.close();
  if (previousFocus?.isConnected) previousFocus.focus();
});
</script>

<template>
  <dialog
    ref="dialog"
    :class="['pdf-reader', { expanded }]"
    aria-label="PDF 阅读器"
    @cancel.prevent="close"
    @keydown="keydown"
  >
    <header class="pdf-header">
      <div class="pdf-document-title">
        <Icon name="FileText" :size="19" />
        <div>
          <strong>{{ paper.title }}</strong><span
            >PDF 原文{{ pageCount ? " · " + pageCount + " 页" : "" }}</span
          >
        </div>
      </div>
      <div class="pdf-header-actions">
        <a class="button small" :href="fileUrl" :download="paper.title + '.pdf'"
          ><Icon name="Download" :size="15" /><span>下载</span></a
        ><button
          class="icon-button pdf-expand"
          :aria-label="expanded ? '还原阅读窗口' : '最大化阅读窗口'"
          @click="expanded = !expanded"
        >
          <Icon
            :name="expanded ? 'Minimize2' : 'Maximize2'"
            :size="17"
          /></button
        ><button
          class="icon-button"
          aria-label="关闭 PDF 阅读器"
          @click="close"
        >
          <Icon name="X" :size="20" />
        </button>
      </div>
    </header>
    <div class="pdf-toolbar">
      <div class="pdf-tools-group">
        <button
          class="icon-button"
          title="目录与页码"
          aria-label="目录与页码"
          :aria-expanded="sidebar"
          @click="sidebar = !sidebar"
        >
          <Icon name="PanelLeft" :size="18" /></button
        ><span class="pdf-tool-divider"></span
        ><button
          class="icon-button"
          title="上一页"
          aria-label="上一页"
          :disabled="!ready || pageNumber <= 1"
          @click="jump(pageNumber - 1)"
        >
          <Icon name="ChevronLeft" :size="18" />
        </button>
        <form class="pdf-page-control" @submit.prevent="jump(pageInput)">
          <input
            v-model="pageInput"
            type="number"
            inputmode="numeric"
            min="1"
            :max="pageCount || 1"
            :disabled="!ready"
            aria-label="PDF 页码"
            @blur="jump(pageInput)"
          /><span>/ {{ pageCount || "—" }}</span>
        </form>
        <button
          class="icon-button"
          title="下一页"
          aria-label="下一页"
          :disabled="!ready || pageNumber >= pageCount"
          @click="jump(pageNumber + 1)"
        >
          <Icon name="ChevronRight" :size="18" />
        </button>
      </div>
      <div class="pdf-tools-group pdf-zoom-tools">
        <span class="pdf-tool-divider"></span
        ><button
          class="icon-button"
          title="缩小"
          aria-label="缩小 PDF"
          :disabled="!ready || scale <= 25"
          @click="zoom(-1)"
        >
          <Icon name="Minus" :size="17" /></button
        ><select
          v-model="scaleChoice"
          aria-label="PDF 缩放方式"
          :disabled="!ready"
          @change="setScale(scaleChoice)"
        >
          <option v-if="scaleChoice === 'custom'" value="custom">
            {{ scale }}%
          </option>
          <option value="page-width">适应宽度</option>
          <option value="page-fit">适应整页</option>
          <option
            v-for="n in [50, 75, 100, 125, 150, 200]"
            :key="n"
            :value="String(n / 100)"
          >
            {{ n }}%
          </option></select
        ><button
          class="icon-button"
          title="放大"
          aria-label="放大 PDF"
          :disabled="!ready || scale >= 400"
          @click="zoom(1)"
        >
          <Icon name="Plus" :size="17" /></button
        ><span class="pdf-tool-divider"></span
        ><button
          class="icon-button"
          title="顺时针旋转"
          aria-label="旋转 PDF"
          :disabled="!ready"
          @click="rotate"
        >
          <Icon name="RotateCw" :size="17" />
        </button>
      </div>
      <div class="pdf-tools-group pdf-search-tools">
        <button
          :class="['icon-button', { active: findOpen }]"
          title="文内查找 (Ctrl+F)"
          aria-label="查找 PDF 文本"
          :aria-expanded="findOpen"
          :disabled="!ready"
          @click="findOpen ? closeFind() : openFind()"
        >
          <Icon name="Search" :size="18" /></button
        ><span class="pdf-zoom-indicator">{{ ready ? scale + "%" : "" }}</span>
      </div>
    </div>
    <form v-if="findOpen" class="pdf-findbar" @submit.prevent="find(true)">
      <Icon name="Search" :size="16" /><input
        ref="findInput"
        v-model="query"
        placeholder="在 PDF 中查找文本"
        aria-label="PDF 文内查找"
        @keydown.shift.enter.prevent="find(true, true)"
      /><span class="pdf-match-count" role="status">{{ matchLabel }}</span
      ><button
        type="button"
        class="icon-button"
        aria-label="上一个匹配"
        :disabled="!query.trim()"
        @click="find(true, true)"
      >
        <Icon name="ChevronUp" :size="16" /></button
      ><button
        class="icon-button"
        aria-label="下一个匹配"
        :disabled="!query.trim()"
      >
        <Icon name="ChevronDown" :size="16" /></button
      ><button
        type="button"
        class="icon-button"
        aria-label="关闭 PDF 查找"
        @click="closeFind"
      >
        <Icon name="X" :size="15" />
      </button>
    </form>
    <div class="pdf-workspace">
      <aside v-if="sidebar" class="pdf-sidebar" aria-label="PDF 目录">
        <div class="pdf-sidebar-tabs">
          <button
            :class="{ active: sidebarTab === 'outline' }"
            @click="sidebarTab = 'outline'"
          >
            文档目录</button
          ><button
            :class="{ active: sidebarTab === 'pages' }"
            @click="sidebarTab = 'pages'"
          >
            页码
          </button>
        </div>
        <nav
          v-if="sidebarTab === 'outline' && outline.length"
          class="pdf-outline"
        >
          <button
            v-for="(item, i) in outline"
            :key="i"
            :style="{ paddingLeft: 14 + Math.min(item.depth, 5) * 12 + 'px' }"
            :disabled="!item.dest"
            @click="openOutline(item)"
          >
            {{ item.title }}
          </button>
        </nav>
        <div v-else-if="sidebarTab === 'outline'" class="pdf-outline-empty">
          <Icon name="List" :size="24" />
          <p>{{ loading ? "正在读取目录" : "此 PDF 没有内嵌目录" }}</p>
          <button
            v-if="ready"
            class="text-button"
            @click="sidebarTab = 'pages'"
          >
            按页码浏览
          </button>
        </div>
        <nav v-else class="pdf-page-list">
          <button
            v-for="n in pageCount"
            :key="n"
            :class="{ active: pageNumber === n }"
            @click="choosePage(n)"
          >
            <Icon name="FileText" :size="16" /><span>第 {{ n }} 页</span>
          </button>
        </nav>
      </aside>
      <section class="pdf-stage" aria-label="PDF 原文页面">
        <div ref="container" class="pdf-scroll">
          <div ref="pagesElement" class="pdfViewer"></div>
        </div>
        <div
          v-if="loading && !passwordRequired"
          class="pdf-loading"
          role="status"
        >
          <Icon name="LoaderCircle" :size="25" class="spin" />
          <p>
            正在加载 PDF{{
              progress > 0 && progress < 100 ? " · " + progress + "%" : ""
            }}
          </p>
        </div>
        <div v-if="passwordRequired" class="pdf-error">
          <form @submit.prevent="applyPassword">
            <Icon name="LockOpen" :size="26" />
            <h3>此 PDF 需要密码</h3>
            <input
              v-model="password"
              type="password"
              autofocus
              aria-label="PDF 密码"
              placeholder="输入文档密码"
              required
            />
            <p v-if="passwordError">{{ passwordError }}</p>
            <button class="button primary">打开 PDF</button>
          </form>
        </div>
        <div v-else-if="error" class="pdf-error" role="alert">
          <Icon name="FileSearch" :size="29" />
          <h3>暂时无法阅读</h3>
          <p>{{ error }}</p>
          <div>
            <button class="button" @click="retry">重新加载</button
            ><a class="button" :href="fileUrl" :download="paper.title + '.pdf'"
              >下载原文件</a
            >
          </div>
        </div>
      </section>
    </div>
    <footer class="pdf-footer">
      <span>原始 PDF · 本地阅读</span
      ><span v-if="ready"
        >第 {{ pageNumber }} / {{ pageCount }} 页 · {{ scale }}%</span
      ><span class="pdf-keyboard-hint">Ctrl + F 查找 · ← → 翻页</span>
    </footer>
  </dialog>
</template>
