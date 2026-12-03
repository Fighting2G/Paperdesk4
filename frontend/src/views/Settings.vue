<script setup>
import { reactive, ref, watch, computed } from "vue";
import { state, api, notify } from "../store";
import Icon from "../components/Icon.vue";
const fields = [
  "GENERATION_MODE",
  "LLM_BASE_URL",
  "LLM_MODEL",
  "LLM_API_KEY",
  "SEARCH_MODEL",
  "READ_MODEL",
  "WRITE_MODEL",
  "EMBEDDING_BASE_URL",
  "EMBEDDING_MODEL",
  "EMBEDDING_API_KEY",
  "OPENALEX_API_KEY",
  "SEMANTIC_SCHOLAR_API_KEY",
];
const form = reactive({}),
  dirty = ref(false),
  saving = ref(false),
  testing = ref(false),
  error = ref(""),
  testResult = ref(null),
  showKeys = ref(false),
  hydrating = ref(false);
function hydrate(s) {
  hydrating.value = true;
  for (const k of fields)
    form[k] = k.endsWith("API_KEY")
      ? ""
      : s[k] || (k === "GENERATION_MODE" ? "api" : "");
  dirty.value = false;
  queueMicrotask(() => {
    hydrating.value = false;
  });
}
watch(
  () => state.settings,
  (s) => hydrate(s),
  { immediate: true },
);
watch(
  form,
  () => {
    if (!hydrating.value) {
      dirty.value = true;
      testResult.value = null;
    }
  },
  { deep: true, flush: "sync" },
);
const configured = computed(() => state.settings.model_configured);
const presets = {
  deepseek: {
    LLM_BASE_URL: "https://api.deepseek.com",
    LLM_MODEL: "deepseek-chat",
  },
  bailian: {
    LLM_BASE_URL: "https://dashscope.aliyuncs.com/compatible-mode/v1",
    LLM_MODEL: "qwen-plus",
  },
};
function preset(name) {
  Object.assign(form, presets[name]);
  form.GENERATION_MODE = "api";
  form.READ_MODEL = "";
  form.WRITE_MODEL = "";
}
async function save() {
  saving.value = true;
  error.value = "";
  try {
    const s = await api("/api/settings", { method: "PUT", body: { ...form } });
    state.settings = s;
    hydrate(s);
    notify("模型与数据源配置已保存，新任务将使用此配置");
    return true;
  } catch (e) {
    error.value = e.message;
    return false;
  } finally {
    saving.value = false;
  }
}
async function test() {
  testing.value = true;
  error.value = "";
  testResult.value = null;
  try {
    if (dirty.value && !(await save())) return;
    const r = await api("/api/settings/test", { method: "POST" });
    testResult.value = r;
    if (!r.ok)
      error.value =
        "模型已响应，但未通过结构化结果校验；请确认模型支持工具调用。";
  } catch (e) {
    error.value = e.message;
  } finally {
    testing.value = false;
  }
}
</script>
<template>
  <div class="standard-page settings-page">
    <div class="page-heading">
      <div>
        <h1>模型与数据源</h1>
        <p>配置检索规划、全文问答和报告写作使用的模型。</p>
      </div>
      <span :class="['config-status', { configured }]"
        ><i></i>{{ configured ? "生成 API 已配置" : "等待配置生成 API" }}</span
      >
    </div>
    <div class="settings-layout">
      <form class="settings-main" @submit.prevent="save">
        <section class="settings-card">
          <div class="settings-card-head">
            <div>
              <h2>全文问答与调研报告</h2>
              <p>选择阅读分析与报告写作使用的模型来源。</p>
            </div>
          </div>
          <div class="model-options">
            <label
              :class="[
                'model-option',
                { selected: form.GENERATION_MODE === 'api' },
              ]"
              ><input
                v-model="form.GENERATION_MODE"
                type="radio"
                value="api" /><Icon name="Cloud" :size="24" /><strong
                >在线 API</strong
              ><span>DeepSeek、百炼或其他兼容接口</span
              ><Icon
                v-if="form.GENERATION_MODE === 'api'"
                class="model-selected"
                name="CircleCheck"
                :size="18" /></label
            ><label
              :class="[
                'model-option',
                { selected: form.GENERATION_MODE === 'local' },
              ]"
              ><input
                v-model="form.GENERATION_MODE"
                type="radio"
                value="local"
                :disabled="!state.settings.local_model_available" /><Icon
                name="Monitor"
                :size="24" /><strong>本地 Qwen</strong
              ><span>{{
                state.settings.local_model_available
                  ? "已检测到模型与微调权重"
                  : "未找到本地模型文件"
              }}</span
              ><Icon
                v-if="form.GENERATION_MODE === 'local'"
                class="model-selected"
                name="CircleCheck"
                :size="18"
            /></label>
          </div>
          <div v-if="form.GENERATION_MODE === 'local'" class="callout">
            <Icon name="Info" :size="17" /><span
              >问答和报告将使用本地模型，需通过已安装 CUDA 依赖的 Python
              环境启动。检索规划仍使用本地微调模型。</span
            >
          </div>
          <template v-else
            ><div class="preset-row">
              <span>快捷填写</span
              ><button
                type="button"
                class="preset-chip"
                @click="preset('deepseek')"
              >
                DeepSeek</button
              ><button
                type="button"
                class="preset-chip"
                @click="preset('bailian')"
              >
                阿里云百炼</button
              ><span class="muted">填写后仍需提供自己的密钥</span>
            </div>
            <div class="form-grid">
              <label class="field"
                >接口地址<input
                  v-model="form.LLM_BASE_URL"
                  type="url"
                  placeholder="https://api.deepseek.com"
                  maxlength="4000"
                  autocomplete="off" /></label
              ><label class="field"
                >默认模型<input
                  v-model="form.LLM_MODEL"
                  placeholder="deepseek-chat"
                  maxlength="4000" /></label
              ><label class="field full"
                >API 密钥
                <span
                  v-if="state.settings.LLM_API_KEY_configured"
                  class="field-status"
                  >已保存 · 留空保留</span
                >
                <div class="password-field">
                  <input
                    v-model="form.LLM_API_KEY"
                    :type="showKeys ? 'text' : 'password'"
                    :placeholder="
                      state.settings.LLM_API_KEY_configured
                        ? '已设置，留空保留原密钥'
                        : '粘贴你的 API Key'
                    "
                    autocomplete="new-password"
                    maxlength="4000"
                  /><button
                    type="button"
                    class="icon-button"
                    :aria-label="showKeys ? '隐藏密钥' : '显示密钥'"
                    @click="showKeys = !showKeys"
                  >
                    <Icon :name="showKeys ? 'EyeOff' : 'Eye'" :size="17" />
                  </button></div></label
              ><label class="field"
                >阅读分析模型 <span class="optional">可选</span
                ><input
                  v-model="form.READ_MODEL"
                  placeholder="留空使用默认模型" /></label
              ><label class="field"
                >报告写作模型 <span class="optional">可选</span
                ><input
                  v-model="form.WRITE_MODEL"
                  placeholder="留空使用默认模型"
              /></label>
            </div>
            <p class="field-hint">
              需要支持 Chat Completions
              和结构化工具输出的兼容接口。不同阶段的模型共用上方接口地址和密钥。
            </p></template
          >
        </section>
        <section class="settings-card">
          <div class="settings-card-head">
            <span class="tool-icon amber"
              ><Icon name="ScanSearch" :size="22"
            /></span>
            <div>
              <h2>检索规划</h2>
              <p>将中文研究需求转换为英文关键词、年份与排除词。</p>
            </div>
          </div>
          <div class="planner-status">
            <Icon
              :name="
                state.settings.local_model_available ? 'MonitorCheck' : 'Cloud'
              "
              :size="24"
            />
            <div>
              <strong>{{
                state.settings.local_model_available
                  ? "优先使用本地微调 Qwen3-1.7B"
                  : "使用生成 API 规划检索"
              }}</strong>
              <p>
                {{
                  state.settings.local_model_available
                    ? "系统已检测到本地模型；此路由独立于上方的问答与报告模型。"
                    : "未准备本地模型时，使用配置的生成 API；未配置则直接按关键词搜索。"
                }}
              </p>
            </div>
            <span
              v-if="state.settings.local_model_available"
              class="badge green"
              >已检测</span
            >
          </div>
          <label class="field"
            >API 检索规划模型 <span class="optional">可选</span
            ><input
              v-model="form.SEARCH_MODEL"
              placeholder="无本地模型时使用；留空跟随默认模型"
          /></label>
          <p class="field-hint">
            在检索页手动填写英文检索词时，将直接使用该检索词。
          </p>
        </section>
        <section class="settings-card">
          <div class="settings-card-head">
            <span class="tool-icon blue"
              ><Icon name="Network" :size="22"
            /></span>
            <div>
              <h2>全文向量检索</h2>
              <p>可选 · 为已入库的正文提供语义检索能力。</p>
            </div>
          </div>
          <div class="form-grid">
            <label class="field"
              >嵌入接口地址<input
                v-model="form.EMBEDDING_BASE_URL"
                type="url"
                placeholder="https://…/v1" /></label
            ><label class="field"
              >嵌入模型<input
                v-model="form.EMBEDDING_MODEL"
                placeholder="服务提供的 embedding 模型名称" /></label
            ><label class="field full"
              >嵌入 API 密钥<input
                v-model="form.EMBEDDING_API_KEY"
                :type="showKeys ? 'text' : 'password'"
                :placeholder="
                  state.settings.EMBEDDING_API_KEY_configured
                    ? '已设置，留空保留'
                    : '可选，未设置时使用 BM25'
                "
                autocomplete="new-password"
            /></label>
          </div>
          <p class="field-hint">
            配置后新导入的全文会建立向量索引。已有文献可在「全文」页点击重建索引。论文列表中的本地
            BGE 排序由服务端模型路径配置。
          </p>
        </section>
        <section class="settings-card">
          <div class="settings-card-head">
            <span class="tool-icon"><Icon name="Globe" :size="22" /></span>
            <div>
              <h2>学术数据源</h2>
              <p>可选 · 按数据源要求提供访问密钥。</p>
            </div>
          </div>
          <div class="form-grid">
            <label class="field"
              >OpenAlex API Key<input
                v-model="form.OPENALEX_API_KEY"
                :type="showKeys ? 'text' : 'password'"
                :placeholder="
                  state.settings.OPENALEX_API_KEY_configured
                    ? '已设置，留空保留'
                    : '尚未设置'
                "
                autocomplete="new-password" /></label
            ><label class="field"
              >Semantic Scholar API Key<input
                v-model="form.SEMANTIC_SCHOLAR_API_KEY"
                :type="showKeys ? 'text' : 'password'"
                :placeholder="
                  state.settings.SEMANTIC_SCHOLAR_API_KEY_configured
                    ? '已设置，留空保留'
                    : '尚未设置'
                "
                autocomplete="new-password"
            /></label>
          </div>
          <p class="field-hint">
            arXiv 无需 API Key。来源请求失败时，可在检索执行记录中查看具体情况。
          </p>
        </section>
        <div class="settings-save">
          <div>
            <Icon name="ShieldCheck" :size="17" /><span>{{
              dirty
                ? "有尚未保存的修改"
                : "配置保存在本机，密钥不会回显到浏览器。"
            }}</span>
          </div>
          <button
            type="button"
            class="button"
            :disabled="saving || testing"
            @click="test"
          >
            <Icon
              :name="testing ? 'LoaderCircle' : 'PlugZap'"
              :class="{ spin: testing }"
              :size="16"
            />{{ testing ? "正在测试" : "保存并测试连接" }}</button
          ><button class="button primary" :disabled="saving || testing">
            <Icon
              :name="saving ? 'LoaderCircle' : 'Save'"
              :class="{ spin: saving }"
              :size="16"
            />{{ saving ? "正在保存" : "保存配置" }}
          </button>
        </div>
        <p v-if="error" class="callout error" role="alert">{{ error }}</p>
        <p v-if="testResult?.ok" class="callout success" role="status">
          <Icon name="CircleCheck" :size="18" />模型连接与结构化输出测试通过 ·
          {{ testResult.usage?.model
          }}<template v-if="testResult.write_usage">
            / {{ testResult.write_usage.model }}</template
          >
        </p>
      </form>
      <aside class="settings-guide">
        <h3>模型使用说明</h3>
        <p>检索规划与阅读分析分别配置，保存后应用于新任务。</p>
        <div class="routing-step">
          <div>
            <strong>检索规划</strong>
            <p>
              {{
                state.settings.local_model_available
                  ? "优先使用本地 Qwen3-1.7B"
                  : "使用生成 API 或关键词检索"
              }}
            </p>
          </div>
        </div>
        <div class="routing-step">
          <div>
            <strong>检索与排序</strong>
            <p>学术来源 + BM25 / BGE</p>
          </div>
        </div>
        <div class="routing-step">
          <div>
            <strong>阅读与写作</strong>
            <p>
              {{
                form.GENERATION_MODE === "local"
                  ? "本地 Qwen"
                  : form.LLM_MODEL || "尚未设置 API 模型"
              }}
            </p>
          </div>
        </div>
        <div class="guide-note">
          <Icon name="Info" :size="16" />
          <p>
            保存配置后，新建任务会使用新的模型。旧任务结果保留原样，可在任务详情中重新运行。
          </p>
        </div>
      </aside>
    </div>
  </div>
</template>
