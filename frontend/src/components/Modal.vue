<script setup>
import { ref, onMounted, onUnmounted } from "vue";
import Icon from "./Icon.vue";
defineProps({ title: String, wide: Boolean });
const emit = defineEmits(["close"]);
const dialog = ref();
let previous;
onMounted(() => {
  previous = document.activeElement;
  dialog.value.showModal();
});
onUnmounted(() => previous?.isConnected && previous.focus());
</script>
<template>
  <dialog
    ref="dialog"
    :class="['modal', { wide }]"
    @cancel.prevent="emit('close')"
    @click="
      (e) => {
        if (e.target === dialog) emit('close');
      }
    "
  >
    <div class="modal-head">
      <h2>{{ title }}</h2>
      <button class="icon-button" aria-label="关闭弹窗" @click="emit('close')">
        <Icon name="X" />
      </button>
    </div>
    <div class="modal-body"><slot /></div>
  </dialog>
</template>
