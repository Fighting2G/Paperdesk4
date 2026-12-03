<script setup>
import { ref, computed, onMounted } from "vue";
import { useRouter } from "vue-router";
import { state, guard, refreshRuns, openRun } from "../store";
import Icon from "../components/Icon.vue";
import Empty from "../components/Empty.vue";
const query = ref(""),
  router = useRouter(),
  list = computed(() =>
    state.runs.filter((r) =>
      r.topic.toLowerCase().includes(query.value.toLowerCase()),
    ),
  );
onMounted(() => guard(refreshRuns));
async function open(id) {
  await openRun(id);
  router.push("/search");
}
</script>
<template>
  <div class="standard-page history-page">
    <div class="page-heading">
      <div>
        <h1>检索历史</h1>
        <p>查看历史检索条件和已保存的结果。</p>
      </div>
      <span class="large-stat"
        >{{ state.runs.length }}<small>次检索记录</small></span
      >
    </div>
    <div class="history-toolbar">
      <h2>最近检索</h2>
      <div class="filter-input">
        <Icon name="Search" :size="16" /><input
          v-model="query"
          placeholder="搜索研究主题"
          aria-label="搜索检索历史"
        />
      </div>
    </div>
    <div v-if="list.length" class="history-grid">
      <button
        v-for="(r, i) in list"
        :key="r.id"
        class="history-card"
        @click="guard(() => open(r.id))"
      >
        <div class="row-between">
          <span class="history-index">{{
            String(i + 1).padStart(2, "0")
          }}</span><Icon name="ArrowUpRight" :size="20" />
        </div>
        <h3>{{ r.topic }}</h3>
        <p>
          <Icon name="Files" :size="15" />{{ r.count }} 篇文献<span
            >打开检索记录</span
          >
        </p>
      </button>
    </div>
    <Empty
      v-else
      icon="History"
      :title="query ? '没有匹配的检索记录' : '还没有检索记录'"
      text="每次检索结果都会保存在本地，方便你回来查找。"
      ><RouterLink class="button primary" to="/search"
        >开始一次检索<Icon name="ArrowUpRight" :size="16" /></RouterLink
    ></Empty>
  </div>
</template>
