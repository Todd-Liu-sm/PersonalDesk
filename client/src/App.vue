<script setup>
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue';
import {
  Search,
  Plus,
  Upload,
  Star,
  ArrowDownWideNarrow,
  ListFilter,
  X,
  Check,
  CheckCircle2,
  PanelLeft,
  AlertCircle,
  ChevronLeft,
  ChevronRight,
  Inbox,
  FileText,
  LoaderCircle,
  Power,
  ExternalLink,
  BookOpen,
  Wifi,
  HardDrive,
} from '@lucide/vue';
import Sidebar from './Sidebar.vue';
import SourceBadge from './SourceBadge.vue';
import Welcome from './Welcome.vue';
import ImportDialog from './ImportDialog.vue';
import InboxDialog from './InboxDialog.vue';
import SharingDialog from './SharingDialog.vue';
import BackupDialog from './BackupDialog.vue';
import ConnectDialog from './ConnectDialog.vue';
import Editor from './Editor.vue';
import Reader from './Reader.vue';
import Dialog from './Dialog.vue';
import { api, connect, explain, query, kinds, dateText, sourceName, secondWindow, sizeText } from './api.js';

const library = ref(''),
  info = ref(null),
  screen = ref(null),
  doc = ref(null);
const blank = () => ({ lane: 'all', platform: '', project: '', q: '', kind: '', sort: 'recent', offset: 0 });
const filters = ref(blank()),
  search = ref(),
  listEl = ref(),
  reader = ref();
const busy = ref(false),
  notice = ref(null),
  modal = ref(''),
  editor = ref(null),
  panel = ref(''),
  dialogError = ref('');
const bootError = ref(''),
  newName = ref(''),
  online = ref('connecting'),
  closed = ref(false),
  importing = ref([]);
const mobileOpen = ref(false),
  mobileRead = ref(false),
  moving = ref(false),
  focus = ref('');
const base = computed(() => '/api/' + library.value);
const empty = computed(() => screen.value && !screen.value.counts.total && !screen.value.counts.trash);
const selection = ref(''),
  history = ref(''),
  viewing = ref(false);
const lanes = { all: '全部资料', star: '已收藏', review: '待核对', trash: '回收站' };
const sortModes = { recent: '最近更新', created: '最近导入', name: '标题顺序', old: '最早更新' };
const title = computed(
  () => filters.value.project || sourceName(filters.value.platform) || lanes[filters.value.lane],
);
const liveText = computed(
  () => ({ live: '实时连接', connecting: '连接中', offline: '已断开' })[online.value],
);
const page = 60;
let seq = 0,
  contentSeq = 0,
  toastTimer,
  searchTimer,
  syncTimer,
  stop,
  known = 0;

