<script setup>
import Icon from "./Icon.vue";
defineProps({ icon: { default: "Library" }, title: String, text: String });
</script>
<template>
  <div class="empty">
    <div class="empty-icon"><Icon :name="icon" :size="28" /></div>
    <h3>{{ title }}</h3>
    <p>{{ text }}</p>
    <slot />
  </div>
</template>
