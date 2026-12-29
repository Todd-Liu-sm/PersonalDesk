<script setup>
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { Calendar } from '@fullcalendar/core'
import zh from '@fullcalendar/core/locales/zh-cn'
import dayGrid from '@fullcalendar/daygrid'
import interaction from '@fullcalendar/interaction'
import { localDateString as day } from './vendor/workbench/src/shared/dates'
import Team from './Team.vue'
import Access from './Access.vue'
import Index from './Index.vue'
import Radar from './Radar.vue'
import './module.css'
import { MessagesSquare, SlidersHorizontal, Layers, GitBranch, Rss } from '@lucide/vue'
import {
  PanelsTopLeft,
  Library,
  Workflow,
  Orbit,
  ArrowUpRight,
  Plus,
  Check,
  ChevronRight,
  Search,
  ArrowDownToLine,
  X,
  RefreshCw,
  Folder,
  Link2,
  Archive,
  Send,
  CalendarDays,
  Notebook,
  Circle,
  Undo2,
} from '@lucide/vue'
const api = window.desk
const latest = ref({}),
  events = ref([]),
  syncVersion = ref(''),
  focus = ref(''),
  destination = ref('codex'),
  assignment = ref(null),
  model = ref(''),
  write = ref(false),
  folder = ref('')
let polling,
  reading = false
async function sync() {
  if (reading) return
  reading = true
  try {
    const state = await api.sync(syncVersion.value, page.value === 'team')
    const { snap, ...rest } = state
    latest.value = rest
    folder.value = rest.folder
    if (snap) {
      tasks.value = snap.tasks
      events.value = snap.events
      syncVersion.value = snap.version
      if (page.value === 'home') repaint()
    }
  } catch {
    latest.value = { ...latest.value, error: true }
  } finally {
    reading = false
  }
}
const page = ref('home'),
  tasks = ref([]),
  q = ref(''),
  docs = ref([]),
  count = ref(null),
  pending = ref(false),
  offline = ref(false),
  busy = ref(false)
const today = ref(day()),
  pick = ref(today.value),
  mode = ref('day'),
  cal = ref(null),
  notice = ref(''),
  modal = ref(null),
  draft = ref(null),
  preview = ref(null),
  proposal = ref(null)
const active = computed(() => tasks.value.filter((t) => !t.archived))
const complete = (t) => t.statusCode === 'done'
const rows = computed(() =>
  mode.value === 'archive'
    ? tasks.value.filter((t) => t.archived)
    : active.value.filter(
        (t) =>
          mode.value === 'all' ||
          (mode.value === 'late' ? t.extra.date < today.value && !complete(t) : t.extra.date === pick.value),
      ),
)
const late = computed(() => active.value.filter((t) => t.extra.date < today.value && !complete(t)).length)
const agenda = computed(() => active.value.filter((t) => t.extra.date === pick.value))
const done = computed(() => agenda.value.filter(complete).length)
const label = computed(() =>
  new Date(pick.value + 'T12:00:00').toLocaleDateString('zh-CN', {
    month: 'long',
    day: 'numeric',
    weekday: 'long',
  }),
)
let calendar,
  timer,
  flash,
  seq = 0,
  clock
