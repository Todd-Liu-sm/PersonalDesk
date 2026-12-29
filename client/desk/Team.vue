<script setup>
import { ref, computed, watch, nextTick, onUnmounted } from 'vue'
import { taskFilter, TASKS_TIME_RANGES } from './search'
import { formatTokenCount } from './vendor/codeg/token-format'
import { formatElapsedLabel } from './vendor/codeg/format-elapsed'
import {
  Activity,
  ArrowUpRight,
  ChevronRight,
  Check,
  MessageCircle,
  NotebookPen,
  Send,
  Plus,
  Search,
  GitBranch,
  RefreshCw,
  Link2,
  FileText,
  Square,
  Radio,
  CornerDownRight,
} from '@lucide/vue'
const props = defineProps(['tasks', 'events', 'version', 'state', 'focus'])
const emit = defineEmits(['new', 'edit', 'dispatch', 'prefs', 'asset', 'notify', 'duo', 'refresh'])
const api = window.desk
const labels = {
  user: '工作台',
  mobile: '手机',
  codex: 'Codex',
  opencode: 'OpenCode',
  dsh: 'DSH',
  'dsh-local': 'DSH 本地',
  'claude-code': 'Claude Code',
  'claude-desktop': 'Claude Desktop',
  trae: 'TRAE',
}
const status = {
  running: '执行中',
  waiting: '待确认',
  done: '已完成',
  failed: '失败',
  cancelled: '已停止',
  recent: '最近有活动',
  todo: '待办',
  doing: '进行中',
  stale: '等待更新',
}
const color = (s) =>
  ['running', 'doing', 'done'].includes(s) ? 'green' : s === 'failed' ? 'red' : s === 'recent' ? '' : 'gold'
const actions = {
  create: '创建任务',
  update: '更新任务',
  archive: '归档任务',
  restore: '恢复任务',
  post: '留言',
  report: '报告执行',
}
const channels = { progress: '进展', request: '求助', decision: '决定', handoff: '交接' }
const time = (t) =>
  new Date(t).toLocaleString('zh-CN', {
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  })
const selected = ref(''),
  mode = ref('tasks'),
  filter = ref(''),
  range = ref('all'),
  panel = ref('timeline'),
  detail = ref(null),
  group = ref('progress'),
  body = ref(''),
  reply = ref(null),
  sending = ref(false),
  refreshing = ref(false),
  source = ref(''),
  anchor = ref(null)
const drafts = new Map()
const context = ref(null)
async function link(op = 'read') {
  try {
    if (op === 'choose') {
      await api.choose()
      op = 'read'
    }
    const id = op === 'unpin' ? context.value?.linked : selected.value
    context.value = await api.context(op, { id, dir: context.value?.dir, version: context.value?.version })
  } catch (e) {
    emit('notify', e.message.split('Error: ').at(-1))
  }
}
watch([panel, selected, () => props.state?.folder], () => {
  if (panel.value === 'brief') link()
})
const order = computed(() => new Map(props.events.map((e, i) => [e.task, i])))
const all = computed(() =>
  props.tasks
    .filter((t) => !t.archived)
    .sort(
      (a, b) =>
        (order.value.get(b.id) ?? -1) - (order.value.get(a.id) ?? -1) ||
        b.updatedAt.localeCompare(a.updatedAt),
    ),
)
const clock = ref(Date.now())
const tick = setInterval(() => (clock.value = Date.now()), 1000)
onUnmounted(() => clearInterval(tick))
const captions = { '24h': '24 小时', '7d': '7 天', '30d': '30 天', all: '全部' }
const elapsed = (run) => formatElapsedLabel(
  (liveState(run) === 'running' ? clock.value : Date.parse(run.at)) - Date.parse(run.started),
  (key, { value }) => value + { elapsedHours: '时', elapsedMinutes: '分', elapsedSeconds: '秒' }[key],
)
const minute = computed(() => Math.floor(clock.value / 60000))
const items = computed(() =>
  all.value.filter(taskFilter(filter.value, range.value, minute.value * 60000)),
)
const task = computed(() => all.value.find((t) => t.id === selected.value))
const posts = ref([]),
  loadingPosts = ref(false),
  readAt = ref({})
