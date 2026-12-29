<script setup>
import { computed, onUnmounted, ref } from 'vue';
import {
  UploadCloud,
  X,
  File as FileIcon,
  ScanSearch,
  ArrowLeft,
  AlertTriangle,
  CheckCircle2,
  LoaderCircle,
} from '@lucide/vue';
import Dialog from './Dialog.vue';
import { api, explain, sizeText, kinds } from './api.js';
const props = defineProps({ base: String, initial: Array, project: String, demo: Boolean });
const emit = defineEmits(['close', 'finish']);
const files = ref(props.initial || []),
  input = ref(),
  source = ref('本机'),
  project = ref(props.project || '');
const mode = ref('auto'),
  preview = ref(null),
  busy = ref(false),
  error = ref(''),
  dragging = ref(false);
const paste = ref(false),
  draft = ref(''),
  filename = ref('');
const size = computed(() => files.value.reduce((v, f) => v + f.size, 0));
const summary = computed(() => preview.value?.summary);
const names = { new: '新增', same: '沿用已有版本', update: '作为新版本' };
function add(list) {
  if (!list?.length) return;
  error.value = '';
  const added = Array.from(list);
  if (
    added.some((f) => f.size > 128 * 1024 ** 2) ||
    size.value + added.reduce((n, f) => n + f.size, 0) > 192 * 1024 ** 2
  ) {
    error.value = '文件过大。单个原件最大 128 MiB，单批最多 192 MiB。';
    return;
  }
  files.value.push(...added);
}
async function inspect() {
  const data = new FormData();
  if (paste.value) {
    const name = filename.value.trim().replace(/\.(md|txt)$/i, '');
    if (!name) {
      error.value = '请填写文件名。';
      return;
    }
    data.append('files', new File([draft.value], name + '.md', { type: 'text/markdown' }));
  } else files.value.forEach((file) => data.append('files', file));
  data.append('source', source.value);
  data.append('mode', mode.value);
  data.append('project', project.value);
  busy.value = true;
  error.value = '';
  try {
    preview.value = await api(props.base + '/preview', data);
  } catch (e) {
    error.value = explain(e);
  } finally {
    busy.value = false;
  }
}
function back() {
  const ticket = preview.value?.ticket;
  preview.value = null;
  error.value = '';
  if (ticket) api(props.base + '/import', { ticket, cancel: true }).catch(() => {});
}
async function commit() {
  busy.value = true;
  error.value = '';
  try {
    const res = await api(props.base + '/import', { ticket: preview.value.ticket });
    preview.value = null;
    emit('finish', res);
  } catch (e) {
    back();
    error.value = explain(e);
  } finally {
    busy.value = false;
  }
}
onUnmounted(back);
</script>
<template>
  <Dialog
    :title="preview ? '核对导入内容' : '导入资料'"
    :sub="demo ? '当前为示例库。真实资料请先切换到个人库。' : '只处理选中的文件，原件不会被修改。'"
    :busy="busy"
    @close="emit('close')"
  >
    <template v-if="!preview">
      <div class="segment">
        <button
          :class="{ active: !paste }"
          @click="
            paste = false;
            error = '';
          "
        >
          选择文件
        </button>
        <button
          :class="{ active: paste }"
          @click="
            paste = true;
            error = '';
          "
        >
          粘贴或写入文字
        </button>
      </div>
      <template v-if="paste">
        <label
          >文件名 <small>保存为 Markdown</small
          ><input maxlength="120" v-model="filename" placeholder="例如，工作约定"
        /></label>
        <label
          >正文<textarea rows="5" v-model="draft" placeholder="在这里记录，或直接粘贴已有文字…"></textarea>
        </label>
      </template>
      <template v-else>
        <input
          ref="input"
          type="file"
          multiple
          hidden
          @change="
            add($event.target.files);
            $event.target.value = '';
          "
        />
        <button
          class="dropzone"
          :class="{ dragging }"
          @click="input.click()"
          @dragover.prevent="dragging = true"
          @dragleave.prevent="dragging = false"
          @drop.stop.prevent="
            dragging = false;
            add($event.dataTransfer.files);
          "
        >
          <UploadCloud /><strong>{{ files.length ? '继续添加文件' : '拖入文件，或点击选择' }}</strong>
          <span>会话 ZIP / JSON / JSONL、Markdown、TXT、图片等</span>
        </button>
        <div v-if="files.length" class="filebox">
          <div class="line" v-for="(file, i) in files" :key="i">
            <FileIcon /><span>{{ file.name }}</span
            ><small>{{ sizeText(file.size) }}</small>
            <button class="icon" aria-label="移除文件" @click="files.splice(i, 1)"><X /></button>
          </div>
        </div>
      </template>
      <div class="pair">
        <label>来源别名<input v-model="source" maxlength="80" placeholder="如，工作账号" /></label>
        <label
          >所属项目 <small>选填</small
          ><input v-model="project" maxlength="50" list="projects" placeholder="选择或输入项目名"
        /></label>
      </div>
      <label
        >识别方式<select v-model="mode">
          <option value="auto">自动识别会话或文档，其他类型保留原件</option>
          <option value="document">普通文档（MD / TXT）</option>
          <option value="memory">记忆摘记（MD / TXT）</option>
          <option value="persona">伙伴人格（MD / TXT）</option>
          <option value="profile">个人资料（MD / TXT）</option>
          <option value="reflection">伙伴观察（MD / TXT）</option>
          <option value="raw">仅保留原件，不解析内容</option>
        </select></label
      >
      <p class="hint">
        同一来源下，同名文档或相同 ID
        的对话会归为同一份资料。不同账号、不同目录的同名文件请使用不同别名。单份文字最多 32 MiB。
      </p>
    </template>
    <template v-else>
      <div class="numbers">
        <div
          v-for="[label, n] in [
            ['新增资料', summary.assets],
            ['新版本', summary.versions],
            ['重复文件', summary.duplicates],
            ['待核对', summary.blocked],
          ]"
          :key="label"
        >
          <b>{{ n }}</b><span>{{ label }}</span>
        </div>
      </div>
      <div v-if="summary.errors" class="notice warn">
        <AlertTriangle />本批有 {{ summary.errors }} 个文件未能解析。尚未写入，请返回调整或选择仅保留原件。
      </div>
      <div v-else-if="!summary.files" class="notice"><CheckCircle2 />选中的文件均已归档，无需再次导入。</div>
      <div v-if="summary.versions" class="notice warn">
        新版本会成为当前版本，旧版本和记录仍保留。若新分支不明，会暂停提供正文，直到核对完毕。
      </div>
      <div v-for="(f, i) in preview.files" class="review-file" :key="i">
        <div class="line">
          <FileIcon /><b>{{ f.name }}</b
          ><small>{{ f.duplicate ? '重复 · 跳过' : sizeText(f.size) }}</small>
        </div>
        <div v-if="f.error" class="error">{{ f.error }}</div>
        <div v-for="r in f.entries" class="review-doc" :key="r.title">
          <b>{{ r.title }}</b>
          <p>
            {{ r.platform }} · {{ kinds[r.kind] }} · {{ names[r.status] }}
            <span v-if="r.nodes">· {{ r.visible }} 条正文 / {{ r.nodes }} 个节点</span>
          </p>
          <span class="warning" v-if="r.blocked">待核对，暂不提供给智能体</span>
          <small v-for="w in r.warnings" :key="w">{{ w }}</small>
        </div>
        <small v-if="f.count > f.entries.length"
          >仅列出前 {{ f.entries.length }} 份，共 {{ f.count }} 份</small
        >
      </div>
    </template>
    <div v-if="error" role="alert" class="error">{{ error }}</div>
    <template #actions>
      <span class="caption" v-if="!preview">{{
        paste ? draft.length + ' 字' : files.length + ' 个文件 · ' + sizeText(size)
      }}</span>
      <button v-else class="btn left" :disabled="busy" @click="back"><ArrowLeft />返回修改</button>
      <button class="btn" :disabled="busy" @click="emit('close')">取消</button>
      <button
        v-if="!preview"
        class="btn primary"
        :disabled="(paste ? !draft.trim() || !filename.trim() : !files.length) || !source.trim() || busy"
        @click="inspect"
      >
        <LoaderCircle v-if="busy" class="spin" /><ScanSearch v-else />预览导入
      </button>
      <button v-else class="btn primary" :disabled="!preview.valid || busy" @click="commit">
        <LoaderCircle v-if="busy" class="spin" />确认导入
      </button>
    </template>
  </Dialog>
</template>
