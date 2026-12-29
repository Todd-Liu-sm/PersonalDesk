<script setup>
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import { Plus, RefreshCw, Search, ArrowUpRight, Rss, X, Archive, FolderOpen } from '@lucide/vue'
const api = window.desk,
  emit = defineEmits(['task', 'notify'])
const data = ref({ items: [], sources: [], extra: [], errors: [] }),
  q = ref(''),
  newKey = ref(''),
  selected = ref([]),
  topic = ref(''),
  busy = ref(false),
  limit = ref(40)
const cold = ref(null)
const items = computed(() => cold.value?.items || data.value.items)
const topics = computed(() => [
  ...new Set(cold.value ? items.value.map((x) => x.topic) : data.value.sources.map((x) => x[0])),
])
const rows = computed(() =>
  items.value.filter(
    (x) =>
      (!topic.value || x.topic === topic.value) &&
      [x.title, x.summary, x.source].join(' ').toLowerCase().includes(q.value.toLowerCase()),
  ),
)
async function archive(op) {
  busy.value = true
  try {
    const out = await api.cold(op)
    if (!out && op !== 'close') return
    if (op === 'save')
      emit('notify', '已核对 ' + out.count + ' 条，' + Math.ceil(out.size / 1024) + ' KB · ' + out.file)
    else {
      cold.value = out
      topic.value = ''
      q.value = ''
      limit.value = 40
    }
  } catch (e) {
    emit('notify', e.message.split('Error: ').at(-1))
  } finally {
    busy.value = false
  }
}
async function launch(name) {
  try {
    await api.companion(name)
  } catch (e) {
    emit('notify', e.message.split('Error: ').at(-1))
  }
}
async function action(key, body) {
  busy.value = true
  try {
    data.value = await api.radar(key, body)
    if (key === 'read') selected.value = data.value.sources.map((s) => s[1])
    if (key === 'add') {
      selected.value.push(data.value.extra.at(-1)[1])
      newKey.value = ''
    }
    if (key === 'remove') selected.value = selected.value.filter((name) => name !== body)
    if (key === 'refresh') emit('notify', '新增 ' + data.value.count + ' 条 · 缓存仅保留最新 350 条')
  } catch (e) {
    emit('notify', e.message.split('Error: ').at(-1))
  } finally {
    busy.value = false
  }
}
onMounted(() => action('read'))
onBeforeUnmount(() => {
  if (cold.value) api.cold('close')
})
</script>
<template>
  <main class="module radar">
    <header>
      <div>
        <div class="eyebrow">发现　/　公开信息</div>
        <h1>信息订阅</h1>
      </div>
      <div class="spacer"></div>
      <small>{{
        data.at ? '最近读取 ' + new Date(data.at).toLocaleString('zh-CN') : '本机缓存 · 不调用模型'
      }}</small>
      <button
        v-if="!cold"
        class="primary"
        :disabled="busy || !selected.length"
        @click="action('refresh', selected.slice())"
      >
        <RefreshCw />{{ busy ? '读取中…' : '读取所选订阅' }}</button
      ><button v-else class="primary" @click="archive('close')">返回近期缓存</button>
    </header>
    <div class="switcher">
      <button @click="archive('save')" :disabled="busy || !!cold || !items.length">
        <Archive />压缩归档
      </button>
      <button @click="archive('open')" :disabled="busy"><FolderOpen />按需打开</button>
      <div class="spacer"></div>
      <button @click="launch('baidu')">百度网盘 <ArrowUpRight /></button>
      <button @click="launch('quark')">夸克网盘 <ArrowUpRight /></button>
    </div>
    <div class="split">
      <section v-if="cold" class="queue">
        <h2>按需阅读</h2>
        <p>{{ cold.name }}</p>
        <p>本次读取 {{ items.length }} 条，跳过无效或重复链接 {{ cold.skipped }} 条。</p>
        <p>只在本次浏览中使用，不写入近期缓存。归档里的文字和链接来自外部，请自行核对。</p>
      </section>
      <section v-else class="queue">
        <div class="bar">
          <h2>公开来源</h2>
          <div class="spacer"></div>
          <button @click="selected = selected.length ? [] : data.sources.map((s) => s[1])">
            {{ selected.length ? '取消全选' : '全选' }}
          </button>
        </div>
        <div class="scroll">
          <div v-for="[group, name, url] in data.sources" :key="url" class="feed-source">
            <label :title="url"><input type="checkbox" v-model="selected" :value="name" />{{ name }}</label>
            <button
              v-if="data.extra?.some((s) => s[1] === name)"
              @click="action('remove', name)"
              :disabled="busy"
              title="取消订阅并保留已收录记录"
            >
              <X />
            </button>
          </div>
        </div>
        <form @submit.prevent="action('add', newKey)">
          <label
            >GitHub 项目或 B 站 UID<input
              v-model="newKey"
              placeholder="owner/repo 或数字 UID"
              maxlength="135"
          /></label>
          <button class="soft" :disabled="busy || !newKey.trim()"><Plus />添加订阅</button>
        </form>
        <p>B 站通过公开 RSSHub 实例查询，UID 会发送给该服务。单次最多 24 个源，不使用登录信息。</p>
      </section>
      <section class="fill">
        <label class="search"
          ><Search /><input type="search" v-model="q" placeholder="筛选项目、标题或摘要"
        /></label>
        <div class="chips">
          <button :class="{ chosen: !topic }" @click="topic = ''">全部 {{ items.length }}</button>
          <button v-for="k in topics" :key="k" :class="{ chosen: k === topic }" @click="topic = k">
            {{ k }}
          </button>
        </div>
        <p v-if="!cold && data.errors?.length">本次未读到 {{ data.errors.join('、') }}，已保留原缓存。</p>
        <p v-if="!cold">
          只留近期 350
          条。归档仅含公开条目的标题、来源、时间、摘要和链接。选择同步目录可能上传阅读兴趣，请核对保存位置。
        </p>
        <div class="scroll">
          <div v-if="!rows.length" class="center">
            <Rss />
            <h2>{{ busy ? '正在收集公开信息' : '暂无匹配内容' }}</h2>
            <p>选择左侧来源并点击「读取所选订阅」，可将条目转为带来源链接的任务。</p>
          </div>
          <div v-for="item in rows.slice(0, limit)" :key="item.url" class="record">
            <div class="line">
              <small>{{ item.source }} · {{ new Date(item.at).toLocaleDateString('zh-CN') }}</small
              ><b>{{ item.title }}</b>
              <p>{{ item.summary }}</p>
            </div>
            <button title="打开原始链接" @click="api.visit(item.url)"><ArrowUpRight /></button>
            <button title="带来源创建任务" @click="emit('task', item)"><Plus /></button>
          </div>
          <button v-if="rows.length > limit" @click="limit += 40">查看更多</button>
        </div>
      </section>
    </div>
  </main>
</template>
<style scoped>
.feed-source,
.feed-source label {
  display: flex;
  align-items: center;
  gap: 9px;
  overflow-wrap: anywhere;
  margin: 6px 0;
}
input[type='checkbox'] {
  width: 16px;
  height: 16px;
  margin: 0;
  accent-color: var(--accent);
  flex-shrink: 0;
}
form button {
  margin: 7px 0;
}
.record .line {
  flex: 1;
  min-width: 0;
}
</style>