const groupKey = (k) => 'last-post-' + selected.value + '-' + k
const groups = computed(() =>
  Object.entries(channels).map(([key, name]) => {
    const g = detail.value?.groups?.find((x) => x.channel === key)
    const seen = readAt.value[groupKey(key)] ?? Number(localStorage.getItem(groupKey(key)) || 0)
    return { key, name, n: g?.total || 0, last: g?.last || 0, unread: g?.last > seen }
  }),
)
const showOlder = computed(
  () => posts.value.length > 0 && posts.value.length < groups.value.find((x) => x.key === group.value)?.n,
)
let postRequest = 0
async function loadPosts(older = false) {
  const n = ++postRequest
  const id = selected.value,
    g = group.value
  if (!id || panel.value !== 'messages') {
    loadingPosts.value = false
    return
  }
  loadingPosts.value = true
  try {
    const data = await api.board(id, g, older ? posts.value[0]?.seq : undefined)
    if (n !== postRequest || selected.value !== id || group.value !== g || panel.value !== 'messages') return
    const items = new Map(posts.value.map((e) => [e.seq, e]))
    for (const e of data.recent) items.set(e.seq, e)
    posts.value = Array.from(items.values()).sort((a, b) => a.seq - b.seq)
    const last = posts.value.at(-1)?.seq || 0
    readAt.value[groupKey(g)] = last
    localStorage.setItem(groupKey(g), String(last))
  } catch {
    emit('notify', '分组留言暂时不可用')
  } finally {
    if (n === postRequest) loadingPosts.value = false
  }
}
watch([selected, group, panel], () => {
  posts.value = []
  loadPosts()
})
watch(
  () => detail.value?.groups?.find((e) => e.channel === group.value)?.last,
  (last) => {
    if (last && last !== posts.value.at(-1)?.seq) loadPosts()
  },
)
const jobs = computed(() => props.state?.jobs?.filter((j) => j.id === selected.value) || [])
const native = computed(() => props.state?.native)
let request = 0
async function reload() {
  const id = selected.value
  const n = ++request
  if (!id) {
    detail.value = null
    return
  }
  refreshing.value = true
  try {
    const d = await api.board(id)
    if (n !== request) return
    detail.value = d
  } catch {
    if (n === request) {
      detail.value = null
      emit('notify', '该任务已归档或暂时不可读')
    }
  } finally {
    if (n === request) refreshing.value = false
  }
}
function select(id) {
  mode.value = 'tasks'
  selected.value = id
}
watch(
  () => props.focus,
  (id) => {
    if (id) select(id)
  },
  { immediate: true },
)
watch(
  all,
  (list) => {
    if (!list.some((t) => t.id === selected.value)) selected.value = list[0]?.id || ''
  },
  { immediate: true },
)
watch([selected, () => props.version], ([id], [old]) => {
  if (id !== old) detail.value = null
  reload()
})
watch([selected, group], ([id, g], [oid, og]) => {
  drafts.set(oid + og, { body: body.value, reply: reply.value })
  const draft = drafts.get(id + g)
  body.value = draft?.body || ''
  reply.value = draft?.reply || null
})
reload()
function quote(id) {
  return posts.value.find((e) => e.message === id)?.body?.slice(0, 115) || '引用较早的留言'
}
async function post() {
  if (!task.value || !body.value.trim() || sending.value) return
  sending.value = true
  const id = selected.value,
    g = group.value
  try {
    await api.post({
      id,
      channel: g,
      reply: reply.value || undefined,
      body: body.value,
      request: crypto.randomUUID(),
    })
    if (selected.value === id && group.value === g) {
      body.value = ''
      reply.value = null
    }
    drafts.delete(id + g)
    await reload()
    await loadPosts()
    emit('refresh')
    await nextTick()
    anchor.value?.scrollIntoView({ block: 'nearest' })
  } catch {
    emit('notify', '留言未保存，草稿已保留')
  } finally {
    sending.value = false
  }
}
// 只用已报告的父级连线。缺失父节点保留为独立行，避免推测。
function tree(rows, idKey) {
  const byId = new Map(rows.map((r) => [r[idKey], r]))
  const seen = new Set(),
    out = []
  function branch(r, d) {
    if (seen.has(r[idKey])) return
    seen.add(r[idKey])
    out.push({ ...r, depth: Math.min(d, 5), parentTitle: byId.get(r.parent)?.title })
    for (const child of rows) if (child.parent === r[idKey]) branch(child, d + 1)
  }
  for (const r of rows) if (!byId.has(r.parent)) branch(r, 0)
  for (const r of rows) branch(r, 0)
  return out
}
const runs = computed(() => {
  const raw = tree(detail.value?.runs || [], 'run')
  const byId = new Map((native.value?.rows || []).map((r) => [r.id, r]))
  // 只根据 CLI 明示的线程编号补全本机视图，绝不按标题猜测或回写观察结果。
  if (!byId.size) return raw
  return raw.map((r) => {
    if (r.actor !== 'user') return r
    const id = r.run.startsWith('thread-') ? r.run.slice(7) : jobs.value.find((j) => j.run === r.run)?.thread
    const seen = id && byId.get('Codex:' + id)
    return seen?.model ? { ...r, model: seen.model + '（本机观察）' } : r
  })
})
const observed = computed(() =>
  tree(
    (native.value?.rows || []).filter((r) => !source.value || r.source === source.value),
    'id',
  ),
)
const liveState = (e) =>
  e.state === 'running' &&
  Date.now() - Date.parse(e.at) > 600000 &&
  !jobs.value.some((j) => j.live && j.run === e.run)
    ? 'stale'
    : e.state
