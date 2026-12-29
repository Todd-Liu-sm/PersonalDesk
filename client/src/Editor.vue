<script setup>
import { computed, ref } from 'vue';
import Dialog from './Dialog.vue';
import { api, explain, labels } from './api.js';
const props = defineProps({ initial: Object, base: String, live: Object });
const emit = defineEmits(['close', 'save']);
const old = props.initial.doc,
  item = old.item;
const mode = props.initial.mode,
  prior = props.initial.record;
const busy = ref(false),
  error = ref('');
const alias = ref(item.alias),
  project = ref(item.project),
  tags = ref(item.tags.join('、'));
const kind = ref(prior?.kind || props.initial.kind || 'note');
const body = ref(mode === 'revise' ? old.messages[0].text : prior?.body || '');
const node = ref(
  props.initial.node ||
    (old.messages.some((m) => m.id === prior?.node) ? prior?.node : '') ||
    (old.messages.length === 1 ? old.messages[0].id : ''),
);
const titles = {
  organize: '整理资料',
  revise: '编辑正文',
  write: prior ? '更正记录' : '添加记录',
  archived: '移到回收站',
  withdraw: '撤回记录',
  select: '更换当前版本',
};
const stale = computed(() => props.live?.item?.id !== item.id || props.live?.item?.stamp !== item.stamp);
async function save() {
  const stamp = item.stamp;
  const data = { op: mode, stamp };
  if (mode === 'revise') data.body = body.value;
  if (mode === 'organize')
    Object.assign(data, {
      alias: alias.value,
      project: project.value,
      tags: tags.value
        .split(/[,，、]/)
        .map((s) => s.trim())
        .filter(Boolean),
    });
  if (mode === 'write')
    Object.assign(data, { kind: kind.value, body: body.value, node: node.value, replaces: prior?.id });
  if (mode === 'archived') data.value = true;
  if (mode === 'select') Object.assign(data, { version: old.version, branch: props.initial.branch });
  if (mode === 'withdraw') data.id = prior.id;
  const action = mode === 'write' || mode === 'withdraw' ? 'record' : 'edit';
  busy.value = true;
  try {
    await api(props.base + '/' + action + '/' + item.id, data);
    emit('save', mode);
  } catch (e) {
    error.value = explain(e);
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <Dialog
    :title="titles[mode]"
    :sub="item.title"
    :busy="busy"
    :wide="mode === 'revise'"
    @close="emit('close')"
  >
    <template v-if="mode === 'revise'">
      <label>正文<textarea v-model="body" rows="13" maxlength="150000" autofocus></textarea></label>
      <p class="hint">
        仅在库内保存为 UTF-8
        新版本，不改动外部文件。旧版、原件和关联记录都将保留，旧版记录不会自动在新版本生效。
      </p>
      <p class="hint">开启了跟随更新的连接能读取新正文。固定版本的连接会暂停读取。</p>
    </template>
    <template v-if="mode === 'organize'">
      <label>显示名称<input v-model="alias" maxlength="120" :placeholder="old.original_title" /></label>
      <label
        >所属项目<input v-model="project" maxlength="50" list="projects" placeholder="选择或输入新项目名"
      /></label>
      <label>标签<input v-model="tags" placeholder="例如，学习、工作、待复习" /></label>
      <p class="hint">用逗号或顿号分隔，最多 12 个。留空显示名称将恢复原始标题。</p>
    </template>
    <template v-if="mode === 'write'">
      <label
        >记录类型<select v-model="kind" :disabled="!!prior">
          <option
            v-for="k in ['note', 'decision', 'promise', 'observation']"
            :key="k"
            :value="k"
            :disabled="!old.messages.length && k !== 'note'"
          >
            {{ labels[k] }}
          </option>
        </select></label
      >
      <label
        >依据<select v-model="node">
          <option value="" :disabled="kind !== 'note'">
            {{ kind === 'note' ? '引用整份资料' : '选择一条原文' }}
          </option>
          <option v-for="(m, i) in old.messages" :key="m.id" :value="m.id">
            #{{ i + 1 }}　{{ m.text.slice(0, 64) }}
          </option>
        </select></label
      >
      <label
        >{{ prior ? '更正内容' : '内容'
        }}<textarea
          v-model="body"
          rows="5"
          maxlength="4000"
          placeholder="写下这次确认的内容…"
          autofocus
        ></textarea>
      </label>
      <p class="hint">
        {{
          prior
            ? '新内容会取代旧记录，原文和更正历史继续保留。'
            : '“本人决定”只用于你确认过的约定。观察和承诺单独保存。'
        }}已授权的智能体可读当前有效记录。
      </p>
    </template>
    <template v-if="mode === 'archived'"
      ><p>资料和历史版本将保留在回收站，并从所有连接的授权范围移除。还原后需要重新授权。</p></template
    >
    <template v-if="mode === 'withdraw'"
      ><p>撤回后，智能体无法再读取这条记录。记录历史与原始文件仍保留，已被取代的决定不会重新生效。</p>
      <blockquote>{{ prior.body }}</blockquote></template
    >
    <template v-if="mode === 'select'">
      <p>
        确定将{{
          initial.branch ? '所选分支' : '查看的历史版本'
        }}设为当前内容？已开启跟随更新的连接将读到这份正文。旧版本仍可在“版本与来源”查看。
      </p>
    </template>
    <p v-if="stale" class="notice warn">
      另一端已经修改了这份资料。请先复制需要保留的草稿，关闭后核对新版本。
    </p>
    <div v-if="error" role="alert" class="error">{{ error }}</div>
    <template #actions>
      <button class="btn" :disabled="busy" @click="emit('close')">取消</button>
      <button
        class="btn"
        :class="['withdraw', 'archived'].includes(mode) ? 'destructive' : 'primary'"
        :disabled="
          busy ||
          stale ||
          (mode === 'revise' && (!body.trim() || body === old.messages[0].text)) ||
          (mode === 'write' && (!body.trim() || (!node && kind !== 'note')))
        "
        @click="save"
      >
        {{
          mode === 'revise'
            ? '保存新版本'
            : mode === 'archived'
              ? '移到回收站'
              : mode === 'withdraw'
                ? '确认撤回'
                : mode === 'select'
                  ? '设为当前'
                  : '保存'
        }}
      </button>
    </template>
  </Dialog>
</template>
