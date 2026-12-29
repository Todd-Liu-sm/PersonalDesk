<script setup>
import { onMounted, ref, watch } from 'vue';
import { Inbox, Copy, Check, RefreshCw, LoaderCircle } from '@lucide/vue';
import Dialog from './Dialog.vue';
import { api, explain, dateText } from './api.js';
const props = defineProps({ base: String, screen: Object });
const emit = defineEmits(['close']);
const data = ref(null),
  error = ref(''),
  copied = ref(false),
  busy = ref(false);
const state = { ok: '已接收', failed: '未接收', review: '待核对', same: '未重复导入' };
let seq = 0;
async function refresh(enabled) {
  const call = ++seq;
  if (enabled !== undefined) busy.value = true;
  error.value = '';
  try {
    const res = await api(props.base + '/inbox', enabled === undefined ? undefined : { enabled });
    if (call === seq) data.value = res;
  } catch (e) {
    error.value = explain(e);
  } finally {
    if (enabled !== undefined) busy.value = false;
  }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(data.value.path);
    copied.value = true;
  } catch {
    error.value = '请手动复制目录路径。';
  }
}
onMounted(() => refresh());
watch(
  () => props.screen.rev,
  () => refresh(),
);
</script>
<template>
  <Dialog title="自动收件" :sub="screen.library.name + ' · 本机专用目录'" :busy="busy" @close="emit('close')">
    <template v-if="data">
      <div class="feature">
        <Inbox />
        <div>
          <h3>{{ data.running ? '正在接收文件' : data.enabled ? '收件已暂停' : '尚未开启' }}</h3>
          <p>让其他应用把导出文件放进这个目录。藏页运行时会接收稳定的版本，重启后补收。</p>
        </div>
      </div>
      <div v-if="data.alert" class="error">{{ data.alert }}</div>
      <div class="path-box">
        <code>{{ data.path }}</code>
        <button v-if="data.enabled" class="link" @click="copy">
          <Check v-if="copied" /><Copy v-else />{{ copied ? '已复制' : '复制路径' }}
        </button>
      </div>
      <div class="notice" :class="{ warn: !data.enabled }">
        <div>
          开启即允许读取该目录当前和后续的 MD、TXT、JSON、JSONL 和支持的
          ZIP。不会扫描子文件夹。请不要放入无关资料或密钥。
        </div>
      </div>
      <p class="hint">
        仅使用“本机收件夹”这个来源别名。同名文件或相同 ID
        的对话会产生新版本，已授权跟随更新的智能体也能读取。移走文件不会删除库内原件。建议先写入临时文件，再改成正式文件名。
      </p>
      <div v-if="data.receipts.length" class="section-label">
        <h3>最近接收</h3>
        <button class="link" @click="refresh()"><RefreshCw />刷新</button>
      </div>
      <div class="receipt" v-for="receipt in data.receipts" :key="receipt.name">
        <div>
          <strong>{{ receipt.name }}</strong><span :class="{ warning: receipt.state === 'failed' }">{{
            state[receipt.state]
          }}</span>
        </div>
        <small>{{ dateText(receipt.at, true) }} · {{ receipt.reason }}</small>
      </div>
    </template>
    <p v-if="error" class="error">{{ error }}</p>
    <template #actions>
      <button class="btn" :disabled="busy" @click="emit('close')">关闭</button>
      <button
        class="btn"
        :class="data.enabled ? 'danger' : 'primary'"
        v-if="data"
        :disabled="busy"
        @click="refresh(!data.enabled)"
      >
        <LoaderCircle v-if="busy" class="spin" />{{ data.enabled ? '停止自动收件' : '创建并开启收件夹' }}
      </button>
    </template>
  </Dialog>
</template>