function toast(value) {
  notice.value = value
  clearTimeout(flash)
  flash = setTimeout(() => (notice.value = ''), 4800)
}
async function act(fn) {
  if (busy.value) return
  busy.value = true
  try {
    await fn()
  } catch (e) {
    toast(
      e.message.includes('已变更')
        ? '任务已被其他客户端修改。草稿已保留，请核对后重新打开。'
        : e.message.split('Error: ').at(-1).slice(0, 100),
    )
  } finally {
    busy.value = false
  }
}
async function nav(key, text) {
  await api.switch(['duo', 'library'].includes(key) ? key : 'home', text)
  clearTimeout(flash)
  notice.value = ''
  page.value = key
  if (key === 'team') focus.value = text || ''
  sync()
  modal.value?.close()
  if (key === 'home') {
    await nextTick()
    calendar.updateSize()
    repaint()
    find()
  }
}
function repaint() {
  calendar.getEventSources().forEach((s) => s.remove())
  calendar.addEventSource(
    active.value.map((t) => ({
      id: t.id,
      title: t.title,
      start: t.extra.date,
      allDay: true,
      color: complete(t) ? '#aebdb7' : t.priorityCode === 'p0' ? '#c36042' : '#267661',
    })),
  )
}
function select(date) {
  pick.value = date
  mode.value = 'day'
  calendar.gotoDate(date)
  calendar.select(date)
}
async function find() {
  const n = ++seq
  pending.value = true
  try {
    const res = await api.find(q.value)
    if (n !== seq) return
    docs.value = res.items
    count.value = res.total
    offline.value = false
  } catch {
    if (n !== seq) return
    offline.value = true
    docs.value = []
    count.value = null
  } finally {
    if (n === seq) pending.value = false
  }
}
function search() {
  ++seq
  pending.value = true
  clearTimeout(timer)
  timer = setTimeout(find, 260)
}
function refreshHome() {
  if (page.value === 'home' && !modal.value?.open && !pending.value) find()
}
function open(t, doc) {
  preview.value = null
  proposal.value = null
  draft.value = t
    ? { ...t, date: t.extra.date, asset: t.extra.asset }
    : {
        title: doc?.title.slice(0, 160) || '',
        date: pick.value,
        asset: doc?.id || '',
        priorityCode: 'p2',
        statusCode: 'todo',
        description: doc?.url ? [doc.source, doc.url, doc.summary].filter(Boolean).join('\n') : '',
      }
  modal.value.showModal()
}
function read(id) {
  act(async () => {
    preview.value = await api.read(id)
    proposal.value = null
    modal.value.showModal()
  })
}
async function change(op, t) {
  const { id, updatedAt, date, title, description, priorityCode, statusCode, asset } = t
  tasks.value = await api.edit(op, {
    id,
    updatedAt,
    date: date || t.extra?.date,
    title,
    description,
    priorityCode,
    statusCode,
    asset: asset ?? t.extra?.asset,
  })
  modal.value.close()
  if (op === 'save' && date) select(date)
  repaint()
  toast(op === 'archive' ? '已移到归档，可随时恢复' : op === 'restore' ? '任务已恢复' : '已保存至本机')
}
function resetDialog() {
  draft.value = preview.value = proposal.value = null
  assignment.value = null
}
function transfer(t, where = 'codex') {
  destination.value = where
  assignment.value = t
  model.value = ''
  write.value = false
  proposal.value = [t.title, t.description].filter(Boolean).join('\n\n')
  preview.value = null
  modal.value.showModal()
}
async function dispatch() {
  const t = assignment.value
  if (destination.value === 'duo') return nav('duo', { id: t.id, text: proposal.value })
  const run = await api.send({
    id: t.id,
    revision: t.updatedAt,
    folder: folder.value,
    text: proposal.value,
    model: model.value.trim(),
    write: write.value,
  })
  if (run) await nav('team', t.id)
}
function backup() {
  act(async () => {
    const target = await api.backup()
    if (target) toast('任务备份已保存至 ' + target)
  })
}
onMounted(() => {
  calendar = new Calendar(cal.value, {
    plugins: [dayGrid, interaction],
    locale: zh,
    initialView: 'dayGridMonth',
    firstDay: 1,
    height: 310,
    headerToolbar: { left: 'title', right: 'backToday prev,next' },
    customButtons: { backToday: { text: '今天', click: () => select(day()) } },
    unselectAuto: false,
    fixedWeekCount: true,
    showNonCurrentDates: true,
    dayCellContent: (arg) => String(arg.date.getDate()),
    eventDisplay: 'list-item',
    dayMaxEvents: 1,
    dateClick: (e) => select(e.dateStr),
    eventClick: (e) => open(active.value.find((t) => t.id === e.event.id)),
    moreLinkClick: (e) => {
      select(day(e.date))
      return 'popover'
    },
  })
  calendar.render()
  select(today.value)
  sync()
  polling = setInterval(sync, 700)
  find()
  window.addEventListener('focus', refreshHome)
  clock = setInterval(() => {
    if (day() !== today.value) {
      const was = pick.value === today.value
      today.value = day()
      if (was) select(today.value)
    }
  }, 30000)
})
onBeforeUnmount(() => {
  clearInterval(polling)
  window.removeEventListener('focus', refreshHome)
  calendar?.destroy()
  clearTimeout(timer)
  clearTimeout(flash)
  clearInterval(clock)
})
</script>
<template>
  <aside>
    <div class="brand"><Orbit />个人工作台</div>
    <small>我的空间</small>
    <button
      v-for="[k, n, icon] in [
        ['home', '今日与计划', PanelsTopLeft],
        ['team', '协作台', MessagesSquare],
        ['index', '资料与记忆', Layers],
        ['radar', '信息订阅', Rss],
        ['access', '连接与权限', SlidersHorizontal],
        ['library', '藏页资料库', Library],
        ['duo', 'DuoAgent', Workflow],
      ]"
      :key="k"
      :class="{ on: page === k }"
      @click="act(() => nav(k))"
    >
      <component :is="icon" />{{ n }}
    </button>
    <button
      @click="
        act(async () => {
          if (await api.dsh()) toast('未找到本机 DSH')
        })
      "
    >
      <Orbit />DSH <ArrowUpRight class="end" />
    </button>
    <div class="spacer"></div>
    <button @click="backup"><ArrowDownToLine />备份任务</button>
    <button @click="api.folder"><Folder />数据目录</button>
    <footer>本机工作区 · v0.3</footer>
  </aside>
  <Team
    v-if="page === 'team'"
    :tasks="tasks"
    :events="events"
    :version="syncVersion"
    :state="latest"
    :focus="focus"
    @new="open()"
    @edit="open"
    @dispatch="transfer($event, 'codex')"
    @asset="read"
    @notify="toast"
    @prefs="nav('access')"
    @duo="act(() => nav('duo'))"
    @refresh="sync"
  />
  <Access
    v-if="page === 'access'"
    :state="latest"
    @notify="toast"
    @refresh="sync"
    @duo="act(() => nav('duo'))"
  />
  <Index
    v-if="page === 'index'"
    @read="read"
    @notify="toast"
    @new="open(null, $event)"
    @library="act(() => nav('library'))"
  />
  <Radar v-if="page === 'radar'" @task="open(null, $event)" @notify="toast" />
  <main v-show="page === 'home'">
    <header>
      <div>
        <div class="eyebrow">{{ pick === today ? '今天' : '计划日' }}　/　{{ pick.slice(0, 4) }}</div>
        <h1>{{ label }}</h1>
      </div>
      <div class="progress">
        <small>当日完成　{{ done }} / {{ agenda.length }}</small
        ><progress :value="done" :max="agenda.length || 1"></progress>
      </div>
      <button class="primary" @click="open()"><Plus />新建任务</button>
    </header>
    <button class="ticker" @click="nav('team', events.at(-1)?.task)">
      <GitBranch /><b>协作动态</b
      ><span>{{
        latest.error
          ? '连接中断，正在重试'
          : events.length
            ? tasks.find((t) => t.id === events.at(-1).task)?.title || '共享任务'
            : '进入协作台，查看智能体分工和留言'
      }}</span>
      <small v-if="events.length"
        >{{ events.at(-1).actor === 'user' ? '工作台' : events.at(-1).actor }} ·
        {{ new Date(events.at(-1).at).toLocaleTimeString('zh-CN') }}</small
      ><ChevronRight />
    </button>
    <div class="grid">
      <section class="plan">
        <div class="calendar" ref="cal"></div>
        <div class="tabs">
          <button
            v-for="[id, name] in [
              ['day', '当日'],
              ['late', '逾期 ' + late],
              ['all', '全部任务'],
              ['archive', '归档'],
            ]"
            :key="id"
            :class="{ on: mode === id }"
            @click="mode = id"
          >
            {{ name }}
          </button>
        </div>
        <div class="scroll">
          <div v-for="t in rows" :key="t.id" class="task" :class="{ done: complete(t) }">
            <button
              v-if="!t.archived"
              :aria-label="complete(t) ? '重新打开' : '完成'"
              class="tick"
              @click="act(() => change('save', { ...t, statusCode: complete(t) ? 'todo' : 'done' }))"
            >
              <Check v-if="complete(t)" /><Circle v-else />
            </button>
            <button class="title" :disabled="!!t.archived" @click="open(t)">
              <b>{{ t.title }}</b><small
                >{{ t.extra.date }} · {{ { p0: '紧急', p1: '高', p2: '普通', p3: '低' }[t.priorityCode] }} ·
                {{ { todo: '待办', doing: '进行中', done: '已完成' }[t.statusCode] }}</small
              >
            </button>
            <button v-if="!t.archived" title="查看协作和留言" @click="nav('team', t.id)">
              <MessagesSquare />
            </button>
            <button v-if="t.extra.asset" title="查看关联资料" @click="read(t.extra.asset)"><Link2 /></button>
            <button v-if="t.archived" @click="act(() => change('restore', t))"><Undo2 />恢复</button>
            <button v-else title="准备派单草稿" @click="transfer(t)"><Send />派单</button>
          </div>
          <div v-if="!rows.length" class="empty">
            <CalendarDays />{{
              mode === 'archive'
                ? '归档的任务可以在这里恢复'
                : mode === 'late'
                  ? '没有逾期任务'
                  : mode === 'all'
                    ? '暂无任务'
                    : '这一天还没有安排'
            }}<button v-if="mode === 'day' || mode === 'all'" @click="open()">添加任务</button>
          </div>
        </div>
      </section>
      <section class="assets">
        <div class="bar">
          <h2>从资料继续</h2>
          <small v-if="count !== null">{{ count }} 份{{ q ? '匹配' : '' }}</small
          ><button title="刷新资料" @click="find"><RefreshCw /></button>
        </div>
        <label class="search"
          ><Search /><input
            v-model="q"
            type="search"
            maxlength="180"
            placeholder="查找对话、笔记或原文"
            @input="search"
            @keydown.enter="find"
        /></label>
        <div class="scroll">
          <div class="empty" v-if="pending">正在读取藏页…</div>
          <div class="empty" v-else-if="offline">
            藏页暂时离线，任务仍可使用<button @click="find">重新连接</button>
          </div>
          <div class="empty" v-else-if="!docs.length">没有找到匹配的资料</div>
          <article v-else v-for="d in docs" :key="d.id">
            <button class="title" @click="read(d.id)">
              <small
                ><Notebook />{{ d.source }}　·　{{ new Date(d.updated).toLocaleDateString('zh-CN') }}</small
              ><b>{{ d.title }}</b
              ><span>{{ d.summary }}</span>
            </button>
            <button title="从资料创建任务" @click="open(null, d)"><Plus /></button>
          </article>
        </div>
        <button class="more" @click="act(() => nav('library'))">打开完整资料库 <ChevronRight /></button>
      </section>
    </div>
  </main>
  <dialog ref="modal" @close="resetDialog">
    <button class="close" aria-label="关闭" @click="modal.close()"><X /></button>
    <template v-if="proposal !== null"
      ><h2>准备派单</h2>
      <div class="chips">
        <button :class="{ chosen: destination === 'codex' }" @click="destination = 'codex'">Codex</button
        ><button :class="{ chosen: destination === 'duo' }" @click="destination = 'duo'">DuoAgent</button>
      </div>
      <p v-if="destination === 'duo'">
        只把下方文字填到本机
        DuoAgent。请在派单页核对外发内容、服务和费用。原样确认派单后，步骤和模型回写本任务。资料正文不会自动附加。
      </p>
      <template v-else>
        <div class="bar">
          <small>{{ folder }}</small
          ><button
            class="soft"
            @click="
              act(async () => {
                folder = await api.choose()
              })
            "
          >
            更换目录
          </button>
        </div>
        <div class="row">
          <input v-model="model" placeholder="默认模型，可指定" maxlength="100" /><select v-model="write">
            <option :value="false">只读沙箱</option>
            <option v-if="latest.policy?.workspaceWrite" :value="true">工作区可写</option>
          </select>
        </div>
        <p>
          确认后由 Codex CLI
          执行，可能消耗额度。只传下方文字，不自动附加关联原文。关闭窗口会在执行期间最小化。
        </p>
      </template>
      <textarea v-model="proposal" maxlength="6000" rows="6"></textarea>
      <button
        v-if="destination === 'codex' && !latest.policy?.codexLaunch"
        class="primary"
        @click="nav('access')"
      >
        前往权限页开启 Codex 派单
      </button>
      <button v-else class="primary" :disabled="!proposal.trim() || busy" @click="act(dispatch)">
        {{ destination === 'duo' ? '填入草稿，暂不发送' : '核对后发送给 Codex' }} <ChevronRight /></button
    ></template>
    <template v-else-if="preview"
      ><h2>{{ preview.title }}</h2>
      <p>{{ preview.source }} · 最新版 {{ preview.head.slice(0, 8) }} · 最多显示末尾 12000 字</p>
      <pre>{{ preview.text || '请在藏页查看原件。' }}</pre>
      <button class="primary" @click="open(null, preview)"><Plus />从资料创建任务</button></template
    >
    <form v-else-if="draft" @submit.prevent="act(() => change('save', draft))">
      <h2>{{ draft.id ? '编辑任务' : '新建任务' }}</h2>
      <p v-if="draft.asset">已关联藏页资料，保存后可回到最新原文。</p>
      <label
        >任务名称<input
          autofocus
          v-model.trim="draft.title"
          maxlength="160"
          required
          placeholder="这次要完成什么？"
      /></label>
      <div class="row">
        <label>日期<input type="date" v-model="draft.date" required /></label>
        <label
          >优先级<select v-model="draft.priorityCode">
            <option value="p0">紧急</option>
            <option value="p1">高</option>
            <option value="p2">普通</option>
            <option value="p3">低</option>
          </select></label
        >
        <label
          >状态<select v-model="draft.statusCode">
            <option value="todo">待办</option>
            <option value="doing">进行中</option>
            <option value="done">已完成</option>
          </select></label
        >
      </div>
      <label
        >备注<textarea
          v-model="draft.description"
          rows="4"
          maxlength="5000"
          placeholder="补充具体要求或下一步"
        ></textarea>
      </label>
      <div class="row">
        <button type="button" v-if="draft.id" @click="act(() => change('archive', draft))">
          <Archive />归档
        </button>
        <div class="spacer"></div>
        <button class="primary" :disabled="busy || !draft.title">保存任务</button>
      </div>
    </form>
    <p v-if="notice">{{ notice }}</p>
  </dialog>
  <div class="notice" v-if="notice && !modal?.open">{{ notice }}</div>
</template>
