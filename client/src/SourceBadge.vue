<script setup>
import { computed } from 'vue';
import {
  FileText,
  MessageSquareText,
  FolderCode,
  MessagesSquare,
  Terminal,
  Shapes,
  Paperclip,
  Image,
  Brain,
  Contact,
  NotebookPen,
} from '@lucide/vue';
const props = defineProps({ platform: String, kind: String });
const design = computed(
  () =>
    ({
      DeepSeek: ['sea', MessagesSquare],
      ChatGPT: ['mint', MessageSquareText],
      DSH: ['grape', FolderCode],
      Codex: ['indigo', Terminal],
      本地文件: ['sand', props.kind === 'image' ? Image : Paperclip],
      文档:
        props.kind === 'memory'
          ? ['rose', Brain]
          : props.kind === 'persona'
            ? ['grape', Shapes]
            : props.kind === 'profile'
              ? ['grape', Contact]
              : ['amber', FileText],
    })[props.platform] || ['mint', NotebookPen],
);
</script>
<template>
  <span class="source-badge" :class="design[0]" aria-hidden="true"><component :is="design[1]" /></span>
</template>
