<script setup>
import { ref } from "vue";
import { state, api, refreshLibrary, notify, exportUrl } from "../store";
import Icon from "../components/Icon.vue";
import Modal from "../components/Modal.vue";
const identifier = ref(""),
  format = ref("bib"),
  text = ref(""),
  busy = ref(""),
  error = ref(""),
  preview = ref(null),
  selected = ref([]);
async function parse(type) {
  busy.value = type;
  error.value = "";
  try {
    preview.value = await api(
      type === "resolve"
        ? "/api/tools/resolve"
        : "/api/tools/bibliography/preview",
      {
        method: "POST",
        body:
          type === "resolve"
            ? { value: identifier.value }
            : { format: format.value, text: text.value },
      },
    );
    selected.value = preview.value.papers.map((p) => p.id);
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = "";
  }
}
async function upload(e) {
  const file = e.target.files[0];
  if (!file) return;
  if (file.size > 2000000) {
    error.value = "引用文件不能超过 2 MB";
    return;
  }
  text.value = await file.text();
  format.value = file.name.toLowerCase().endsWith(".ris") ? "ris" : "bib";
}
async function commit() {
  busy.value = "commit";
  error.value = "";
  try {
    const r = await api("/api/tools/imports/" + preview.value.id + "/commit", {
      method: "POST",
      body: { paper_ids: selected.value },
    });
    await refreshLibrary();
    preview.value = null;
    notify(`已导入 ${r.imported} 篇，关联重复记录 ${r.duplicates} 篇`);
  } catch (e) {
    error.value = e.message;
  } finally {
    busy.value = "";
  }
}
</script>
<template>
  <div class="standard-page tools-page">
    <div class="page-heading">
      <div>
        <h1>实用工具</h1>
        <p>导入引用、整理文献夹与备份工作区。</p>
      </div>
    </div>
    <p v-if="error && !preview" class="callout error" role="alert">
      {{ error }}
    </p>
    <div class="tool-grid">
      <section class="tool-card">
        <span class="tool-icon"><Icon name="Link2" :size="23" /></span>
        <h2>通过编号收录</h2>
        <p>粘贴 DOI 或 arXiv 编号，获取真实来源元数据，确认后加入文献库。</p>
        <form @submit.prevent="parse('resolve')">
          <label class="field"
            >DOI / arXiv 编号<input
              v-model="identifier"
              minlength="3"
              maxlength="500"
              required
              placeholder="10.1038/… 或 2401.12345" /></label
          ><button class="button primary" :disabled="!!busy">
            <Icon
              :name="busy === 'resolve' ? 'LoaderCircle' : 'ScanSearch'"
              :class="{ spin: busy === 'resolve' }"
              :size="16"
            />{{ busy === "resolve" ? "正在获取" : "解析并预览" }}
          </button>
        </form>
      </section>
      <section class="tool-card">
        <span class="tool-icon amber"
          ><Icon name="FileInput" :size="23"
        /></span>
        <h2>引用库迁移</h2>
        <p>
          导入 BibTeX / RIS 引用，与 Zotero 等工具交换资料，入库前可预览和去重。
        </p>
        <div class="row-between bibliography-file">
          <select v-model="format" aria-label="引用文件格式">
            <option value="bib">BibTeX (.bib)</option>
            <option value="ris">RIS (.ris)</option></select
          ><label class="button small"
            ><Icon name="Upload" :size="14" />选择文件<input
              type="file"
              class="sr-only"
              accept=".bib,.ris"
              @change="upload"
          /></label>
        </div>
        <form @submit.prevent="parse('bib')">
          <label class="field"
            ><span class="sr-only">引用内容</span
            ><textarea
              v-model="text"
              rows="4"
              minlength="10"
              maxlength="2000000"
              required
              placeholder="粘贴引用内容，或选择引用文件…"
            ></textarea></label
          ><button class="button" :disabled="!!busy">
            <Icon
              :name="busy === 'bib' ? 'LoaderCircle' : 'Files'"
              :class="{ spin: busy === 'bib' }"
              :size="16"
            />预览引用条目
          </button>
        </form>
      </section>
      <section class="tool-card export-tool">
        <span class="tool-icon"><Icon name="Download" :size="23" /></span>
        <h2>导出研究资料</h2>
        <p>
          {{
            state.selected.length
              ? "导出当前选中的 " + state.selected.length + " 篇文献。"
              : "未勾选文献时，导出整个收藏库。"
          }}阅读清单包含笔记与标签。
        </p>
        <div class="export-grid">
          <a
            v-for="[f, n] in [
              ['bib', 'BibTeX'],
              ['ris', 'RIS'],
              ['json', 'JSON'],
              ['csl', 'CSL-JSON'],
              ['md', 'Markdown 阅读清单'],
            ]"
            :key="f"
            :href="exportUrl(f)"
            class="button"
            ><Icon name="FileDown" :size="16" />{{ n
            }}<Icon name="ArrowDownRight" :size="14"
          /></a>
        </div>
      </section>
      <section class="tool-card backup-tool">
        <span class="tool-icon blue"
          ><Icon name="DatabaseBackup" :size="23"
        /></span>
        <h2>工作区备份</h2>
        <p>下载本地数据库和已入库的全文附件，保存你的收藏、笔记与研究记录。</p>
        <div class="backup-detail">
          <Icon name="ShieldCheck" :size="18" /><span
            >备份不包含 API 密钥、本地模型和未提交草稿。超过 256 MB
            时请停止服务后复制 data 文件夹。</span
          >
        </div>
        <a class="button" href="/api/tools/backup"
          ><Icon name="Download" :size="16" />下载工作区备份</a
        >
      </section>
    </div>
    <section class="collection-manager">
      <div>
        <h2>管理文献夹</h2>
        <p class="muted">按课题组织文献，在文献列表或阅读笔记中调整归属。</p>
      </div>
      <button
        class="button small"
        @click="state.modal = { type: 'collection' }"
      >
        <Icon name="Plus" :size="16" />新建文献夹
      </button>
      <div class="collection-chips">
        <button
          v-for="c in state.collections"
          :key="c.id"
          @click="state.modal = { type: 'collection', collection: c }"
        >
          <Icon name="Folder" :size="16" />{{ c.name
          }}<Icon name="Pencil" :size="13" /></button
        ><span v-if="!state.collections.length" class="muted"
          >还没有文献夹</span
        >
      </div>
    </section>
    <Modal
      v-if="preview"
      title="确认导入条目"
      wide
      @close="busy !== 'commit' && (preview = null)"
      ><p class="muted modal-intro">
        确认需要收录的文献，已存在的条目将按标识关联。
      </p>
      <p v-for="w in preview.warnings" :key="w" class="callout warning">
        {{ w }}
      </p>
      <label v-for="p in preview.papers" :key="p.id" class="import-preview-item"
        ><input type="checkbox" v-model="selected" :value="p.id" /><span
          ><strong>{{ p.title }}</strong
          ><small
            >{{ p.year || "年份未知" }} ·
            {{ p.authors?.join(", ") || "作者待补充" }}</small
          ></span
        ></label
      >
      <p v-if="error" class="inline-error">{{ error }}</p>
      <div class="modal-footer">
        <button
          class="button"
          :disabled="busy === 'commit'"
          @click="preview = null"
        >
          取消</button
        ><button
          class="button primary"
          :disabled="!selected.length || !!busy"
          @click="commit"
        >
          <Icon name="LibraryBig" :size="17" />导入 {{ selected.length }} 篇
        </button>
      </div></Modal
    >
  </div>
</template>
