<script setup>
import Phone from './Phone.vue'
import { computed, ref, watch, onMounted } from 'vue'
import { SlidersHorizontal, ShieldCheck, ArrowUpRight, RefreshCw, Search, FolderOpen } from '@lucide/vue'
const props = defineProps(['state'])
const emit = defineEmits(['notify', 'refresh', 'duo'])
const api = window.desk
const editor = ref(null),
  file = ref(null),
  warning = ref('')
async function edit(name) {
  try {
    file.value = { ...(await api.skill(name)), name }
    warning.value = ''
    editor.value.showModal()
  } catch {
    emit('notify', '无法打开该技能源文件')
  }
}
async function update() {
  busy.value = true
  try {
    if (await api.saveSkill({ ...file.value })) {
      editor.value.close()
      emit('notify', '已备份并保存技能')
    }
  } catch (e) {
    warning.value = e.message.split('Error: ').at(-1)
  } finally {
    busy.value = false
  }
}
const names = {
  codex: 'Codex',
  opencode: 'OpenCode',
  dsh: 'DSH',
  'dsh-local': 'DSH 本地',
  duo: 'DuoAgent',
  'claude-code': 'Claude Code',
  'claude-desktop': 'Claude Desktop',
  trae: 'TRAE CN',
}
const scopes = { read: '读取', create: '创建', update: '更新', board: '发言', report: '报告执行' }
const options = {
  codexLaunch: '允许从协作台派给 Codex',
  workspaceWrite: '派单时可选工作区写入',
  showUsage: '显示可用的 Token 用量',
  captureTitles: '显示原生会话标题',
}
const policy = ref(null),
  catalog = ref(null),
  saved = ref(''),
  search = ref(''),
  tab = ref('access'),
  busy = ref(false),
  error = ref('')
