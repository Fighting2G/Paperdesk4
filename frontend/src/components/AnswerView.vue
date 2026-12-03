<script setup>
import { ref, nextTick, watch } from "vue";
import { useRouter } from "vue-router";
import {
  guard,
  locateEvidence,
  openEvidencePdf,
  api,
  state,
  isPdf,
} from "../store";
import Icon from "./Icon.vue";
const props = defineProps({ answer: Object });
const pdfIds = ref([]);
let evidenceVersion = 0;
watch(
  () => props.answer.evidence,
  async (evidence) => {
    const version = ++evidenceVersion;
    const ids = [
      ...new Set(
        (evidence || [])
          .filter((e) => e.basis === "fulltext" && e.page)
          .map((e) => e.paper_id),
      ),
    ];
    const papers = await Promise.allSettled(
      ids.map((id) => {
        const known = [
          state.paper,
          ...state.library,
          ...(state.run?.papers || []),
        ].find((p) => p?.id === id);
        return known || api("/api/papers/" + id);
      }),
    );
    if (version === evidenceVersion)
      pdfIds.value = papers
        .filter((p) => p.status === "fulfilled" && isPdf(p.value))
        .map((p) => p.value.id);
  },
  { immediate: true },
);
const router = useRouter(),
  expanded = ref(false),
  selected = ref(""),
  root = ref();
async function cite(id) {
  expanded.value = true;
  selected.value = id;
  await nextTick();
  [...root.value.querySelectorAll("[data-evidence]")]
    .find((e) => e.dataset.evidence === id)
    ?.scrollIntoView({ block: "nearest", behavior: "smooth" });
}
</script>
<template>
  <div ref="root" class="answer-view">
    <div class="answer-heading">
      <span class="answer-mark"><Icon name="Sparkles" :size="16" /></span
      ><strong>{{ answer.question || "基于证据的回答" }}</strong>
    </div>
    <div
      v-for="(claim, i) in answer.claims || []"
      :key="i"
      class="answer-claim"
    >
      {{ claim.text }}
      <button
        v-for="id in claim.evidence_ids || []"
        :key="id"
        class="citation"
        @click="cite(id)"
      >
        E{{ (answer.evidence || []).findIndex((e) => e.id === id) + 1 }}
      </button>
    </div>
    <p v-if="answer.limitations" class="callout">{{ answer.limitations }}</p>
    <p v-for="w in answer.warnings || []" :key="w" class="callout warning">
      {{ w }}
    </p>
    <button
      class="evidence-toggle"
      :aria-expanded="expanded"
      @click="expanded = !expanded"
    >
      <Icon :name="expanded ? 'ChevronDown' : 'ChevronRight'" :size="15" /><Icon
        name="Quote"
        :size="14"
      />原文证据 · {{ answer.evidence?.length || 0 }} 条<span>{{
        answer.retrieval_mode
      }}</span>
    </button>
    <div
      v-if="expanded || answer.mode === 'evidence_only'"
      class="evidence-list"
    >
      <article
        v-for="(e, i) in answer.evidence || []"
        :key="e.id"
        :data-evidence="e.id"
        :class="['evidence-card', { highlight: selected === e.id }]"
      >
        <div class="evidence-head">
          <b>E{{ i + 1 }}</b
          ><span>{{
            e.page
              ? "第 " + e.page + " 页"
              : e.basis === "abstract"
                ? "论文摘要"
                : "导入正文"
          }}</span>
        </div>
        <h4 v-if="e.title">{{ e.title }}</h4>
        <p>{{ e.text }}</p>
        <button
          v-if="e.basis === 'fulltext'"
          class="text-button"
          @click="guard(() => locateEvidence(e, router))"
        >
          在全文中定位<Icon name="ArrowUpRight" :size="13" />
        </button>
        <button
          v-if="e.basis === 'fulltext' && e.page && pdfIds.includes(e.paper_id)"
          class="text-button evidence-pdf-link"
          @click="guard(() => openEvidencePdf(e))"
        >
          <Icon name="BookOpen" :size="13" />PDF 第 {{ e.page }} 页
        </button>
      </article>
    </div>
    <p v-if="answer.usage?.model" class="usage">
      {{ answer.usage.model
      }}<template v-if="answer.usage.input_tokens">
        · Token {{ answer.usage.input_tokens }} 输入 /
        {{ answer.usage.output_tokens }} 输出</template
      >
    </p>
  </div>
</template>
