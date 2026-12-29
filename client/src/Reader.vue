<script setup>
import { ref, computed, watch, nextTick, onUnmounted } from 'vue';
import {
  ChevronLeft,
  Star,
  FolderInput,
  FileDown,
  MoreHorizontal,
  ChevronRight,
  GitBranch,
  Quote,
  BookmarkCheck,
  Trash2,
  ArchiveRestore,
  File,
  Plus,
  Copy,
  ArrowDownToLine,
  Paperclip,
  Pencil,
  TextQuote,
  History,
} from '@lucide/vue';
import SourceBadge from './SourceBadge.vue';
import {
  api,
  dateText,
  sizeText,
  download,
  previewImage,
  sourceName,
  explain,
  roles,
  kinds,
  labels,
  query,
} from './api.js';

const props = defineProps({ doc: Object, base: String, focus: String });
const emit = defineEmits(['back', 'edit', 'version', 'refresh', 'message', 'jump']);
const item = computed(() => props.doc.item);
const current = computed(() => item.value.head === props.doc.version);
const source = computed(() => props.doc.inputs[0]);
const editable = computed(() => !item.value.archived && current.value);
const rowMenu = ref(false),
  tab = ref('read'),
  scroller = ref(),
  picture = ref(''),
  imageFailed = ref(false);
const content = ref(null),
  highlighted = ref(''),
  count = ref(60),
  otherCount = ref(60);
const live = computed(() => props.doc.records.filter((r) => r.effective));
const decisions = computed(() => live.value.filter((r) => r.kind === 'decision'));
const states = { pending: '待核对', withdrawn: '已撤回', replaced: '已被更正', dismissed: '已忽略' };
const versionNum = computed(
  () => props.doc.versions.length - props.doc.versions.findIndex((r) => r.id === props.doc.version),
);
const tabs = computed(() => [
  ['read', item.value.kind === 'chat' ? '对话' : '正文', props.doc.messages.length],
  ['notes', '记录', props.doc.records.length],
  ['versions', '版本与来源', props.doc.versions.length],
]);
let flashTimer,
  imgEpoch = 0;