function changeMode(k) {
  mode.value = k
  source.value = ''
}
async function cancel(run) {
  try {
    await api.cancel(run)
    emit('refresh')
  } catch {
    emit('notify', '执行已经结束或无法停止')
  }
}
</script>
<template>
  <main class="module collaboration">
    <header>
      <div>
        <div class="eyebrow">工作空间　/　实时协作</div>
        <h1>协作台</h1>
      </div>
      <div class="spacer"></div>
      <span class="stamp"><i></i> {{ state?.error ? '等待重连' : '本机实时更新' }}</span>
      <button class="soft" @click="emit('duo')">DuoAgent <ArrowUpRight /></button>
      <button class="primary" @click="emit('new')"><Plus />新建任务</button>
    </header>
    <div class="switcher">
      <button :class="{ chosen: mode === 'tasks' }" @click="changeMode('tasks')">
        <NotebookPen />共享任务 <small>{{ all.length }}</small>
      </button>
      <button :class="{ chosen: mode === 'native' }" @click="changeMode('native')">
        <Radio />客户端动态 <small>{{ native?.rows?.length || 0 }}</small>
      </button>
      <div class="spacer"></div>
      <button @click="emit('prefs')">连接与权限 <ChevronRight /></button>
    </div>
    <div v-if="mode === 'tasks'" class="split">
      <section class="queue">
        <label class="search"
          ><Search /><input type="search" placeholder="标题、描述、来源、#编号" v-model="filter"
        /></label>
        <div class="chips time-filters" aria-label="最近活动范围">
          <button v-for="k in ['all', ...TASKS_TIME_RANGES.slice(0, -1)]" :key="k"
            :aria-pressed="range === k" :class="{chosen: range===k}" @click="range=k">{{captions[k]}}</button>
        </div>
        <div class="scroll">
          <button
            v-for="t in items"
            :key="t.id"
            class="line"
            :class="{ chosen: selected === t.id }"
            @click="select(t.id)"
          >
            <small
              ><span :class="['flag', color(t.statusCode)]">{{ status[t.statusCode] }}</span
              >{{ labels[t.source] || '工作台' }} · {{ t.extra.date.slice(5) }}</small
            ><b><span v-if="t.number" class="number">#{{ t.number }} </span>{{ t.title }}</b>
          </button>
          <div v-if="!items.length" class="quiet">没有符合条件的任务</div>
        </div>
      </section>
      <section v-if="task" class="activity">
        <div class="bar">
          <h2>{{ task.title }}</h2>
          <div class="spacer"></div>
          <button v-if="task.extra.asset" title="查看资料" @click="emit('asset', task.extra.asset)">
            <Link2 />
          </button>
          <button class="soft" @click="emit('edit', task)">编辑</button>
          <button class="primary" @click="emit('dispatch', task)"><Send />派给 Codex</button>
        </div>
        <small v-if="task.description" class="summary">{{ task.description }}</small>
        <div class="tabs">
          <button
            v-for="[k, n] in [
              ['timeline', '执行与动态'],
              ['messages', '分组留言'],
              ['brief', '交接摘要'],
            ]"
            :key="k"
            :aria-label="n"
            :aria-description="k === 'messages' && groups.some((x) => x.unread) ? '有新留言' : undefined"
            :class="{ on: panel === k }"
            @click="panel = k"
          >
            {{ n
            }}<i class="unread" v-if="k === 'messages' && groups.some((x) => x.unread)" title="有新留言" />
          </button>
          <div class="spacer"></div>
          <button @click="reload" title="重新读取"><RefreshCw /></button>
        </div>
        <template v-if="panel === 'timeline'">
          <div class="scroll">
            <div class="subhead">
              <GitBranch />智能体调用关系 <small>{{ runs.length }} 个执行</small>
            </div>
            <div v-if="!runs.length" class="hint">
              从这里派给 Codex，或让客户端用 task_report 登记执行与上级。原生会话见「客户端动态」。
            </div>
            <div v-for="r in runs" :key="r.run" class="branch" :style="{ marginLeft: r.depth * 17 + 'px' }">
              <CornerDownRight v-if="r.depth" /><span class="node">{{
                (labels[r.actor] || r.actor).slice(0, 1)
              }}</span>
              <div>
                <b>{{ r.title }}</b
                ><small
                  >{{ labels[r.actor] || r.actor }} · {{ r.model || '模型未报告'
                  }}{{ r.tokens != null ? ' · ' + formatTokenCount(r.tokens) + ' tokens' : '' }} · {{ time(r.at) }}{{r.started ? ' · ' + elapsed(r) : ''}}</small
                >
              </div>
              <span :class="['flag', color(liveState(r))]">{{ status[liveState(r)] }}</span>
            </div>
            <div v-for="j in jobs" :key="j.run" class="result">
              <div class="bar">
                <b>{{ j.step }}</b
                ><button v-if="j.live" @click="cancel(j.run)"><Square />停止</button>
              </div>
              <p v-if="j.live && Date.now() - j.at > 120000">
                已超过两分钟没有新事件，请核对后再决定是否停止。
              </p>
              <p v-if="j.logFailed">执行进度未能写入任务库</p>
              <details v-if="j.result" :open="!j.live">
                <summary>本次回复 · 仅当前窗口</summary>
                <pre>{{ j.result }}</pre>
              </details>
            </div>
            <div class="subhead"><Activity />最新动态</div>
            <div class="entry" v-for="e in [...(detail?.recent || [])].reverse()" :key="e.seq">
              <small>{{ time(e.at) }}</small>
              <div>
                <b>{{ labels[e.actor] || e.actor }}</b
                >　{{ actions[e.action] }} {{ channels[e.channel] || '' }} {{ status[e.state] || '' }}
                <p v-if="e.body || e.title">{{ e.body || e.title }}</p>
              </div>
            </div>
          </div>
        </template>
        <template v-else-if="panel === 'messages'">
          <div class="chips">
            <button
              v-for="g in groups"
              :key="g.key"
              :class="{ chosen: g.key === group }"
              @click="group = g.key"
            >
              {{ g.name }} {{ g.n }}<i v-if="g.unread" class="unread" title="有新留言" />
            </button>
          </div>
          <div class="scroll">
            <button v-if="showOlder" class="soft" :disabled="loadingPosts" @click="loadPosts(true)">
              查看更早留言
            </button>
            <div v-if="!posts.length && !loadingPosts" class="quiet">
              此分组暂无留言。这里的消息可被有读取权限的客户端看到。
            </div>
            <div class="post" v-for="e in posts" :key="e.seq">
              <div class="bar">
                <b>{{ labels[e.actor] }}</b
                ><small>{{ time(e.at) }}</small>
                <div class="spacer"></div>
                <button @click="reply = e.message">回复</button>
              </div>
              <blockquote v-if="e.reply">{{ quote(e.reply) }}</blockquote>
              {{ e.body }}
            </div>
            <div ref="anchor"></div>
          </div>
          <div class="compose">
            <div v-if="reply" class="bar">
              <small>回复　{{ quote(reply) }}</small
              ><button @click="reply = null">取消</button>
            </div>
            <textarea
              v-model="body"
              maxlength="2400"
              :disabled="sending"
              rows="2"
              placeholder="只发到当前任务和分组，不会自动调用模型"
              @keydown.ctrl.enter="post"
            ></textarea>
            <div class="bar">
              <small>Ctrl + Enter 发送 · 授权客户端可见</small>
              <div class="spacer"></div>
              <button class="primary" :disabled="sending || !body.trim()" @click="post">
                <Send />发送留言
              </button>
            </div>
          </div>
        </template>
        <template v-else>
          <div class="scroll">
            <div class="subhead"><Link2 />跨端接续</div>
            <div class="hint">
              <div class="bar">
                <small style="margin-left: 0; overflow-wrap: anywhere">任务编号　{{ task.id }}</small>
              </div>
              <div v-if="context" class="bar">
                <span style="overflow-wrap: anywhere">{{ context.dir }}</span>
                <div class="spacer"></div>
                <button class="soft" @click="link('choose')">换目录</button>
                <button v-if="context.linked === selected" class="soft" @click="link('unpin')">
                  取消关联
                </button>
                <button v-else class="soft" @click="link('pin')">
                  {{ context.linked ? '替换接续任务' : '关联此目录' }}
                </button>
              </div>
              <p>
                关联后，在当前目录向 Codex 或 OpenCode
                提到「继续」时，已启用的藏页钩子会提示此任务编号。目录也用于下一次 Codex
                派单。其他客户端可用编号接续。
              </p>
            </div>
            <div class="subhead"><FileText />保留的决定和交接</div>
            <div v-for="e in detail?.decisions" :key="e.seq" class="post">
              <small>{{ channels[e.channel] }} · {{ labels[e.actor] }} · {{ time(e.at) }}</small>
              <div>{{ e.body }}</div>
            </div>
            <p v-if="!detail?.decisions?.length">将结论放入「决定」或「交接」组，下次接续时会优先展示。</p>
            <div class="subhead">各执行者的最后状态</div>
            <div v-for="r in runs" :key="r.run" class="entry">
              <b>{{ status[liveState(r)] }}</b
              >{{ r.title }} · {{ r.model || '模型未报告' }}
            </div>
            <p>保留最近 8 条决定和交接。中间步骤折叠在动态中，完整历史保留在本机。</p>
          </div>
        </template>
      </section>
      <section v-else class="center">
        <NotebookPen />
        <h2>在这里接续你的第一个任务</h2>
        <p>可以自己创建，也可以在接入的客户端通过 task_create 创建。</p>
        <button class="primary" @click="emit('new')">创建任务</button>
      </section>
    </div>
    <section v-else class="observed fill">
      <div class="bar">
        <h2>客户端动态</h2>
        <div class="spacer"></div>
        <small>{{ native?.at ? '最近读取 ' + time(native.at) : '' }}</small>
      </div>
      <div v-if="!native" class="center">
        <Radio />
        <h2>原生会话观察尚未开启</h2>
        <p>可按客户端选择读取模型、时间与父子关系。观察记录只在本机显示。</p>
        <button class="primary" @click="emit('prefs')">选择来源</button>
      </div>
      <template v-else>
        <div class="chips">
          <button :class="{ chosen: !source }" @click="source = ''">全部</button
          ><button
            v-for="s in native.sources"
            :key="s.source"
            :class="{ chosen: source === s.source }"
            @click="source = s.source"
          >
            {{ s.source }} · {{ s.ok ? s.count : '不可用' }}
          </button>
        </div>
        <p>
          仅连线宿主明确提供的关系。最近活动不代表正在执行。用量取自各端，Codex
          是线程累计，其他端取最近一轮可用值。
        </p>
        <div class="scroll">
          <div class="quiet" v-if="!observed.length">
            {{ native.loading ? '正在读取…' : '暂无记录或来源不可用' }}
          </div>
          <div class="branch" v-for="r in observed" :key="r.id" :style="{ marginLeft: r.depth * 19 + 'px' }">
            <CornerDownRight v-if="r.depth" /><span class="node">{{ r.source.slice(0, 1) }}</span>
            <div>
              <b>{{ r.title }}</b
              ><small
                >{{ r.source }} · {{ r.model || '模型未报告'
                }}{{ r.tokens != null ? ' · ' + formatTokenCount(r.tokens) + ' tokens' : '' }} · {{ time(r.at) }}</small
              >
            </div>
            <span :class="['flag', color(r.state)]">{{ status[r.state] }}</span>
          </div>
        </div>
      </template>
    </section>
  </main>
</template>
<style scoped>
.time-filters { padding: 0 0 11px; gap: 3px; }
.time-filters button { padding: 6px 8px; font-size: 12px; }
.time-filters .chosen { background: #dceee7; color: #155948; }
.number { margin-right: 5px; color: #638079; font-size: 12px; font-weight: 500; }
.unread {
  display: inline-block;
  width: 7px;
  height: 7px;
  margin-left: 3px;
  border-radius: 50%;
  background: #be623c;
}
</style>
