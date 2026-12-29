<script setup>
import { ref, computed, onMounted, onBeforeUnmount, watch } from 'vue';
import { Network, RefreshCw, Pin, Pause, Play, Search, ArrowUpRight, Check, CircleAlert } from '@lucide/vue';
import Dialog from './Dialog.vue';
import { api, explain, dateText } from './api.js';

const props = defineProps({ base: String, screen: Object });
const emit = defineEmits(['close', 'select', 'connect']);
const tabs = ['客户端', '接续', '记忆', '技能与工具'];
const tab = ref(0),
  data = ref(null),
  busy = ref(false),
  error = ref('');
const q = ref(''),
  filter = ref(''),
  currentTime = ref(Date.now());
let timer,
  seq = 0;
const matching = (text) => text.toLowerCase().includes(q.value.toLowerCase().trim());
const hosts = computed(() => Object.entries(data.value.hosts));
const skills = computed(() => Object.entries(data.value.skills).filter(([k, v]) => matching(k + ' ' + v)));
const tools = computed(() =>
  Object.entries(data.value.mcp).filter(([k, v]) => matching(k + ' ' + v.join(' '))),
);
const projects = computed(() => [
  ...new Map(data.value.sessions.map((s) => [s.directory, s.project || '项目目录'])).entries(),
]);
const sessions = computed(() =>
  data.value.sessions.filter(
    (s) =>
      (!filter.value || filter.value === s.directory) && matching([s.title, s.source, s.project].join(' ')),
  ),
);
const showPrefs = ref(false);
const policy = ref('');
const policies = computed(() =>
  ['可自动参考', '按需匹配', '仅留档'].map((label) => ({
    label,
    count: data.value.memories.filter((m) => m.status === label).length,
  })),
);
const topics = computed(() => [
  ...new Set(
    showPrefs.value ? data.value.preferences.map((p) => p.status) : data.value.memories.map((m) => m.topic),
  ),
]);
const groupedPrefs = computed(() => {
  const groups = new Map();
  for (const item of data.value.preferences) {
    const key = JSON.stringify([item.group, item.text, item.status]);
    if (!groups.has(key)) groups.set(key, { ...item, sources: [] });
    groups.get(key).sources.push(item);
  }
  return [...groups.values()];
});
const preferences = computed(() =>
  groupedPrefs.value.filter(
    (p) =>
      (!filter.value || p.status === filter.value) &&
      matching(
        [p.project, ...p.scenes, ...p.sources.map((s) => s.name), p.text, p.subject, p.status].join(' '),
      ),
  ),
);
function choose(item, action) {
  load({ op: 'preference', key: item.key, revision: item.revision, action });
}
const memories = computed(() =>
  data.value.memories.filter(
    (m) =>
      (!filter.value || filter.value === m.topic) &&
      (!policy.value || policy.value === m.status) &&
      matching([m.text, m.scope, m.window, m.reason, ...m.scenes, ...m.sources.map((s) => s.name)].join(' ')),
  ),
);
const state = computed(() => {
  if (data.value.paused) return '已暂停收录';
  if (data.value.status === '待重试') return '收录异常，等待重试';
  return currentTime.value - data.value.checked < 90000 ? '自动收录中' : '近期未收到收录状态';
});
async function load(action) {
  if (busy.value) return;
  const id = ++seq;
  if (action) busy.value = true;
  try {
    const result = await api(props.base + '/sharing', action);
    if (id === seq) {
      data.value = result;
      currentTime.value = Date.now();
      error.value = '';
    }
  } catch (e) {
    if (id === seq) error.value = explain(e);
  } finally {
    if (action) busy.value = false;
  }
}
function priority(row) {
  const previous = data.value.sessions
    .filter((s) => s.directory === row.directory && s.priority)
    .map((s) => s.id);
  load({ op: 'priority', id: row.id, stamp: row.stamp, previous });
}
watch(
  () => props.screen.rev,
  () => load(),
);
onMounted(() => {
  load();
  timer = setInterval(() => {
    if (!document.hidden) load();
  }, 20000);
});
onBeforeUnmount(() => {
  clearInterval(timer);
  seq++;
});
</script>
<template>
  <Dialog
    class="sharing"
    wide
    title="共享中心"
    :sub="screen.library.name"
    :busy="busy"
    @close="emit('close')"
  >
    <nav class="tabs" @click="$event.currentTarget.parentElement.scrollTop = 0">
      <button
        v-for="(name, i) in tabs"
        :key="name"
        :class="{ active: tab === i }"
        @click="
          tab = i;
          policy = '';
          q = '';
          filter = '';
        "
      >
        {{ name }}
      </button>
    </nav>
    <p v-if="error" class="error">{{ error }}</p>
    <template v-if="data">
      <template v-if="tab === 0">
        <div v-if="data.linked" class="collector">
          <Network />
          <div>
            <h3>{{ state }}</h3>
            <small>{{ data.checked ? '上次检查  ' + dateText(data.checked, true) : '等待采集器报告' }}</small>
          </div>
          <button class="btn" :disabled="busy" @click="load({ op: 'pause', value: !data.paused })">
            <Play v-if="data.paused" /><Pause v-else />{{ data.paused ? '恢复' : '暂停' }}
          </button>
        </div>
        <div class="section-label">
          <h3>可读范围 · {{ hosts.length }} 个客户端</h3>
          <button class="link" @click="emit('connect')">管理授权 <ArrowUpRight /></button>
        </div>
        <p class="hint">显示每个客户端当前获准读取的资料数。客户端在线状态由各自应用显示。</p>
        <div v-for="[name, n] in hosts" :key="name" class="share-row">
          <b>{{ name }}</b><span>{{ n }} 份可读</span>
        </div>
        <p v-if="!hosts.length" class="hint">当前库还没有授权。通过「管理授权」选择资料和客户端。</p>
        <p v-if="data.linked" class="hint">
          暂停从下一轮检查生效，已授权的资料仍可读取。恢复后会补查暂停期间的变化。
        </p>
      </template>
      <div v-if="tab === 2" class="memory-kind">
        <button
          v-for="(label, i) in ['记忆摘录 · ' + data.memories.length, '会话偏好 · ' + groupedPrefs.length]"
          :key="i"
          :aria-pressed="showPrefs === Boolean(i)"
          @click="
            showPrefs = Boolean(i);
            policy = '';
            filter = '';
            q = '';
          "
        >
          {{ label }}
        </button>
      </div>
      <div v-if="tab !== 0" class="share-filter">
        <div>
          <Search /><input
            v-model="q"
            type="search"
            :placeholder="
              ['', '搜索项目、标题或来源', '搜索记忆、项目、场景或来源', '搜索技能、服务或宿主'][tab]
            "
          />
        </div>
        <select v-if="tab === 1" v-model="filter" aria-label="选择项目">
          <option value="">全部项目</option>
          <option v-for="[id, name] in projects" :key="id" :value="id">
            {{ name }} · {{ id.slice(0, 5) }}
          </option>
        </select>
        <select v-if="tab === 2" v-model="filter" aria-label="选择记忆分类">
          <option value="">{{ showPrefs ? '全部状态' : '全部分类' }}</option>
          <option v-if="filter && !topics.includes(filter)">{{ filter }}</option>
          <option v-for="name in topics" :key="name">{{ name }}</option>
        </select>
      </div>
      <template v-if="tab === 1">
        <p class="hint">
          {{ sessions.length }} 段可按目录接续的会话。每个项目可选一段优先接续，换端时仍需有对应的读取授权。
        </p>
        <div v-for="s in sessions" :key="s.id" class="share-row" :class="{ pinned: s.priority }">
          <button class="session" @click="emit('select', s)">
            <b>{{ s.title }}</b><small
              >{{ s.project || '项目目录' }} · {{ s.source }} · {{ dateText(s.at, true) }}</small
            >
          </button>
          <button class="link" :aria-pressed="s.priority" :disabled="busy" @click="priority(s)">
            <Pin />{{ s.priority ? '取消优先' : '优先接续' }}
          </button>
        </div>
        <p v-if="!sessions.length" class="hint">
          {{ data.linked ? '没有匹配的会话。' : '当前资料库尚未绑定本机会话采集器。' }}
        </p>
      </template>
      <template v-if="tab === 2 && showPrefs">
        <p class="hint">
          只从本人发言中提取。同一项目同类偏好有分歧时暂停采用。选用或停用会影响整组，不会修改原话。没有项目目录的记录仅供查看。
        </p>
        <article class="excerpt preference" v-for="p in preferences" :key="p.key">
          <span :class="{ conflict: p.status === '有分歧' }">{{ p.status }}</span>
          <small>
            · {{ p.project }}{{ p.directory ? ' · ' + p.directory.slice(0, 5) : '' }} · {{ p.subject
            }}{{ p.scenes.length ? ' · 仅' + p.scenes.join(' + ') : '' }}</small
          >
          <p>{{ p.text }}</p>
          <button
            v-for="s in p.sources"
            :key="s.key"
            class="link"
            :title="s.filename"
            @click="emit('select', s)"
          >
            {{ s.name }} · {{ s.version.slice(0, 8) }} <ArrowUpRight />
          </button>
          <template v-if="p.directory">
            <button class="link" v-if="p.status !== '已选用'" :disabled="busy" @click="choose(p, 'use')">
              选用这条
            </button>
            <button class="link" v-if="p.status !== '已停用'" :disabled="busy" @click="choose(p, 'mute')">
              停用此组
            </button>
            <button class="link" v-if="p.manual" :disabled="busy" @click="choose(p, 'reset')">
              恢复自动
            </button>
          </template>
        </article>
        <p v-if="!preferences.length" class="hint">暂无匹配的会话偏好。</p>
      </template>
      <template v-else-if="tab === 2">
        <div class="policies">
          <button
            v-for="item in policies"
            :key="item.label"
            :aria-pressed="policy === item.label"
            @click="policy = policy === item.label ? '' : item.label"
          >
            {{ item.label }} · {{ item.count }}
          </button>
        </div>
        <p class="hint">
          当前显示
          {{ memories.length }}
          条。检索先核对项目和有效期，按需匹配还要符合场景或关键词。仅留档的原文仍可主动查阅。
        </p>
        <article
          v-for="m in memories"
          :key="m.sources[0].id + ':' + m.sources[0].offset"
          class="excerpt memory"
        >
          <span :class="{ historical: m.status === '仅留档' }">{{ m.status }}</span>
          <small>
            ·
            {{
              [m.scope + (m.directory ? ' · ' + m.directory.slice(0, 5) : ''), ...m.scenes, m.topic].join(
                ' · ',
              )
            }}</small
          >
          <p>{{ m.text }}</p>
          <small v-if="m.reason || m.window" class="reason">{{
            [m.reason, m.window].filter(Boolean).join(' · ')
          }}</small>
          <button
            v-for="s in m.sources"
            :key="s.id"
            class="link"
            :title="s.filename"
            @click="emit('select', s)"
          >
            {{ s.name }} · {{ s.version.slice(0, 8) }} <ArrowUpRight />
          </button>
        </article>
        <p v-if="!memories.length" class="hint">没有匹配的记忆。可在导入资料时选择记忆类型。</p>
      </template>
      <template v-if="tab === 3">
        <h3>MCP 服务 · {{ tools.length }}</h3>
        <p class="hint">接入时登记的服务名称及宿主。各客户端单独管理服务权限和凭据。</p>
        <div class="share-row" v-for="[name, list] in tools" :key="name">
          <b>{{ name }}</b><span>{{ list.join('、') }}</span>
        </div>
        <h3 class="skill-title">技能 · {{ skills.length }}</h3>
        <div class="share-row" v-for="[name, status] in skills" :key="name">
          <b>{{ name }}</b>
          <span
            ><Check v-if="status === '共用目录'" /><CircleAlert v-else class="warning" />{{ status }}</span
          >
        </div>
        <p v-if="!skills.length && !tools.length" class="hint">当前范围没有登记的技能或服务。</p>
      </template>
    </template>
    <p v-else-if="!error">正在核对资料…</p>
    <template #actions>
      <button class="link left" :disabled="busy" @click="load()"><RefreshCw />刷新</button>
      <button class="btn" :disabled="busy" @click="emit('close')">关闭</button>
    </template>
  </Dialog>