function reset() {
  if (!props.state?.policy) return
  saved.value = JSON.stringify(props.state.policy)
  policy.value = JSON.parse(saved.value)
}
watch(
  () => props.state?.policy?.version,
  () => {
    if (!policy.value || JSON.stringify(policy.value) === saved.value) reset()
  },
  { immediate: true },
)
const dirty = computed(() => JSON.stringify(policy.value) !== saved.value)
async function save() {
  busy.value = true
  try {
    const p = await api.prefs(JSON.parse(JSON.stringify(policy.value)))
    if (!p) return
    saved.value = JSON.stringify(p)
    policy.value = p
    emit('refresh')
    emit('notify', '权限已保存，新请求立即生效')
  } catch {
    emit('notify', '权限未更新，请重新读取')
  } finally {
    busy.value = false
  }
}
let reading = 0
async function load() {
  const n = ++reading
  error.value = ''
  try {
    const next = await api.capabilities(tab.value)
    if (n === reading) catalog.value = next
  } catch {
    if (n === reading) error.value = '暂时无法读取本机能力清单'
  }
}
onMounted(load)
async function register(host) {
  busy.value = true
  try {
    if (await api.register(host)) {
      await load()
      emit('notify', '已登记，请让客户端重新加载连接')
    }
  } catch (e) {
    emit('notify', e.message.split('Error: ').at(-1))
  } finally {
    busy.value = false
  }
}
async function cc() {
  if (await api.cc()) emit('notify', '本机 CC Switch 暂时不可用')
}
const entries = computed(() =>
  Object.entries(catalog.value?.[tab.value] || {}).filter(([k, v]) =>
    (k + ' ' + v.description).toLowerCase().includes(search.value.toLowerCase()),
  ),
)
function registration(h) {
  if (!catalog.value?.verified) return '待核对'
  if (catalog.value.unreadable.includes(h)) return '不可读'
  if (catalog.value.drift.includes(h)) return '配置有差异'
  return catalog.value.registered.includes(h) ? '已登记 · 核对' : '接入'
}
async function openRelease(url) {
  try {
    await api.visit(url)
  } catch {
    emit('notify', '发布信息已变化，请刷新后重试')
  }
}
async function visit(k) {
  tab.value = k
  search.value = ''
  if (!['phone', 'access'].includes(k)) await load()
}
</script>
<template>
  <main class="module access">
    <header>
      <div>
        <div class="eyebrow">工作空间　/　本机设置</div>
        <h1>连接与权限</h1>
      </div>
      <div class="spacer"></div>
      <button class="soft" @click="cc">CC Switch <ArrowUpRight /></button
      ><button v-if="tab === 'access'" class="primary" :disabled="!dirty || busy" @click="save">
        <ShieldCheck />保存权限
      </button>
    </header>
    <div class="switcher">
      <button
        v-for="[k, n] in [
          ['access', '访问控制'],
          ['skills', 'Skills'],
          ['mcp', 'MCP 服务'],
          ['plugins', '插件'],
          ['updates', '版本与更新'],
          ['phone', '手机接续'],
        ]"
        :key="k"
        :class="{ chosen: k === tab }"
        @click="visit(k)"
      >
        {{ n }}
      </button>
      <div class="spacer"></div>
      <button v-if="tab !== 'phone'" @click="tab === 'access' ? (reset(), load()) : load()">
        <RefreshCw />重新读取
      </button>
    </div>
    <div class="scroll preferences" v-if="tab === 'access' && policy">
      <section>
        <div class="bar">
          <h2>共享任务</h2>
          <div class="spacer"></div>
          <small>仅本机 · personal_desk MCP</small>
        </div>
        <p>
          读取包括任务正文和留言，客户端可能把内容送给模型。关闭读取会同时暂停此端所有操作。归档与授权仅在工作台处理。
        </p>
        <table>
          <thead>
            <tr>
              <th>客户端</th>
              <th v-for="label in scopes" :key="label">{{ label }}</th>
              <th>连接配置</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(v, h) in policy.clients" :key="h">
              <td>{{ names[h] }}</td>
              <td v-for="(label, key) in scopes" :key="key">
                <input
                  type="checkbox"
                  role="switch"
                  :aria-label="names[h] + label"
                  v-model="v[key]"
                  :disabled="key !== 'read' && !v.read"
                />
              </td>
              <td>
                <button
                  style="padding: 3px 9px; font-size: 12px"
                  :class="{ soft: !catalog?.registered.includes(h) }"
                  :disabled="busy"
                  @click="register(h)"
                >
                  {{ registration(h) }}
                </button>
              </td>
            </tr>
          </tbody>
        </table>
        <p>
          这里设置服务权限。还需要客户端加载连接配置，已发送的副本不会随撤权收回。可在 MCP
          服务页查看登记情况。
        </p>
        <label
          ><input type="checkbox" role="switch" v-model="policy.intake" />在 Codex 和 OpenCode
          收到任务管理请求时提示使用共享任务</label
        >
        <p>
          沿用已安装的藏页钩子，只加入操作提示。任务不会根据普通聊天自动创建。特定项目可在「协作台 →
          交接摘要」关联目录。
        </p>
      </section>
      <section>
        <div class="bar">
          <h2>原生客户端动态</h2>
          <div class="spacer"></div>
          <small>仅本机可见</small>
        </div>
        <p>
          打开协作台时读取会话编号、父子关系、模型、时间和可用状态。不会自动转发为任务或留言。关闭来源后停止观察。
        </p>
        <div class="toggles">
          <label v-for="(enabled, h) in policy.observe" :key="h"
            ><input type="checkbox" role="switch" v-model="policy.observe[h]" />{{ names[h] }}</label
          >
        </div>
        <div class="toggles">
          <label v-for="k in ['showUsage', 'captureTitles']" :key="k"
            ><input type="checkbox" role="switch" v-model="policy[k]" />{{ options[k] }}</label
          >
        </div>
      </section>
      <section>
        <div class="bar">
          <h2>Codex 派单</h2>
          <div class="spacer"></div>
          <small>{{ state?.available ? '已找到本机 CLI' : '未检测到 Codex CLI' }}</small>
        </div>
        <div class="toggles">
          <label v-for="k in ['codexLaunch', 'workspaceWrite']" :key="k"
            ><input type="checkbox" role="switch" v-model="policy[k]" />{{ options[k] }}</label
          >
        </div>
        <p>
          每次执行前核对目录、正文与模型。停用只影响下次派单。沙箱限制文件写入，已配置的工具仍受各自权限控制。
        </p>
      </section>
    </div>
    <Phone v-else-if="tab === 'phone'" @notify="emit('notify', $event)" />
    <section v-else-if="tab !== 'access'" class="fill">
      <div class="bar">
        <label class="search"
          ><Search /><input type="search" v-model="search" placeholder="按名称、客户端或版本筛选" /></label
        ><small>{{ entries.length }} 项</small><button class="soft" @click="emit('duo')">调度与资源</button>
      </div>
      <p v-if="tab === 'updates'">
        比较本机版本与「信息订阅」中缓存的 GitHub
        发布记录。预览版可能不兼容，请先查看说明并通过原安装渠道更新。
      </p>
      <p v-else-if="tab === 'mcp' && !catalog?.verified">暂时无法核对配置，以下为上次登记信息。</p>
      <p v-else>
        {{
          tab === 'skills'
            ? '仅列出本机已登记的用户技能。打开源目录可编辑共同使用的文件，同名独立副本保持不变。'
            : tab === 'mcp'
              ? '按客户端配置登记，不代表当前在线。其他 MCP 可在 CC Switch 管理，连接重载后生效。'
              : '本机 Codex 插件缓存。缓存版本不等于启用状态，请通过所属宿主管理安装和更新。'
        }}
      </p>
      <div class="scroll">
        <div v-if="!entries.length" class="quiet">{{ error || '没有符合条件的记录' }}</div>
        <div v-for="[name, item] in entries" :key="name" class="cap">
          <div>
            <b>{{ name }}</b>
            <p>{{ item.description }}</p>
          </div>
          <div class="spacer"></div>
          <button v-if="item.canOpen" @click="api.openSkill(name)"><FolderOpen />目录</button>
          <button v-if="item.canOpen" class="soft" @click="edit(name)">编辑</button>
          <button v-if="item.url" class="soft" @click="openRelease(item.url)">
            发布说明 <ArrowUpRight />
          </button>
          <button v-if="tab === 'mcp' && name === 'personal_desk'" class="soft" @click="visit('access')">
            调整权限
          </button>
        </div>
      </div>
    </section>
    <dialog ref="editor" style="width: min(780px, 88vw)" @close="file = null">
      <template v-if="file"
        ><h2>{{ file.name }}</h2>
        <p>{{ file.file }}</p>
        <textarea v-model="file.text" rows="16" spellcheck="false" aria-label="技能正文"></textarea>
        <p v-if="warning">{{ warning }}</p>
        <div class="bar">
          <button @click="editor.close()">取消</button>
          <div class="spacer"></div>
          <button :disabled="busy" class="primary" @click="update">备份并保存</button>
        </div></template
      >
    </dialog>
  </main>
</template>
