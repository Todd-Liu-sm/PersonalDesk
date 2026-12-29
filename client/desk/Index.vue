<script setup>
import { ref, computed, onMounted, watch } from 'vue'
import { Library, Search, Plus, ChevronRight, RefreshCw, BookOpen, Folder, Clock3 } from '@lucide/vue'
const emit = defineEmits(['read', 'new', 'library', 'notify'])
const api = window.desk
const docs = ref([]),
  shared = ref({}),
  loading = ref(false),
  tab = ref('docs'),
  q = ref(''),
  scope = ref(''),
  field = ref('project'),
  limit = ref(60),
  allText = ref(null),
  pending = ref(''),
  progress = ref(''),
  error = ref('')
const period = ref(30),
  settings = ref(null)
const now = Date.now()
const kinds = { document: '文档与会话', chat: '对话', memory: '记忆', note: '笔记' }
const list = computed(() => {
  if (tab.value === 'docs') return docs.value
  if (tab.value === 'pref')
    return (shared.value.preferences || []).map((x) => ({
      id: x.id,
      title: x.text,
      source: x.name,
      project: x.project,
      topic: x.subject,
      layer: x.status,
      summary: x.manual ? '本人已核对' : '来自用户原话 · ' + (x.scenes?.join('、') || '未指定场景'),
    }))
  return (shared.value.memories || []).map((x) => ({
    id: x.sources[0]?.id,
    title: x.text,
    source: x.sources[0]?.name,
    project: x.scope,
    topic: x.topic,
    layer: x.status,
    summary: [x.reason, x.scenes?.join('、'), x.sources.length + ' 处来源'].filter(Boolean).join(' · '),
  }))
})
const groups = computed(() => {
  const map = new Map()
  for (const d of list.value) {
    const k = d[field.value] || '未分类'
    map.set(k, (map.get(k) || 0) + 1)
  }
  return [...map].sort((a, b) => b[1] - a[1])
})
const filtered = computed(() =>
  list.value.filter(
    (d) =>
      (!scope.value || (d[field.value] || '未分类') === scope.value) &&
      (!q.value ||
        allText.value?.has(d.id) ||
        [d.title, d.summary, d.source, d.project, d.topic, d.tags]
          .join(' ')
          .toLowerCase()
          .includes(q.value.toLowerCase())),
  ),
)
function layers(items, sessions) {
  const connected = new Map(sessions.map((s) => [s.id, s]))
  return items.map((d) => {
    const s = connected.get(d.id),
      age = Math.max(0, (now - (s?.at || d.updated)) / 86400000)
    const project = s?.project || (d.project && d.project !== '真实接入' ? d.project : '未分项目')
    const tag = s ? '对话' : kinds[d.kind] || d.kind
    return {
      ...d,
      project,
      topic: tag,
      layer: s?.priority
        ? '优先接续'
        : age < period.value
          ? '近期'
          : age < period.value * 3
            ? '阶段摘要'
            : '历史索引',
      age,
    }
  })
}
watch(period, () => {
  docs.value = layers(docs.value, shared.value.sessions || [])
  scope.value = ''
})
async function setPeriod(e) {
  const days = Number(e.target.value)
  try {
    settings.value = await api.context('period', { version: settings.value.version, period: days })
    period.value = days
    emit('notify', '已更新本机自动摘录周期，原文保持完整')
  } catch {
    e.target.value = period.value
    emit('notify', '周期未保存，请重新进入本页后核对')
  }
}
let request = 0
watch(q, () => {
  request++
  allText.value = null
  limit.value = 60
  pending.value = ''
})
async function load() {
  if (loading.value) return
  loading.value = true
  error.value = ''
  try {
    const [overview, first] = await Promise.all([api.sharing(), api.catalog(0)])
    const items = [...first.items]
    let changed = false
    while (items.length < first.total) {
      progress.value = items.length + ' / ' + first.total
      const more = await api.catalog(items.length)
      if (!more.items.length) break
      if (more.rev !== first.rev) changed = true
      items.push(...more.items)
    }
    if (changed) error.value = '读取时有更新，可刷新以核对最新版本'
    shared.value = overview
    docs.value = layers([...new Map(items.map((d) => [d.id, d])).values()], overview.sessions)
  } catch {
    error.value = '暂时无法连接藏页，点击刷新重试'
  } finally {
    loading.value = false
    progress.value = ''
  }
}
async function search() {
  if (tab.value !== 'docs' || !q.value.trim()) return
  const n = ++request
  pending.value = '查找原文中…'
  try {
    const found = new Set()
    let offset = 0
    do {
      const page = await api.searchIds(q.value, offset)
      if (n !== request) return
      for (const id of page.ids) found.add(id)
      offset += page.ids.length
      if (!page.ids.length || offset >= page.total) break
    } while (true)
    allText.value = found
  } catch {
    emit('notify', '原文检索未完成，当前只显示标题与摘要匹配')
  } finally {
    if (n === request) pending.value = ''
  }
}
function switchTab(k) {
  tab.value = k
  scope.value = ''
  q.value = ''
  field.value = k === 'docs' ? 'project' : 'layer'
  limit.value = 60
}
watch(field, () => {
  scope.value = ''
  limit.value = 60
})
watch(scope, () => (limit.value = 60))
onMounted(async () => {
  try {
    settings.value = await api.context('read')
    period.value = settings.value.period
  } catch {
    emit('notify', '无法读取自动折叠设置')
  }
  await load()
})
</script>
<template>
  <main class="module indexer">
    <header>
      <div>
        <div class="eyebrow">藏页　/　本地检索</div>
        <h1>资料与记忆</h1>
      </div>
      <div class="spacer"></div>
      <button class="soft" @click="load" :disabled="loading">
        <RefreshCw />{{ loading ? '读取中 ' + progress : '刷新索引' }}</button
      ><button class="primary" @click="emit('library')"><Library />完整藏页</button>
    </header>
    <div class="switcher">
      <button
        v-for="[k, name, n] in [
          ['docs', '会话与资料', docs.length],
          ['memory', '分层记忆', shared.memories?.length],
          ['pref', '偏好与约定', shared.preferences?.length],
        ]"
        :key="k"
        :class="{ chosen: tab === k }"
        @click="switchTab(k)"
      >
        {{ name }} <small>{{ n || 0 }}</small>
      </button>
    </div>
    <div class="split">
      <section class="queue">
        <select v-model="field" aria-label="分类方式">
          <option value="project">按项目</option>
          <option value="source">按来源</option>
          <option value="layer">{{ tab === 'docs' ? '按活跃时间' : '按有效性' }}</option>
          <option value="topic">按类型</option>
        </select>
        <div class="scroll">
          <button class="category" :class="{ chosen: !scope }" @click="scope = ''">
            <Folder />全部
            <div class="spacer"></div>
            {{ list.length }}
          </button>
          <button
            v-for="[key, n] in groups"
            :key="key"
            class="category"
            :class="{ chosen: scope === key }"
            @click="scope = key"
          >
            <span>{{ key }}</span
            ><small>{{ n }}</small>
          </button>
        </div>
      </section>
      <section class="fill">
        <div class="bar">
          <label class="search"
            ><Search /><input
              v-model="q"
              maxlength="180"
              type="search"
              :placeholder="tab === 'docs' ? '搜索标题与摘要，回车检索原文' : '筛选内容、项目或来源'"
              @keydown.enter="search" /></label
          ><small>{{ pending || filtered.length + ' 条' }}</small>
        </div>
        <div v-if="tab === 'docs'" class="fold">
          <Clock3 /><select
            :value="period"
            :disabled="!settings"
            @change="setPeriod"
            aria-label="自动折叠周期"
          >
            <option v-for="n in [7, 30, 90, 180]" :key="n" :value="n">{{ n }} 天</option></select
          >后缩短自动摘录，{{ period * 3 }} 天后默认只看索引。命中关键词仍可取证，保留原文和优先接续。
        </div>
        <p v-else>
          {{
            tab === 'memory'
              ? '沿用藏页的时效与场景判断，已失效的内容仅供回查。'
              : '自动识别与本人确认分别标记。可在完整藏页的共享中心处理分歧。'
          }}
        </p>
        <div v-if="error" class="hint">{{ error }}</div>
        <div class="scroll">
          <div v-for="(d, i) in filtered.slice(0, limit)" :key="d.id + '-' + i" class="record">
            <button class="line" @click="emit('read', d.id)">
              <small
                ><span class="flag">{{ d.layer }}</span
                >{{ d.project }} · {{ d.source }}
                {{ d.updated ? ' · ' + new Date(d.updated).toLocaleDateString('zh-CN') : '' }}</small
              >
              <b>{{ d.title }}</b>
              <p v-if="d.layer !== '历史索引'">
                {{ d.summary?.slice(0, d.layer === '阶段摘要' ? 80 : 240) }}
              </p></button
            ><button title="创建关联任务" @click="emit('new', d)"><Plus /></button>
          </div>
          <button class="more" v-if="filtered.length > limit" @click="limit += 60">
            显示更多 <ChevronRight />
          </button>
          <div v-if="!filtered.length" class="quiet">
            {{ loading ? '整理项目与记忆中…' : '当前分类下没有匹配项' }}
          </div>
        </div>
      </section>
    </div>
  </main>
</template>
