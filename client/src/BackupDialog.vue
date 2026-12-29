<script setup>
import { ref } from 'vue';
import {
  LoaderCircle,
  PackageOpen,
  Download,
  FileArchive,
  ShieldCheck,
  ArrowRight,
  AlertTriangle,
} from '@lucide/vue';
import Dialog from './Dialog.vue';
import { api, download, explain, sizeText, backupName } from './api.js';
const props = defineProps({ base: String, screen: Object });
const emit = defineEmits(['close', 'choose']);
const page = ref('export'),
  file = ref(null),
  name = ref(props.screen.library.name + ' · 恢复'),
  input = ref();
const stats = props.screen.counts;
const busy = ref(false),
  message = ref(''),
  error = ref(''),
  result = ref(null);
function switchPage(p) {
  page.value = p;
  message.value = '';
  error.value = '';
}
async function backup() {
  message.value = '';
  error.value = '';
  busy.value = true;
  try {
    if (await download(props.base + '/export', backupName(props.screen.library.name), true))
      message.value = '迁移包已生成并校验。请确认保存完成，再用“恢复新库”检验副本。';
  } catch (e) {
    error.value = explain(e);
  } finally {
    busy.value = false;
  }
}
async function restore() {
  message.value = '';
  error.value = '';
  busy.value = true;
  const data = new FormData();
  data.append('file', file.value);
  data.append('name', name.value);
  try {
    result.value = await api('/api/restore', data);
  } catch (e) {
    error.value = explain(e);
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <Dialog title="迁移与恢复" :sub="screen.library.name" :busy="busy" @close="emit('close')">
    <div class="segment" v-if="!result">
      <button
        v-for="[p, t] in [
          ['export', '导出迁移包'],
          ['restore', '恢复新库'],
        ]"
        :key="p"
        :class="{ active: page === p }"
        :disabled="busy"
        @click="switchPage(p)"
      >
        {{ t }}
      </button>
    </div>
    <template v-if="result">
      <div class="success-art">
        <ShieldCheck />
        <h3>核对通过，已建立新库</h3>
        <p>{{ name }}</p>
      </div>
      <div class="numbers">
        <div
          v-for="[label, k] in [
            ['原件', 'blobs'],
            ['资料', 'assets'],
            ['版本', 'versions'],
            ['记录', 'records'],
          ]"
          :key="k"
        >
          <b>{{ result.counts[k] }}</b>{{ label }}
        </div>
      </div>
      <p class="hint">原件校验值、正文、来源、历史版本与记录引用已核对。此库尚未授权任何智能体。</p>
    </template>
    <template v-else-if="page === 'export'">
      <div class="feature">
        <FileArchive />
        <div>
          <h3>完整导出当前资料库</h3>
          <p>原件 {{ sizeText(stats.bytes) }} · {{ stats.versions }} 个版本 · {{ stats.records }} 条记录</p>
        </div>
      </div>
      <p>包括原始文件、导入批次、分支、项目、标签、收藏、回收站和全部更正历史。授权密钥不会随包导出。</p>
      <div class="notice warn">
        <AlertTriangle />迁移包和本机库都未加密。请只保存在可信位置。导出完成后可在空白新库中验证恢复。
      </div>
    </template>
    <template v-else>
      <input ref="input" hidden type="file" accept=".zip" @change="file = $event.target.files[0]" />
      <button
        class="dropzone"
        @click="input.click()"
        @dragover.prevent
        @drop.stop.prevent="file = $event.dataTransfer.files[0]"
      >
        <PackageOpen /><strong>{{ file?.name || '选择藏页迁移包' }}</strong
        ><span>{{ file ? sizeText(file.size) : 'ZIP · 支持拖放文件' }}</span>
      </button>
      <label>新资料库名称<input v-model="name" maxlength="48" /></label>
      <p class="hint">
        支持藏页迁移包与阶段 0 的 personal-archive/1
        快照。仅选择可信来源。校验通过后新建独立资料库，不覆盖现有数据。
      </p>
    </template>
    <div class="notice" v-if="message">{{ message }}</div>
    <div v-if="error" class="error" role="alert">{{ error }}</div>
    <template #actions>
      <button class="btn" :disabled="busy" @click="emit('close')">关闭</button>
      <button v-if="result" class="btn primary" @click="emit('choose', result.id)">
        查看新库<ArrowRight />
      </button>
      <button v-else-if="page === 'export'" class="btn primary" :disabled="busy" @click="backup">
        <LoaderCircle class="spin" v-if="busy" /><Download v-else />{{ busy ? '正在打包…' : '保存迁移包' }}
      </button>
      <button v-else class="btn primary" :disabled="busy || !file || !name.trim()" @click="restore">
        <LoaderCircle class="spin" v-if="busy" /><ShieldCheck v-else />{{ busy ? '正在恢复…' : '校验并恢复' }}
      </button>
    </template>
  </Dialog>
</template>
