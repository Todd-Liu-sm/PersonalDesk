<script setup>
import { ref, computed } from 'vue';
import {
  ArrowLeftRight,
  BookOpen,
  Check,
  ChevronsUpDown,
  CircleAlert,
  FolderClosed,
  Layers3,
  Network,
  LibraryBig,
  Inbox,
  PlugZap,
  Plus,
  Settings2,
  Star,
  Trash2,
  X,
} from '@lucide/vue';
import SourceBadge from './SourceBadge.vue';
import { sourceName } from './api.js';
const props = defineProps({ screen: Object, filters: Object, library: String, libraries: Array });
const emit = defineEmits(['choose', 'navigate', 'dialog', 'close', 'demo']);
const menu = ref(false);
const current = computed(() => props.libraries.find((row) => row.id === props.library));
const lanes = computed(() => [
  ['all', '全部资料', Layers3, props.screen.counts.total],
  ['star', '已收藏', Star, props.screen.counts.favorites],
  ['review', '待核对', CircleAlert, props.screen.counts.review],
  ['trash', '回收站', Trash2, props.screen.counts.trash],
]);
const buttons = [
  ['sharing', '共享中心', Network],
  ['inbox', '自动收件', Inbox],
  ['connect', '智能体接入', PlugZap],
  ['transfer', '迁移与恢复', ArrowLeftRight],
  ['settings', '本机与设置', Settings2],
];
</script>
<template>
  <aside class="sidebar" @keydown.esc="menu = false">
    <div class="brand">
      <img src="/mark.svg" alt="" /><b>藏页</b><span>个人数字资产</span>
      <button class="icon mobile" aria-label="收起导航" @click="emit('close')"><X /></button>
    </div>
    <div class="lib-menu">
      <button class="switcher" @click="menu = !menu" aria-label="切换资料库" :aria-expanded="menu">
        <LibraryBig /><strong>{{ current?.name }}</strong
        ><ChevronsUpDown />
      </button>
      <div class="tapout" v-if="menu" @click="menu = false"></div>
      <div v-if="menu" class="popup library-popup">
        <span class="eyebrow">本机资料库</span>
        <button
          v-for="item in libraries"
          :key="item.id"
          :disabled="item.broken"
          @click="
            menu = false;
            emit('choose', item.id);
          "
        >
          <BookOpen v-if="item.demo" /><LibraryBig v-else /><span>{{ item.name }}</span
          ><Check v-if="item.id === library" />
        </button>
        <hr />
        <button
          @click="
            menu = false;
            emit('dialog', 'new');
          "
        >
          <Plus />新建资料库
        </button>
        <button
          v-if="!current?.demo"
          @click="
            menu = false;
            emit('demo');
          "
        >
          <BookOpen />打开示例库
        </button>
      </div>
    </div>
    <div class="navigation">
      <nav aria-label="资料视图">
        <button
          v-for="[id, title, icon, count] in lanes"
          :key="id"
          :class="{ active: filters.lane === id && !filters.platform && !filters.project }"
          @click="emit('navigate', { lane: id })"
        >
          <component :is="icon" /><span>{{ title }}</span
          ><small v-if="count || id === 'all'" :class="{ amber: id === 'review' && count }">{{
            count
          }}</small>
        </button>
      </nav>
      <template v-if="screen.groups.project.length">
        <h3 class="nav-caption">项目</h3>
        <nav aria-label="项目">
          <button
            v-for="(p, i) in screen.groups.project"
            :key="p.name"
            :class="{ active: filters.project === p.name }"
            @click="emit('navigate', { project: p.name })"
          >
            <FolderClosed :class="'folder-' + (i % 4)" /><span>{{ p.name }}</span
            ><small>{{ p.n }}</small>
          </button>
        </nav>
      </template>
      <template v-if="screen.groups.platform.length">
        <h3 class="nav-caption">资料来源</h3>
        <nav aria-label="资料来源">
          <button
            v-for="src in screen.groups.platform"
            :key="src.name"
            :class="{ active: filters.platform === src.name }"
            @click="emit('navigate', { platform: src.name })"
          >
            <SourceBadge :platform="src.name" /><span>{{ sourceName(src.name) }}</span
            ><small>{{ src.n }}</small>
          </button>
        </nav>
      </template>
    </div>
    <nav class="bottom" aria-label="管理">
      <button v-for="[id, title, icon] in buttons" :key="id" @click="emit('dialog', id)">
        <component :is="icon" /><span>{{ title }}</span>
        <small v-if="id === 'inbox' && screen.counts.failed" class="amber"
          >{{ screen.counts.failed }} 异常</small
        >
        <small v-else-if="id === 'inbox' && screen.counts.inbox">已开启</small>
      </button>
    </nav>
  </aside>
</template>
