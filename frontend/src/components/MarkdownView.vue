<script setup>
import { computed } from "vue";
const props = defineProps({
  text: { type: String, default: "" },
  evidence: { type: Array, default: () => [] },
});
const emit = defineEmits(["evidence"]);
const blocks = computed(() => {
  let code = false;
  return props.text.split("\n").map((line) => {
    if (line.startsWith("```")) {
      code = !code;
      return { type: "fence", text: line.slice(3) };
    }
    if (code) return { type: "code", text: line };
    const h = line.match(/^(#{1,6})\s+(.*)/);
    if (h) return { type: "h" + Math.min(h[1].length, 4), text: h[2] };
    if (/^[-*]\s/.test(line)) return { type: "li", text: line.slice(2) };
    if (/^>\s?/.test(line))
      return { type: "blockquote", text: line.replace(/^>\s?/, "") };
    if (/^---+$/.test(line)) return { type: "hr", text: "" };
    return { type: "p", text: line };
  });
});
function parts(s) {
  return s.split(/(\[E\d+\]|\*\*[^*]+\*\*)/g).map((text) => ({
    text,
    citation: /^\[E\d+\]$/.test(text),
    bold: text.startsWith("**") && text.endsWith("**"),
  }));
}
</script>
<template>
  <div class="markdown-view">
    <template v-for="(b, i) in blocks" :key="i"
      ><hr v-if="b.type === 'hr'" />
      <div v-else-if="b.type === 'fence'" class="code-fence">{{ b.text }}</div>
      <pre v-else-if="b.type === 'code'">{{ b.text }}</pre>
      <component
        :is="b.type === 'li' ? 'div' : b.type"
        v-else
        :class="{ 'markdown-li': b.type === 'li' }"
        ><template v-for="(p, j) in parts(b.text)" :key="j"
          ><button
            v-if="p.citation && evidence[Number(p.text.match(/\d+/)[0]) - 1]"
            class="citation"
            @click="
              emit('evidence', evidence[Number(p.text.match(/\d+/)[0]) - 1])
            "
          >
            {{ p.text.slice(1, -1) }}</button
          ><strong v-else-if="p.bold">{{ p.text.slice(2, -2) }}</strong
          ><template v-else>{{ p.text }}</template></template
        ></component
      ></template
    >
  </div>
</template>
