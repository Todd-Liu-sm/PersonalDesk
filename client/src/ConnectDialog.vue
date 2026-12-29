<script setup>
import { ref, computed, onMounted, watch } from 'vue';
import { Link2, Plus, Check, Copy, ShieldCheck, PlugZap, FileLock2 } from '@lucide/vue';
import Dialog from './Dialog.vue';
import SourceBadge from './SourceBadge.vue';
import { api, explain, query, dateText } from './api.js';
const props = defineProps({ base: String, screen: Object, current: Object });
const emit = defineEmits(['close', 'changed']);
const step = ref('all'),
  busy = ref(false),
  list = ref([]),
  selected = ref([]),
  term = ref(''),
  result = ref(null),
  label = ref('Codex');
const config = ref(null),
  tab = ref('codex'),
  copied = ref(false),
  removing = ref(''),
  follow = ref(false),
  annotate = ref(false),
  error = ref('');
const tabs = { codex: 'Codex · TOML', dsh: 'DSH · 补丁', stdio: '通用 MCP' };
const title = computed(() => ({ all: '智能体接入', new: '新建连接', key: '本机接入配置' })[step.value]);
let seq = 0,
  timer;
async function refresh() {
  try {
    list.value = (await api(props.base + '/grants')).items;
  } catch (e) {
    error.value = explain(e);
  }
}
async function search(offset = 0) {
  const id = ++seq;
  try {
    const response = await api(props.base + '/screen' + query({ q: term.value, limit: 40, offset }));
    if (seq === id) result.value = response;
  } catch (e) {
    error.value = explain(e);
  }
}
function start() {
  error.value = '';
  step.value = 'new';
  if (props.current?.ready && !props.current.archived) selected.value = [props.current];
  search();
}
function toggle(item) {
  if (selected.value.some((v) => v.id === item.id))
    selected.value = selected.value.filter((v) => v.id !== item.id);
  else selected.value.push(item);
}
async function issue() {
  error.value = '';
  busy.value = true;
  try {
    const data = {
      label: label.value,
      annotate: annotate.value,
      follow: follow.value,
      items: selected.value.map(({ id, stamp }) => ({ id, stamp })),
    };
    config.value = (await api(props.base + '/grants', data)).config;
    step.value = 'key';
    emit('changed');
  } catch (e) {
    error.value = explain(e);
    if (e.status === 409) {
      selected.value = [];
      await search();
    }
  } finally {
    busy.value = false;
  }
}
async function copy() {
  try {
    await navigator.clipboard.writeText(config.value[tab.value]);
    copied.value = true;
  } catch {
    error.value = '无法写入剪贴板，请选中文本后手动复制。';
  }
}
async function revoke(id) {
  if (removing.value !== id) {
    removing.value = id;
    return;
  }
  busy.value = true;
  try {
    await api(props.base + '/grants/' + id, undefined, 'DELETE');
    removing.value = '';
    await refresh();
    emit('changed');
  } catch (e) {
    error.value = explain(e);
  } finally {
    busy.value = false;
  }
}
watch(term, () => {
  clearTimeout(timer);
  timer = setTimeout(() => search(), 180);
});
watch(
  () => props.screen.rev,
  () => {
    if (step.value === 'all') refresh();
  },
);
onMounted(refresh);
</script>
<template>
  <Dialog
    :title="title"
    :sub="screen.library.name + ' · 仅限本机服务运行期间'"
    :busy="busy"
    wide
    @close="emit('close')"
  >
    <template v-if="step === 'all'">
      <div v-if="!list.length" class="success-art">
        <PlugZap />
        <h3>让常用的智能体读到同一份资料</h3>
        <p>逐份选择可读内容，生成 Codex、DSH 或其他 MCP 客户端配置。</p>
      </div>
      <article v-for="v in list" class="connection" :key="v.id">
        <header>
          <Link2 />
          <h3>{{ v.label }}</h3>
          <button class="btn tiny danger" :disabled="busy" @click="revoke(v.id)">
            {{ removing === v.id ? '确认撤销' : '撤销' }}
          </button>
        </header>
        <p>
          {{ v.items.length }} 份资料 · {{ v.follow ? '跟随更新' : '固定版本' }} ·
          {{ v.annotate ? '可提交提议' : '只读' }} · {{ dateText(v.created, true) }}
        </p>
        <details v-if="v.items.length">
          <summary>查看范围</summary>
          <span v-for="row in v.items" :key="row.id"
            >{{ row.title }}{{ row.enabled ? '' : ' · 暂停访问' }}</span
          >
        </details>
        <small v-else>此连接已没有可读资料，请撤销后重新授权。</small>
      </article>
      <div class="notice">
        <ShieldCheck />授权不含原始压缩包、其他分支或未确认提议。撤销后停止新的读取，客户端已保存的副本无法远程收回。
      </div>
    </template>
    <template v-else-if="step === 'new'">
      <label>连接名称<input v-model="label" maxlength="50" /></label>
      <label
        >选择资料 · 已选 {{ selected.length }} 份<input
          type="search"
          placeholder="搜索当前资料库"
          v-model="term"
      /></label>
      <div class="checklist">
        <button
          class="checkline"
          v-for="r in result?.items"
          :key="r.id"
          :disabled="!r.ready"
          @click="toggle(r)"
          :aria-pressed="selected.some((v) => v.id === r.id)"
        >
          <span class="box"><Check v-if="selected.some((v) => v.id === r.id)" /></span>
          <SourceBadge :platform="r.platform" :kind="r.kind" /><span>{{ r.title }}</span
          ><small>{{ r.ready ? r.platform : '无可读正文' }}</small>
        </button>
        <p v-if="result && !result.total" class="hint">没有匹配的资料。请先导入对话或笔记。</p>
        <div class="line" v-if="result?.total > 40">
          <button class="link" :disabled="result.offset === 0" @click="search(result.offset - 40)">
            上一页
          </button>
          <span>{{ result.offset + 1 }}–{{ result.offset + result.items.length }} / {{ result.total }}</span>
          <button
            class="link"
            :disabled="result.offset + 40 >= result.total"
            @click="search(result.offset + 40)"
          >
            下一页
          </button>
        </div>
      </div>
      <label class="checkbox"
        ><input type="checkbox" v-model="follow" /><span
          >跟随新版本与分支选择<small
            >开启后会自动提供所选资料将来的可见正文。不勾选时，换版本会暂停访问或移除授权。</small
          ></span
        ></label
      >
      <label class="checkbox"
        ><input type="checkbox" v-model="annotate" /><span
          >允许提交提议<small>必须引用已授权的消息，在“待核对”中由你处理。</small></span
        ></label
      >
      <p class="hint">
        可读取所选范围内的当前文字及后续有效记录。使用外部模型的客户端可能把读取的内容发送给其模型服务。
      </p>
    </template>
    <template v-else>
      <div class="notice warn">
        <FileLock2 />配置含访问密钥，仅此刻显示一次。只粘贴到受信任的本机客户端配置中，不要发到对话或仓库。
      </div>
      <div class="segment">
        <button
          v-for="(v, k) in tabs"
          :key="k"
          :class="{ active: k === tab }"
          @click="
            tab = k;
            copied = false;
          "
        >
          {{ v }}
        </button>
      </div>
      <pre>{{ config[tab] }}</pre>
      <p class="hint">
        {{
          tab === 'codex'
            ? '追加到 Codex 的 config.toml，避免重复服务名。'
            : tab === 'dsh'
              ? '另存为 cangye.cordis.yml，并作为 DSH 启动补丁载入。'
              : '将 cangye 项合并到客户端的 mcpServers 配置。'
        }}重新连接后，使用 list_assets 或 changes 核对版本。{{
          follow ? '已允许跟随更新。' : '新版本需重新授权。'
        }}
      </p>
    </template>
    <p v-if="error" role="alert" class="error">{{ error }}</p>
    <template #actions>
      <button class="btn" :disabled="busy" @click="emit('close')">
        {{ step === 'key' ? '完成' : '关闭' }}
      </button>
      <button class="btn primary" v-if="step === 'all'" @click="start"><Plus />新建连接</button>
      <button
        class="btn primary"
        v-else-if="step === 'new'"
        :disabled="busy || !selected.length || !label.trim()"
        @click="issue"
      >
        生成配置
      </button>
      <button class="btn primary" v-else @click="copy">
        <Check v-if="copied" /><Copy v-else />{{ copied ? '已复制' : '复制配置' }}
      </button>
    </template>
  </Dialog>
</template>
