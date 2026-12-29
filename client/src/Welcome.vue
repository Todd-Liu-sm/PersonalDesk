<script setup>
import { Upload, BookOpen, ArrowRight, FileText, MessagesSquare, Image } from '@lucide/vue';
const emit = defineEmits(['dialog', 'demo']);
</script>
<template>
  <section class="welcome">
    <div class="intro">
      <svg class="folder-art" viewBox="0 0 300 180" aria-hidden="true">
        <defs>
          <linearGradient id="cover" x1="0.4" x2="0.7" y1="0" y2="1">
            <stop stop-color="#52ac9a" />
            <stop offset="1" stop-color="#147365" />
          </linearGradient>
          <pattern id="dots" width="16" height="16" patternUnits="userSpaceOnUse">
            <circle cx="3" cy="3" r="1.1" fill="#d3dfdc" />
          </pattern>
        </defs>
        <rect x="12" y="4" width="276" height="170" fill="url(#dots)" />
        <ellipse cx="152" cy="153" rx="94" ry="8" fill="#e1ece9" />
        <path d="M66 55q0-11 11-11h42l16 14h83q10 0 10 10v71q0 14-14 14H85q-11 0-11-11Z" fill="#155c53" />
        <g transform="rotate(-12 117 93)">
          <rect x="89" y="22" width="96" height="108" rx="9" fill="#fff" stroke="#cedbd8" />
          <rect x="102" y="36" width="24" height="22" rx="5" fill="#e4f4ee" />
          <path d="m108 50 5-7 5 5 4-3v7h-14Z" fill="#438e80" />
          <path d="M102 68h63m-63 10h48" stroke="#d8e1df" stroke-width="4" stroke-linecap="round" />
        </g>
        <g transform="rotate(9 176 77)">
          <rect x="137" y="31" width="80" height="94" rx="8" fill="#fff" stroke="#cee0db" />
          <path d="M150 46h37" stroke="#4f957e" stroke-width="5" stroke-linecap="round" />
          <path d="M150 58h53m-53 9h38m-38 9h46" stroke="#dee8e6" stroke-width="3" stroke-linecap="round" />
        </g>
        <path d="M67 86a9 9 0 0 1 9-10h152q10 0 8 11l-10 56q-2 10-13 10H87q-10 0-12-10Z" fill="url(#cover)" />
        <path d="M140 109l12-5 12 5-12 5Z" fill="#fff" />
        <path
          d="m140 115 12 5 12-5m-24 6 12 5 12-5"
          fill="none"
          stroke="#dff7f0"
          stroke-width="2.3"
          stroke-linejoin="round"
        />
        <path
          d="M49 92h12m-6-6v12m186-63h10m-5-5v10"
          stroke="#e6a358"
          stroke-width="2"
          stroke-linecap="round"
        />
        <circle cx="253" cy="115" r="4" fill="none" stroke="#6faea2" stroke-width="2" />
      </svg>
      <h1>从第一份资料开始</h1>
      <p>把 AI 对话、笔记和文件收在本机。<br />保留原件和每一次更正，换工具也能接着用。</p>
      <div class="intro-actions">
        <button class="btn primary" @click="emit('dialog', 'import')"><Upload />选择文件导入</button>
        <button class="btn" @click="emit('demo')"><BookOpen />打开示例库</button>
      </div>
      <div class="supported">
        <div>
          <MessagesSquare /><span><strong>AI 会话</strong>ChatGPT、DeepSeek、Codex、DSH</span>
        </div>
        <div>
          <FileText /><span><strong>笔记与记忆</strong>Markdown、TXT、伙伴资料</span>
        </div>
        <div>
          <Image /><span><strong>其他原件</strong>图片、PDF、音视频与附件</span>
        </div>
      </div>
      <button class="link" @click="emit('dialog', 'transfer')">
        已有迁移包？恢复到新资料库 <ArrowRight />
      </button>
    </div>
  </section>
</template>