function message(text, error = false) {
  clearTimeout(toastTimer);
  notice.value = { text, error };
  toastTimer = window.setTimeout(() => (notice.value = null), error ? 7500 : 3200);
}
function handle(e) {
  if (e.status === 401) bootError.value = explain(e);
  else if (!screen.value) bootError.value = explain(e);
  else message(explain(e), true);
}
function open(name) {
  mobileOpen.value = false;
  panel.value = '';
  dialogError.value = '';
  modal.value = name;
}
function close() {
  modal.value = '';
  importing.value = [];
  editor.value = null;
  dialogError.value = '';
}
async function loadDoc(id = selection.value, version = history.value) {
  const call = ++contentSeq;
  if (!id) {
    doc.value = null;
    viewing.value = false;
    mobileRead.value = false;
    return;
  }
  viewing.value = true;
  try {
    const result = await api(base.value + '/detail/' + id + query({ version: version || undefined }));
    if (call !== contentSeq || id !== selection.value) return;
    doc.value = result;
    if (result.rev > (screen.value?.rev || 0)) signal(result.rev);
  } catch (e) {
    if (call === contentSeq) handle(e);
  } finally {
    if (call === contentSeq) viewing.value = false;
  }
}
async function refresh(preferred, reset = false) {
  const call = ++seq;
  const old = selection.value;
  const f = { ...filters.value };
  try {
    const result = await api(base.value + '/screen' + query({ ...f, limit: page }));
    if (call !== seq) return;
    if (result.offset > 0 && !result.items.length) {
      filters.value.offset = 0;
      return refresh(preferred, true);
    }
    screen.value = result;
    bootError.value = '';
    const id =
      [preferred, selection.value].find((key) => key && result.items.some((r) => r.id === key)) ||
      result.items[0]?.id ||
      '';
    selection.value = id;
    if (old !== id || reset) {
      history.value = '';
      focus.value = '';
    }
    const row = result.items.find((i) => i.id === id);
    if (
      !doc.value ||
      doc.value.item.id !== id ||
      doc.value.item.stamp !== row?.stamp ||
      doc.value.rev !== result.rev ||
      reset ||
      (!!history.value && history.value !== doc.value.version)
    )
      await loadDoc();
    if (call === seq && known > result.rev) signal(known);
    if (reset && listEl.value) listEl.value.scrollTop = 0;
  } catch (e) {
    if (call === seq) handle(e);
  }
}
function signal(rev) {
  known = Math.max(known, rev);
  if (rev <= (screen.value?.rev || 0) || syncTimer) return;
  // 合并同批变化，但不因连续写入反复延后首个刷新。
  const current = library.value;
  syncTimer = setTimeout(async () => {
    const previous = screen.value?.rev || 0;
    if (known > previous) await refresh();
    if (current !== library.value) return;
    syncTimer = null;
    if (screen.value?.rev > previous && known > screen.value.rev) signal(known);
  }, 24);
}
function chooseAsset(id) {
  mobileRead.value = true;
  if (selection.value === id && doc.value?.item.id === id && !history.value) return;
  history.value = '';
  focus.value = '';
  selection.value = id;
  loadDoc();
}
function version(vid, node = '') {
  history.value = vid;
  focus.value = node;
  loadDoc();
}
async function lists() {
  info.value = await api('/api/libraries');
}
async function choose(id) {
  close();
  clearTimeout(searchTimer);
  clearTimeout(syncTimer);
  syncTimer = null;
  stop?.();
  ++seq;
  ++contentSeq;
  library.value = id;
  selection.value = '';
  history.value = '';
  focus.value = '';
  known = 0;
  screen.value = null;
  doc.value = null;
  filters.value = blank();
  panel.value = '';
  mobileOpen.value = false;
  mobileRead.value = false;
  online.value = 'connecting';
  sessionStorage.setItem('library', id);
  stop = connect(id, signal, (v) => (online.value = v));
  await refresh('', true);
}
async function boot() {
  try {
    await lists();
    const saved = sessionStorage.getItem('library');
    await choose(info.value.libraries.some((l) => l.id === saved && !l.broken) ? saved : info.value.default);
  } catch (e) {
    handle(e);
  }
}
function navigate(values = {}) {
  clearTimeout(searchTimer);
  filters.value = { ...blank(), ...values };
  panel.value = '';
  mobileOpen.value = false;
  mobileRead.value = false;
  selection.value = '';
  refresh('', true);
}
async function openShared(row) {
  close();
  clearTimeout(searchTimer);
  filters.value = { ...blank(), q: row.filename };
  await refresh(row.id, true);
  if (selection.value !== row.id) return message('资料有变动，请刷新共享中心。', true);
  mobileRead.value = true;
  await nextTick();
  if (row.version && doc.value?.version !== row.version) message('原文已换版，当前展示最新内容。');
  else if (row.version) reader.value?.focusLine(row.offset);
}
function filter(values) {
  filters.value = { ...filters.value, offset: 0, ...values };
  panel.value = '';
  mobileRead.value = false;
  refresh(undefined, true);
}
function find() {
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => filter({ q: filters.value.q }), 180);
}
async function create(demo = false) {
  busy.value = true;
  try {
    const answer = await api('/api/library', { name: newName.value, demo });
    newName.value = '';
    await openLibrary(answer.id);
  } catch (e) {
    if (modal.value) dialogError.value = explain(e);
    else handle(e);
  } finally {
    busy.value = false;
  }
}
async function openLibrary(id) {
  await lists();
  await choose(id);
}
async function imported(res) {
  close();
  filters.value = blank();
  await refresh(res.selected, true);
  if (res.selected) mobileRead.value = true;
  message(
    '已归档 ' +
      res.summary.files +
      ' 个文件，新增 ' +
      res.summary.assets +
      ' 份资料、' +
      res.summary.versions +
      ' 个版本',
  );
}
function edit(opts) {
  editor.value = opts;
  open('editor');
}
async function saved(mode) {
  close();
  if (mode === 'select') history.value = '';
  await refresh(undefined, mode === 'select');
  if (mode === 'write' || mode === 'withdraw') reader.value?.switchTab('notes');
  if (mode === 'archived') mobileRead.value = false;
  message(
    {
      archived: '已移到回收站，相关授权已移除',
      select: '当前版本已更新',
      withdraw: '记录已撤回',
      organize: '整理已保存',
      revise: '新版本已保存，历史内容可在“版本与来源”查看',
      write: '记录已保存',
    }[mode],
  );
}
async function quit() {
  try {
    await api('/api/quit', {});
    stop?.();
    close();
    closed.value = true;
    sessionStorage.removeItem('local_access');
    sessionStorage.removeItem('library');
  } catch (e) {
    handle(e);
  }
}
function keys(e) {
  if (modal.value || closed.value) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
    e.preventDefault();
    mobileRead.value = false;
    search.value?.focus();
    search.value?.select();
  }
  if (e.key === 'Escape') {
    panel.value = '';
    mobileOpen.value = false;
    mobileRead.value = false;
  }
  if (
    ['ArrowUp', 'ArrowDown'].includes(e.key) &&
    !['INPUT', 'SELECT', 'TEXTAREA'].includes(e.target.tagName)
  ) {
    const pos = screen.value?.items.findIndex((i) => i.id === selection.value);
    const next = screen.value?.items[pos + (e.key === 'ArrowUp' ? -1 : 1)];
    if (next) {
      e.preventDefault();
      chooseAsset(next.id);
      nextTick(() => listEl.value?.querySelector('.selected')?.scrollIntoView({ block: 'nearest' }));
    }
  }
}
function drag(e) {
  e.preventDefault();
  if (!modal.value && e.dataTransfer?.types?.includes('Files')) moving.value = true;
}
function drop(e) {
  e.preventDefault();
  moving.value = false;
  if (modal.value || !screen.value) return;
  importing.value = Array.from(e.dataTransfer.files);
  if (importing.value.length) open('import');
}
function visible() {
  if (document.visibilityState === 'visible' && screen.value && !closed.value) {
    refresh();
    lists().catch(handle);
  }
}
onMounted(() => {
  boot();
  window.addEventListener('keydown', keys);
  window.addEventListener('dragover', drag);
  window.addEventListener('drop', drop);
  document.addEventListener('visibilitychange', visible);
});
onBeforeUnmount(() => {
  clearTimeout(searchTimer);
  clearTimeout(toastTimer);
  clearTimeout(syncTimer);
  stop?.();
  window.removeEventListener('keydown', keys);
  window.removeEventListener('dragover', drag);
  window.removeEventListener('drop', drop);
  document.removeEventListener('visibilitychange', visible);
});
</script>
<template>
  <div class="launch" v-if="closed || bootError || !screen">
    <img src="/mark.svg" alt="" />
    <h1>藏页</h1>
    <p v-if="closed">本机服务已退出，可以关闭这个窗口。</p>
    <template v-else-if="bootError"
      ><p>{{ bootError }}</p>
      <button
        class="btn"
        @click="
          bootError = '';
          boot();
        "
      >
        重试连接
      </button></template
    >
    <template v-else
      ><LoaderCircle class="spin" />
      <p>正在打开本机资料库…</p></template
    >
  </div>
  <main
    v-else
    class="app-shell"
    :class="{ 'nav-open': mobileOpen, 'has-selection': mobileRead && selection }"
  >
    <Sidebar
      :screen="screen"
      :filters="filters"
      :library="library"
      :libraries="info.libraries"
      @choose="choose"
      @close="mobileOpen = false"
      @navigate="navigate"
      @dialog="open"
      @demo="create(true)"
    />
    <div class="drawer-overlay" v-if="mobileOpen" @click="mobileOpen = false"></div>
    <div class="desk">
      <header class="topbar">
        <button class="icon mobile nav-button" aria-label="打开导航" @click="mobileOpen = true">
          <PanelLeft />
        </button>
        <div class="searchbox">
          <Search /><input
            ref="search"
            type="search"
            placeholder="搜索标题、正文、文件名或标签"
            v-model="filters.q"
            @input="find"
            @keydown.enter="filter({ q: filters.q })"
            aria-label="搜索资料"
          />
          <kbd v-if="!filters.q">Ctrl K</kbd>
        </div>
        <div class="top-actions">
          <button
            class="demo-label"
            title="切换到个人资料库"
            v-if="screen.library.demo"
            @click="choose(info.default)"
          >
            <BookOpen />示例库 <span>· 返回个人库</span>
          </button>
          <button
            class="connection-state"
            :class="online"
            @click="open('settings')"
            :title="'本机修订号 ' + screen.rev"
          >
            <i></i><span>{{ liveText }}</span>
          </button>
          <button class="btn primary" @click="open('import')"><Plus />导入资料</button>
        </div>
      </header>
      <div class="disconnected" v-if="online === 'offline'">
        与本机服务断开，正在重连。当前内容可能不是最新版本。
      </div>
      <Welcome v-if="empty" @dialog="open" @demo="create(true)" />
      <div class="panes" v-else>
        <section class="listcol">
          <header class="list-head">
            <div class="list-title">
              <h2>{{ title }}</h2>
              <span>{{ screen.total }}</span>
              <button
                class="icon"
                title="排序"
                aria-label="排序"
                :class="{ chosen: panel === 'sort' }"
                @click="panel = panel === 'sort' ? '' : 'sort'"
              >
                <ArrowDownWideNarrow />
              </button>
              <button
                class="icon"
                title="筛选"
                aria-label="筛选"
                :class="{ chosen: filters.kind || panel === 'kind' }"
                @click="panel = panel === 'kind' ? '' : 'kind'"
              >
                <ListFilter />
              </button>
            </div>
            <div class="tapout" v-if="panel" @click="panel = ''"></div>
            <div v-if="panel" class="popup">
              <span class="eyebrow">{{ panel === 'kind' ? '资料类型' : '排序方式' }}</span>
              <template v-if="panel === 'kind'">
                <button @click="filter({ kind: '' })">全部类型<Check v-if="!filters.kind" /></button>
                <button v-for="k in screen.groups.kind" :key="k.name" @click="filter({ kind: k.name })">
                  {{ kinds[k.name] }}<Check v-if="filters.kind === k.name" />
                </button>
              </template>
              <template v-else>
                <button v-for="(label, key) in sortModes" :key="key" @click="filter({ sort: key })">
                  {{ label }}<Check v-if="filters.sort === key" />
                </button>
              </template>
            </div>
            <div class="crumbfilter" v-if="filters.kind || filters.q || filters.sort !== 'recent'">
              <button class="pill" v-if="filters.kind" @click="filter({ kind: '' })">
                {{ kinds[filters.kind] }}<X />
              </button>
              <button class="pill" v-if="filters.q" @click="filter({ q: '' })">
                <span>“{{ filters.q }}”</span><X />
              </button>
              <button class="pill" v-if="filters.sort !== 'recent'" @click="filter({ sort: 'recent' })">
                {{ sortModes[filters.sort] }}<X />
              </button>
            </div>
          </header>
          <div class="list-scroll" ref="listEl">
            <button
              v-for="r in screen.items"
              :key="r.id"
              class="asset-row"
              :class="{ selected: r.id === selection }"
              :aria-current="r.id === selection ? 'true' : undefined"
              @click="chooseAsset(r.id)"
            >
              <div class="row-main">
                <SourceBadge :platform="r.platform" :kind="r.kind" /><strong>{{ r.title }}</strong>
                <Star v-if="r.favorite" class="starred" /><span
                  v-if="r.needs_check"
                  class="check-dot"
                  title="待核对"
                ></span>
              </div>
              <p>{{ r.summary }}</p>
              <div class="row-info">
                <span>{{ sourceName(r.platform) }}</span><template v-if="r.project"
                  ><i></i><span>{{ r.project }}</span></template
                >
                <time :title="dateText(r.updated, true)">{{ dateText(r.updated) }}</time>
              </div>
            </button>
            <div v-if="!screen.total" class="empty">
              <Inbox />
              <h3>{{ filters.q ? '没找到匹配的资料' : '这里还没有资料' }}</h3>
              <p>
                {{
                  filters.lane === 'review' ? '暂时没有需要你核对的内容。' : '试试清除筛选，或导入新的文件。'
                }}
              </p>
              <button class="btn" @click="navigate()">查看全部资料</button>
            </div>
          </div>
          <footer v-if="screen.total > page" class="paging">
            <button
              class="icon"
              aria-label="上一页"
              :disabled="!filters.offset"
              @click="filter({ offset: filters.offset - page })"
            >
              <ChevronLeft />
            </button>
            {{ filters.offset + 1 }}–{{ filters.offset + screen.items.length }} / {{ screen.total }}
            <button
              class="icon"
              aria-label="下一页"
              :disabled="filters.offset + page >= screen.total"
              @click="filter({ offset: filters.offset + page })"
            >
              <ChevronRight />
            </button>
          </footer>
        </section>
        <Reader
          v-if="doc && doc.item.id === selection"
          ref="reader"
          :base="base"
          :doc="doc"
          :focus="focus"
          @message="message"
          @version="version"
          @edit="edit"
          @refresh="refresh()"
          @back="mobileRead = false"
          @jump="(r) => version(r.version, r.node)"
        />
        <div v-else class="empty idle">
          <LoaderCircle v-if="viewing" class="spin" /><template v-else
            ><FileText /><span>选择一份资料查看内容</span></template
          >
        </div>
      </div>
    </div>
    <datalist id="projects">
      <option v-for="p in screen.groups.project" :key="p.name" :value="p.name" />
    </datalist>
    <div class="dragover" v-if="moving" @dragleave="moving = false">
      <div><Upload />松开文件，开始预览</div>
    </div>
    <ImportDialog
      v-if="modal === 'import'"
      :base="base"
      :project="filters.project"
      :initial="importing"
      :demo="Boolean(screen.library.demo)"
      @close="close"
      @finish="imported"
    />
    <InboxDialog v-if="modal === 'inbox'" :base="base" :screen="screen" @close="close" />
    <SharingDialog
      v-if="modal === 'sharing'"
      :base="base"
      :screen="screen"
      @close="close"
      @select="openShared"
      @connect="open('connect')"
    />
    <ConnectDialog
      v-if="modal === 'connect'"
      :base="base"
      :screen="screen"
      :current="doc?.item"
      @close="close"
      @changed="refresh()"
    />
    <BackupDialog
      v-if="modal === 'transfer'"
      :base="base"
      :screen="screen"
      @close="close"
      @choose="openLibrary"
    />
    <Editor
      v-if="modal === 'editor'"
      :initial="editor"
      :base="base"
      :live="doc"
      @close="close"
      @save="saved"
    />
    <Dialog v-if="modal === 'new'" title="新建资料库" :busy="busy" @close="close">
      <label
        >资料库名称<input
          v-model="newName"
          maxlength="48"
          autofocus
          placeholder="例如，工作资料"
          @keydown.enter="newName.trim() && !busy && create()"
      /></label>
      <p class="hint">不同资料库的原件、项目和访问授权彼此独立。</p>
      <p v-if="dialogError" class="error">{{ dialogError }}</p>
      <template #actions
        ><button class="btn" @click="close">取消</button
        ><button class="btn primary" :disabled="!newName.trim() || busy" @click="create()">
          新建
        </button></template
      >
    </Dialog>
    <Dialog
      v-if="modal === 'settings'"
      title="本机与设置"
      :sub="'藏页 ' + info.version + ' · ' + screen.library.name"
      @close="close"
    >
      <div class="feature">
        <HardDrive />
        <div>
          <h3>数据位置</h3>
          <p>{{ info.path }}</p>
        </div>
      </div>
      <p>
        资料与备份默认未加密。请保护本机账户与导出包。此服务仅监听本机，关闭标签页后仍可供已授权应用查询。
      </p>
      <div class="notice">
        <Wifi />
        <div>
          {{ liveText }} · 修订 {{ screen.rev
          }}<br />这里显示与本机服务的连接状态。其他软件需要接入后主动查询，手动导出的对话需再次导入才会更新。
        </div>
      </div>
      <div class="numbers">
        <div>
          <b>{{ screen.counts.total }}</b>资料
        </div>
        <div>
          <b>{{ screen.counts.versions }}</b>版本
        </div>
        <div>
          <b>{{ screen.counts.records }}</b>记录
        </div>
        <div>
          <b>{{ sizeText(screen.counts.bytes) }}</b>原件大小
        </div>
      </div>
      <button class="link" @click="secondWindow"><ExternalLink />在另一个窗口打开管理器</button>
      <template #actions>
        <button class="btn danger left" @click="open('quit')"><Power />退出本机服务</button
        ><button class="btn" @click="close">关闭</button>
      </template>
    </Dialog>
    <Dialog v-if="modal === 'quit'" title="退出本机服务？" @close="close">
      <p>其他窗口和已接入的智能体将暂停更新。重新启动藏页后，已有授权仍可使用。</p>
      <template #actions
        ><button class="btn" @click="close">取消</button
        ><button class="btn destructive" @click="quit">退出服务</button></template
      >
    </Dialog>
  </main>
  <div v-if="notice" class="toast" :class="{ bad: notice.error }" role="status" @click="notice = null">
    <AlertCircle v-if="notice.error" /><CheckCircle2 v-else />{{ notice.text }}
  </div>
</template>