function edit(mode, extra = {}) {
  rowMenu.value = false;
  emit('edit', { mode, doc: props.doc, ...extra });
}
function switchTab(next) {
  tab.value = next;
  if (scroller.value) scroller.value.scrollTop = 0;
}
function showVersion(id) {
  switchTab('read');
  emit('version', id === item.value.head ? '' : id);
}
async function update(op, extra = {}) {
  try {
    const route = ['favorite', 'archived'].includes(op) ? 'edit' : 'record';
    await api(props.base + '/' + route + '/' + item.value.id, { stamp: item.value.stamp, op, ...extra });
    emit('refresh');
    if (op === 'accept') emit('message', '已保留提议，归属仍为原智能体');
    if (op === 'dismiss') emit('message', '已忽略提议');
  } catch (e) {
    emit('message', explain(e), true);
  }
}
async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
    emit('message', '已复制');
  } catch {
    emit('message', '剪贴板不可用，请选中文字复制。', true);
  }
}
async function original(src, index) {
  rowMenu.value = false;
  try {
    const name = index === undefined ? src.name : src.entries[index].name.split('/').at(-1);
    await download(props.base + '/original/' + src.id + query({ member: index }), name);
  } catch (e) {
    emit('message', explain(e), true);
  }
}
async function focusMessage(id) {
  const index = props.doc.messages.findIndex((m) => m.id === id);
  if (index < 0) {
    emit('message', '这条原文属于其他分支，请在相应版本核对。');
    return;
  }
  tab.value = 'read';
  count.value = Math.max(count.value, index + 1);
  await nextTick();
  highlighted.value = id;
  content.value
    ?.querySelector('[data-index="' + index + '"]')
    ?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  clearTimeout(flashTimer);
  flashTimer = setTimeout(() => (highlighted.value = ''), 2400);
}
async function updateImage() {
  const epoch = ++imgEpoch;
  if (picture.value) URL.revokeObjectURL(picture.value);
  picture.value = '';
  imageFailed.value = false;
  if (item.value.kind !== 'image') return;
  const type = source.value.name.split('.').at(-1).toLowerCase();
  try {
    const url = await previewImage(
      props.base + '/original/' + source.value.id,
      'image/' + (type === 'jpg' ? 'jpeg' : type),
    );
    if (epoch === imgEpoch) picture.value = url;
    else URL.revokeObjectURL(url);
  } catch {
    imageFailed.value = true;
  }
}
watch(
  () => [props.doc.version, props.doc.choice].join('/'),
  () => {
    count.value = 60;
    otherCount.value = 60;
    rowMenu.value = false;
    switchTab('read');
    updateImage();
    if (props.focus) nextTick(() => focusMessage(props.focus));
  },
  { immediate: true },
);
watch(
  () => props.focus,
  (id) => {
    if (id) focusMessage(id);
  },
);
onUnmounted(() => {
  clearTimeout(flashTimer);
  imgEpoch++;
  if (picture.value) URL.revokeObjectURL(picture.value);
});
const excerpt = ref(null);
async function focusLine(offset) {
  const text = props.doc.messages[0]?.text;
  if (!text) return;
  tab.value = 'read';
  const start = Array.from(text).slice(0, offset).join('').length;
  const end = text.indexOf('\n', start);
  excerpt.value = { version: props.doc.version, start, end: end < 0 ? text.length : end };
  await nextTick();
  content.value?.querySelector('mark')?.scrollIntoView({ block: 'center' });
}
defineExpose({ switchTab, focusMessage, focusLine });
</script>
<template>
  <section class="reader" aria-label="资料详情" @keydown.esc="rowMenu = false">
    <div class="reader-top">
      <button class="icon mobile" aria-label="返回列表" @click="emit('back')"><ChevronLeft /></button>
      <div class="crumb">
        <SourceBadge :platform="item.platform" :kind="item.kind" />{{ sourceName(item.platform) }}
        <ChevronRight /> <span>{{ item.project || kinds[item.kind] }}</span>
      </div>
      <div class="actions">
        <button
          v-if="!item.archived"
          class="icon"
          :class="{ starred: item.favorite }"
          :title="item.favorite ? '取消收藏' : '收藏'"
          :aria-label="item.favorite ? '取消收藏' : '收藏'"
          @click="update('favorite', { value: !item.favorite })"
        >
          <Star />
        </button>
        <button class="icon" aria-label="下载原件" title="下载原件" @click="original(source)">
          <ArrowDownToLine />
        </button>
        <button
          class="icon"
          aria-label="更多操作"
          title="更多操作"
          :aria-expanded="rowMenu"
          @click="rowMenu = !rowMenu"
        >
          <MoreHorizontal />
        </button>
        <div v-if="rowMenu" class="tapout" @click="rowMenu = false"></div>
        <div v-if="rowMenu" class="popup">
          <button v-if="!item.archived" @click="edit('organize')"><FolderInput />整理资料</button>
          <button
            @click="
              rowMenu = false;
              copy(doc.version);
            "
          >
            <Copy />复制版本 ID
          </button>
          <button v-if="!item.archived" class="danger" @click="edit('archived')"><Trash2 />移到回收站</button>
          <button
            v-else
            @click="
              rowMenu = false;
              update('archived', { value: false });
            "
          >
            <ArchiveRestore />还原资料
          </button>
        </div>
      </div>
    </div>
    <div class="reading-scroll" ref="scroller">
      <article class="reading-frame" ref="content">
        <header class="titleblock">
          <h1>{{ current ? item.title : doc.original_title }}</h1>
          <div class="meta">
            <span>{{ source.source }}</span><i></i
            ><span
              >{{ dateText(source.created, true) }}
              {{ source.mode === 'revision' ? '库内编辑' : '导入' }}</span
            >
            <template v-if="doc.versions.length > 1"
              ><i></i><span>版本 {{ versionNum }}</span></template
            >
          </div>
          <div class="tags">
            <span v-for="tag in item.tags" :key="tag"># {{ tag }}</span>
            <button v-if="editable" class="textbutton" @click="edit('organize')"><Pencil />整理资料</button>
            <button
              v-if="editable && item.kind === 'document' && doc.messages[0]?.text.length <= 150000"
              class="textbutton"
              @click="edit('revise')"
            >
              <File />编辑正文
            </button>
          </div>
        </header>
        <div v-if="item.archived" class="notice warn between">
          当前在回收站中<button class="link" @click="update('archived', { value: false })">还原资料</button>
        </div>
        <div v-else-if="!current" class="notice warn wrap">
          <span>正在查看历史版本</span>
          <button class="link" @click="showVersion(item.head)">回到当前</button>
          <button class="link" @click="edit('select')">设为当前</button>
        </div>
        <div class="tabs">
          <button
            v-for="[id, title, total] in tabs"
            :key="id"
            :class="{ active: tab === id }"
            @click="switchTab(id)"
          >
            {{ title }}<small v-if="total && (item.kind === 'chat' || id !== 'read')">{{ total }}</small>
          </button>
        </div>
        <template v-if="tab === 'read'">
          <div v-if="doc.cited" class="decision">
            <header><TextQuote />原始引用 · {{ doc.cited.title }}</header>
            <p>{{ doc.cited.text }}</p>
            <button class="link" @click="copy(doc.cited.ref)"><Copy />复制引用</button>
          </div>
          <div class="decision" v-if="decisions.length">
            <header>
              <BookmarkCheck />当前决定<button class="link" @click="switchTab('notes')">
                全部记录 <ChevronRight />
              </button>
            </header>
            <p>{{ decisions[0].body }}</p>
            <button class="link" @click="focusMessage(decisions[0].node)"><TextQuote />定位原文</button>
            <small v-if="decisions.length > 1">另有 {{ decisions.length - 1 }} 条本人决定</small>
          </div>
          <button
            v-if="item.needs_check && current"
            class="notice warn between"
            @click="switchTab(item.ready ? 'notes' : 'versions')"
          >
            {{ item.reason }} <ChevronRight />
          </button>
          <div v-if="doc.messages.length" class="messages" :class="{ document: item.kind !== 'chat' }">
            <div class="thread-meta" v-if="item.kind === 'chat'">
              <b>{{ doc.messages.length }} 条消息</b>
              <button class="textbutton" v-if="doc.others.length" @click="switchTab('versions')">
                <GitBranch />另有 {{ doc.others.length }} 条分支消息
              </button>
            </div>
            <section
              v-for="(m, i) in doc.messages.slice(0, count)"
              :key="m.id"
              :data-index="i"
              class="message"
              :class="{ flash: m.id === highlighted }"
            >
              <div v-if="item.kind === 'chat'" class="avatar" :class="{ user: m.role === 'user' }">
                <span v-if="m.role === 'user'">我</span
                ><SourceBadge v-else :platform="item.platform" kind="chat" />
              </div>
              <div class="message-copy">
                <header>
                  <b>{{ m.role === 'assistant' ? item.platform : roles[m.role] || m.role }}</b>
                  <small v-if="item.kind === 'chat'">#{{ i + 1 }}</small>
                  <div class="message-tools">
                    <button class="icon" aria-label="复制消息" title="复制消息" @click="copy(m.text)">
                      <Copy />
                    </button>
                    <button v-if="editable" class="textbutton" @click="edit('write', { node: m.id })">
                      <Plus />记一条
                    </button>
                  </div>
                </header>
                <p v-if="excerpt?.version === doc.version && m.id === 'text'">
                  {{ m.text.slice(0, excerpt.start)
                  }}<mark>{{ m.text.slice(excerpt.start, excerpt.end) }}</mark
                  >{{ m.text.slice(excerpt.end) }}
                </p>
                <p v-else>{{ m.text }}</p>
                <div class="citations" v-if="live.some((r) => r.node === m.id)">
                  <button
                    v-for="r in live.filter((r) => r.node === m.id)"
                    :key="r.id"
                    class="cite"
                    @click="switchTab('notes')"
                  >
                    <Quote />{{ labels[r.kind] }}
                  </button>
                </div>
              </div>
            </section>
            <button v-if="doc.messages.length > count" class="btn" @click="count += 100">加载更多消息</button>
          </div>
          <div v-else class="empty small-empty">
            <img
              v-if="picture && !imageFailed"
              class="image-preview"
              :src="picture"
              alt="当前图片原件"
              @error="imageFailed = true"
            />
            <template v-else
              ><File />
              <h3>{{ item.kind === 'chat' ? '需要核对对话分支' : '已保留完整原件' }}</h3>
              <p>
                {{
                  item.kind === 'chat'
                    ? '无法确认当前分支，智能体暂时无法读取正文。'
                    : '此文件未提取可读正文。'
                }}
              </p></template
            >
            <button class="btn" @click="switchTab('versions')">
              {{ item.kind === 'chat' ? '核对分支' : '查看文件信息' }}
            </button>
          </div>
          <div class="reading-end" v-if="doc.warnings.length">
            <p v-for="w in doc.warnings" :key="w">{{ w }}</p>
          </div>
        </template>
        <template v-if="tab === 'notes'">
          <div class="section-label">
            <h3>有依据的记录</h3>
            <button class="btn tiny" v-if="editable" @click="edit('write')"><Plus />添加记录</button>
          </div>
          <p v-if="!doc.records.length" class="hint">在原文中选择“记一条”，可以留下决定、笔记或伙伴观察。</p>
          <article
            class="entry"
            :class="{ muted: !r.effective && r.state !== 'pending' }"
            v-for="r in doc.records"
            :key="r.id"
          >
            <header>
              <b>{{ labels[r.kind] }}</b><small>{{ r.author }} · {{ dateText(r.created) }}</small>
              <span class="status" :class="{ ok: r.effective }">{{
                r.effective ? '当前有效' : states[r.state] || '待核对依据'
              }}</span>
            </header>
            <p>{{ r.body }}</p>
            <div class="ops">
              <button
                v-if="r.node"
                class="link"
                @click="r.version === doc.version ? focusMessage(r.node) : emit('jump', r)"
              >
                <TextQuote />原文依据
              </button>
              <span v-if="r.replaces" class="hint">更正过旧记录</span>
              <template v-if="editable && r.state === 'active'">
                <button
                  v-if="r.kind !== 'suggestion'"
                  class="textbutton"
                  @click="edit('write', { record: r })"
                >
                  更正
                </button>
                <button class="textbutton" @click="edit('withdraw', { record: r })">撤回</button>
              </template>
              <template v-if="editable && r.state === 'pending'">
                <button class="textbutton" @click="update('dismiss', { id: r.id })">忽略</button>
                <button
                  class="btn primary tiny"
                  :disabled="r.version !== doc.version"
                  @click="update('accept', { id: r.id })"
                >
                  保留提议
                </button>
              </template>
            </div>
          </article>
        </template>
        <template v-if="tab === 'versions'">
          <div class="section-label">
            <h3>版本历史</h3>
            <span class="hint">按入库顺序排列</span>
          </div>
          <button
            v-for="(v, i) in doc.versions"
            :key="v.id"
            class="version-row"
            :class="{ selected: v.id === doc.version }"
            @click="showVersion(v.id)"
          >
            <History /><span
              >版本 {{ doc.versions.length - i }}<small>{{ dateText(v.created, true) }}</small></span
            >
            <span v-if="v.id === item.head" class="status ok">当前</span><ChevronRight />
          </button>
          <div v-if="doc.others.length || doc.choice" class="branchbox">
            <div class="section-label">
              <h3>对话分支</h3>
              <small>{{ doc.choice ? '已手动选择' : '仅显示其他消息' }}</small>
            </div>
            <article class="entry" v-for="m in doc.others.slice(0, otherCount)" :key="m.id">
              <header>
                <GitBranch /><b>{{ roles[m.role] }}</b
                ><small>{{ m.parent || '起点' }} → {{ m.id }}</small>
              </header>
              <p>{{ m.text }}</p>
              <button
                v-if="!item.archived && doc.branches.includes(m.id)"
                class="link"
                @click="edit('select', { branch: m.id })"
              >
                将这条路径设为当前<ChevronRight />
              </button>
            </article>
            <button v-if="doc.others.length > otherCount" class="btn" @click="otherCount += 100">
              查看更多分支消息
            </button>
          </div>
          <div class="section-label"><h3>来源与原件</h3></div>
          <div class="entry origin" v-for="src in doc.inputs" :key="src.id">
            <header>
              <File /><b>{{ src.name }}</b
              ><button class="icon" title="下载原件" aria-label="下载此原件" @click="original(src)">
                <FileDown />
              </button>
            </header>
            <dl>
              <dt>来源别名</dt>
              <dd>{{ src.source }}</dd>
              <dt>原件大小</dt>
              <dd>{{ sizeText(src.size) }}</dd>
              <dt>SHA-256</dt>
              <dd>
                <button class="hash" @click="copy(src.sha)">{{ src.sha }} <Copy /></button>
              </dd>
            </dl>
            <details v-if="src.entries">
              <summary><Paperclip />查看包内文件（{{ src.entries.length }}）</summary>
              <button
                class="member"
                v-for="(part, i) in src.entries"
                :key="part.name"
                @click="original(src, i)"
              >
                <span>{{ part.name }}</span><small>{{ sizeText(part.size) }}</small
                ><ArrowDownToLine />
              </button>
            </details>
          </div>
        </template>
      </article>
    </div>
  </section>
</template>
