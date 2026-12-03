<script setup>
import { ref, watch, computed } from "vue";
import { useRouter } from "vue-router";
import {
  state,
  api,
  guard,
  trackJob,
  refreshLibrary,
  refreshCollections,
  notify,
  exportUrl,
} from "../store";
import Modal from "./Modal.vue";
import Icon from "./Icon.vue";
const router = useRouter(),
  busy = ref(false),
  error = ref(""),
  title = ref(""),
  text = ref(""),
  mode = ref("pdf"),
  file = ref(null),
  papers = ref([]),
  reportTopic = ref(""),
  name = ref("");
const modal = computed(() => state.modal);
watch(modal, async (m) => {
  error.value = "";
  title.value = m?.paper?.title || "";
  text.value = "";
  file.value = null;
  mode.value = "pdf";
  name.value = m?.collection?.name || "";
  papers.value = [];
  reportTopic.value = state.run?.topic || "";
  if (m && ["report", "compare"].includes(m.type)) {
    busy.value = true;
    try {
      papers.value = await Promise.all(
        state.selected.map((id) => api("/api/papers/" + id)),
      );
    } catch (e) {
      error.value = e.message;
    } finally {
      busy.value = false;
    }
  }
});
async function submit(fn) {
  busy.value = true;
  error.value = "";
  try {
    await fn();
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = false;
  }
}
function close() {
  if (!busy.value) state.modal = null;
}
async function importPaper() {
  await submit(async () => {
    let job;
    if (mode.value === "pdf") {
      if (!file.value) throw new Error("请先选择 PDF 文件");
      if (file.value.size > 20 * 1024 * 1024)
        throw new Error("PDF 文件不能超过 20 MB");
      const data = new FormData();
      data.append("file", file.value);
      data.append("title", title.value);
      if (modal.value.paper) data.append("paper_id", modal.value.paper.id);
      job = await api("/api/import/pdf", { method: "POST", body: data });
    } else
      job = await api("/api/import/text", {
        method: "POST",
        body: {
          title: title.value.trim(),
          text: text.value,
          paper_id: modal.value.paper?.id || null,
        },
      });
    await trackJob(job);
    await refreshLibrary();
    state.modal = null;
    router.push({ path: "/tasks", query: { id: job.id } });
    notify("已提交全文处理任务");
  });
}
async function saveCollection() {
  await submit(async () => {
    if (!name.value.trim()) throw new Error("请输入文献夹名称");
    await api(
      modal.value.collection
        ? "/api/tools/collections/" + modal.value.collection.id
        : "/api/collections",
      {
        method: modal.value.collection ? "PATCH" : "POST",
        body: { name: name.value.trim() },
      },
    );
    await refreshCollections();
    state.modal = null;
    notify("文献夹已保存");
  });
}
async function report() {
  await submit(async () => {
    const j = await api("/api/jobs/report", {
      method: "POST",
      body: {
        topic: reportTopic.value.trim(),
        paper_ids: papers.value.map((p) => p.id),
      },
    });
    await trackJob(j);
    state.modal = null;
    router.push({ path: "/tasks", query: { id: j.id } });
  });
}
</script>
<template>
  <Modal
    v-if="modal?.type === 'import'"
    :title="modal.paper ? '为文献导入全文' : '导入文献'"
    @close="close"
  >
    <p class="muted modal-intro">
      {{
        modal.paper
          ? modal.paper.title
          : "把论文加入工作区，开始阅读、笔记和证据问答。"
      }}
    </p>
    <div class="segmented">
      <button :class="{ active: mode === 'pdf' }" @click="mode = 'pdf'">
        PDF 文件</button
      ><button :class="{ active: mode === 'text' }" @click="mode = 'text'">
        粘贴正文
      </button>
    </div>
    <form @submit.prevent="importPaper">
      <label class="field"
        >文献标题
        <span class="optional">{{
          mode === "pdf" ? "可选，默认使用文件名" : "必填"
        }}</span><input
          v-model="title"
          :required="mode === 'text'"
          :minlength="mode === 'text' ? 2 : undefined"
          maxlength="500"
          placeholder="输入论文标题" /></label
      ><label v-if="mode === 'pdf'" class="file-drop"
        ><Icon name="UploadCloud" :size="32" /><strong>{{
          file?.name || "选择或拖入 PDF 文件"
        }}</strong
        ><span>文本型 PDF · 最大 20 MB</span
        ><input
          type="file"
          accept="application/pdf,.pdf"
          required
          @change="file = $event.target.files[0]" /></label
      ><label v-else class="field"
        >正文内容<textarea
          v-model="text"
          rows="10"
          minlength="30"
          maxlength="1500000"
          required
          placeholder="粘贴论文正文，至少 30 个字符"
        ></textarea>
      </label>
      <p v-if="error" class="inline-error" role="alert">{{ error }}</p>
      <div class="modal-footer">
        <button type="button" class="button" :disabled="busy" @click="close">
          取消</button
        ><button class="button primary" :disabled="busy">
          <Icon
            :name="busy ? 'LoaderCircle' : 'ArrowUpRight'"
            :class="{ spin: busy }"
          />{{ busy ? "正在导入" : "导入并建立索引" }}
        </button>
      </div>
    </form>
  </Modal>
  <Modal
    v-else-if="modal?.type === 'collection'"
    :title="modal.collection ? '重命名文献夹' : '新建文献夹'"
    @close="close"
    ><form @submit.prevent="saveCollection">
      <label class="field"
        >文献夹名称<input
          v-model="name"
          autofocus
          required
          maxlength="80"
          placeholder="例如：交通流量预测"
      /></label>
      <p v-if="error" class="inline-error">{{ error }}</p>
      <div class="modal-footer">
        <button type="button" class="button" @click="close">取消</button
        ><button class="button primary" :disabled="busy">保存文献夹</button>
      </div>
    </form></Modal
  >
  <Modal
    v-else-if="modal?.type === 'report'"
    title="生成调研报告"
    @close="close"
    ><p class="muted modal-intro">
      基于选中的
      {{ papers.length }}
      篇文献生成带证据引用的报告。任务在后台运行，可在任务页查看和继续。
    </p>
    <form @submit.prevent="report">
      <label class="field"
        >调研主题<input
          v-model="reportTopic"
          required
          minlength="2"
          maxlength="1000"
          placeholder="例如：时空图神经网络的研究进展与评估方法"
      /></label>
      <ol class="selected-paper-list">
        <li v-for="p in papers" :key="p.id">
          {{ p.title
          }}<span class="badge">{{
            p.document ? "全文已入库" : "仅摘要"
          }}</span>
        </li>
      </ol>
      <p class="callout">
        {{
          state.settings.GENERATION_MODE === "local"
            ? "使用本地 Qwen 生成报告。"
            : "使用已配置的报告模型；未单独设置时使用默认 API 模型。"
        }}
      </p>
      <p v-if="error" class="inline-error">{{ error }}</p>
      <div class="modal-footer">
        <button type="button" class="button" @click="close">取消</button
        ><button
          class="button primary"
          :disabled="busy || !papers.length || papers.length > 12"
        >
          <Icon name="Sparkles" />开始调研
        </button>
      </div>
    </form></Modal
  >
  <Modal
    v-else-if="modal?.type === 'compare'"
    title="论文对照"
    wide
    @close="close"
    ><p class="muted modal-intro">对比所选文献的研究内容、来源和阅读笔记。</p>
    <p v-if="error" class="inline-error">{{ error }}</p>
    <div v-if="busy" class="loading">
      <Icon name="LoaderCircle" class="spin" />正在读取文献
    </div>
    <div class="comparison-scroll">
      <table class="comparison-table">
        <thead>
          <tr>
            <th>信息</th>
            <th v-for="p in papers" :key="p.id">{{ p.title }}</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="[key, label] in [
              ['year', '发表年份'],
              ['authors', '作者'],
              ['venue', '发表来源'],
              ['citation_count', '引用次数'],
              ['abstract', '摘要'],
            ]"
            :key="key"
          >
            <th>{{ label }}</th>
            <td v-for="p in papers" :key="p.id">
              {{ Array.isArray(p[key]) ? p[key].join(", ") : (p[key] ?? "—") }}
            </td>
          </tr>
          <tr>
            <th>全文与阅读状态</th>
            <td v-for="p in papers" :key="p.id">
              {{
                p.document
                  ? "已入库 · " + p.document.pages + " 页"
                  : "未导入全文"
              }}<br />{{
                { unread: "未读", reading: "在读", read: "已读" }[
                  p.meta?.reading_status
                ] || "未读"
              }}
            </td>
          </tr>
          <tr>
            <th>笔记</th>
            <td v-for="p in papers" :key="p.id">
              {{ p.meta?.notes || "暂无笔记" }}
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div class="modal-footer">
      <a
        :href="
          '/api/tools/comparison?ids=' +
          encodeURIComponent(papers.map((p) => p.id).join(','))
        "
        class="button primary"
        ><Icon name="Download" />导出 Markdown</a
      >
    </div></Modal
  >
</template>