</template>
<style scoped>
.sharing.modal.wide {
  width: min(690px, 94vw);
}
.sharing :deep(.modal-body) {
  height: min(560px, 65dvh);
}
.sharing .tabs {
  position: sticky;
  top: -2px;
  background: white;
  z-index: 2;
  margin: 0 0 18px;
  gap: clamp(10px, 4vw, 28px);
}
.collector,
.share-row,
.share-filter,
.share-filter > div,
.share-row span {
  display: flex;
  align-items: center;
  gap: 12px;
}
.collector {
  padding: 16px;
  background: var(--chosen);
  border-radius: 12px;
  color: var(--deep);
}
.collector > svg {
  width: 24px;
  height: 24px;
}
.collector div,
.session,
.share-filter > div {
  flex: 1;
  min-width: 0;
}
.share-row,
.excerpt {
  padding: 13px 0;
  border-bottom: 1px solid var(--line2);
}
.share-row {
  justify-content: space-between;
}
.share-row span {
  max-width: 65%;
  font-size: 12px;
  text-align: right;
  color: var(--sub);
  gap: 5px;
}
.share-row span svg {
  color: var(--primary);
}
.share-row span .warning {
  color: var(--warn);
}
.share-filter {
  margin-bottom: 14px;
}
.share-filter > div {
  position: relative;
}
.share-filter svg {
  position: absolute;
  left: 10px;
  color: var(--sub);
}
.sharing .share-filter input[type='search'] {
  padding-left: 34px;
  min-width: 0;
}
.share-filter select {
  max-width: 42%;
}
.session {
  display: block;
  text-align: left;
}
.session b,
.session small {
  display: block;
  white-space: nowrap;
  text-overflow: ellipsis;
  overflow: hidden;
}
.session b {
  margin-bottom: 5px;
}
.session:hover b,
.pinned b {
  color: var(--primary);
}
.pinned svg {
  fill: currentColor;
}
.excerpt span {
  font-size: 12px;
  font-weight: 600;
  color: var(--primary);
}
.memory-kind {
  display: flex;
  margin-bottom: 14px;
  border-radius: 9px;
  background: var(--line2);
  padding: 3px;
}
.memory-kind button {
  flex: 1;
  font-size: 13px;
  border-radius: 7px;
  color: var(--sub);
  padding: 7px 0;
}
.memory-kind button[aria-pressed='true'] {
  background: white;
  color: var(--deep);
  font-weight: 600;
}
.excerpt .conflict {
  color: var(--warn);
}
.policies {
  display: flex;
  gap: 6px;
  flex-wrap: wrap;
}
.policies button {
  padding: 5px 9px;
  font-size: 12px;
  color: var(--sub);
  border: 1px solid var(--line);
  border-radius: 16px;
}
.policies button[aria-pressed='true'] {
  background: var(--chosen);
  color: var(--deep);
  border-color: var(--primary);
}
.memory .historical {
  color: var(--sub);
}
.memory .reason {
  display: block;
  margin-bottom: 5px;
  color: var(--warn);
}
.memory,
.preference {
  overflow-wrap: anywhere;
}
.excerpt p {
  margin: 5px 0;
  white-space: pre-wrap;
}
.excerpt .link {
  font-size: 12px;
  margin-right: 12px;
}
.skill-title {
  margin-top: 22px;
}
@media (max-width: 480px) {
  .collector > svg {
    display: none;
  }
  .share-filter {
    flex-direction: column;
    align-items: stretch;
  }
  .share-filter select {
    max-width: 100%;
  }
  .share-row span {
    max-width: 49%;
  }
  .share-row {
    gap: 6px;
  }
  .collector {
    padding: 12px;
  }
}
</style>
