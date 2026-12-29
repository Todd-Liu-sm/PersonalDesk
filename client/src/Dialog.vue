<script setup>
import { onMounted, ref } from 'vue';
import { X } from '@lucide/vue';
defineProps({ title: String, sub: String, busy: Boolean, wide: Boolean });
const emit = defineEmits(['close']);
const el = ref();
onMounted(() => el.value.showModal());
</script>
<template>
  <dialog
    ref="el"
    class="modal"
    :class="{ wide }"
    :aria-label="title"
    @cancel.prevent="!busy && emit('close')"
    @click="
      (e) => {
        if (
          e.target === el &&
          !busy &&
          (e.clientX < el.getBoundingClientRect().left || e.clientX > el.getBoundingClientRect().right)
        )
          emit('close');
      }
    "
  >
    <header class="modal-head">
      <div>
        <h2>{{ title }}</h2>
        <p v-if="sub">{{ sub }}</p>
      </div>
      <button class="icon" :disabled="busy" aria-label="关闭" @click="emit('close')"><X /></button>
    </header>
    <section class="modal-body"><slot /></section>
    <footer v-if="$slots.actions" class="modal-actions"><slot name="actions" /></footer>
  </dialog>
</template>
