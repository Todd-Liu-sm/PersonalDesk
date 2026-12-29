<script setup>
import { ref, onMounted } from 'vue'
const phone = ref(null),
  domain = ref(''),
  mode = ref('local'),
  adapters = ref([]),
  nic = ref(''),
  write = ref(false),
  qr = ref(false),
  busy = ref(false)
const emit = defineEmits(['notify'])
async function remote() {
  try {
    await window.desk.companion('rustdesk')
  } catch (e) {
    emit('notify', e.message.split('Error: ').at(-1))
  }
}
async function mobile(action) {
  busy.value = true
  try {
    const target = mode.value==='lan' ? 'lan:'+nic.value : mode.value==='private' ? domain.value.trim() : ''
    const result = await window.desk.mobile(action, target, write.value)
    if (result) {
      phone.value = result
      qr.value = action === 'start'
    }
  } catch (e) {
    emit('notify', e.message.split('Error: ').at(-1))
  } finally {
    busy.value = false
  }
}
onMounted(async () => {
  await mobile('status')
  adapters.value = await window.desk.mobile('interfaces')
  nic.value = adapters.value[0]?.address ?? ''
})
</script>
<template>
  <section class="fill">
    <div class="scroll">
      <div class="bar">
        <h2>从手机操作整台电脑</h2>
        <div class="spacer"></div>
        <button class="soft" @click="remote">打开 RustDesk</button>
      </div>
      <p>
        用手机上的 RustDesk 连接本机，按客户端提示配对后可以操作工作台、Codex 和其他窗口。远程控制权限由
        RustDesk 管理，工作台不读取连接密码。请先确认设备和会话权限。
      </p>
      <h2>仅访问任务 · {{ phone?.on ? '已开启' : '已关闭' }}</h2>
      <p>Android 版扫码后可查看共享任务、调用关系和分组留言。按需开放创建任务、更新状态和留言。</p>
      <template v-if="phone?.on">
        <p>
          {{ phone.write ? '可协作' : '只读' }} · 将在
          {{ new Date(phone.until).toLocaleString('zh-CN') }} 失效。二维码等同临时访问凭证，请勿转发。
        </p>
        <div class="chips">
          <button class="soft" @click="qr = !qr">{{ qr ? '隐藏' : '显示' }}配对信息</button>
          <button class="primary" @click="mobile('stop')">停止并撤销链接</button>
        </div>
        <div v-if="qr">
          <p v-if="phone.local">本机预览或 Android USB 调试，后者需先运行 adb reverse tcp:17866 tcp:17866。</p>
          <p v-else-if="phone.lan">请在同一局域网的 Android 工作台里扫码，浏览器不支持此临时证书。</p>
          <img :src="phone.qr" :width="phone.lan ? 328 : 215" alt="手机端临时访问二维码" />
          <input :value="phone.url" readonly @focus="$event.target.select()" aria-label="临时访问链接" />
        </div>
      </template>
      <template v-else>
        <div class="chips">
          <button v-for="[k,name] in [['lan','同一 Wi-Fi'],['private','远程私网'],['local','本机与 USB']]" :key="k" :class="{primary: mode===k}" :aria-pressed="mode===k" @click="mode=k">{{name}}</button>
        </div>
        <form @submit.prevent="mobile('start')">
          <template v-if="mode==='lan'">
            <p>只绑定下方所选私网地址。仅在信任的网络开启。每次重新开启都要重新扫码。</p>
            <label>电脑的局域网地址<select v-model="nic">
              <option v-for="a in adapters" :key="a.address" :value="a.address">{{a.name}} · {{a.address}}</option>
            </select></label>
            <p v-if="!nic">未找到私有 IPv4 地址。连接 Wi-Fi 后重新进入此页。</p>
          </template>
          <template v-else-if="mode==='private'">
            <p>将 127.0.0.1:17866 映射到个人 Tailscale 私网 HTTPS。不要公开映射到互联网。</p>
            <label>私网地址<input v-model="domain" required placeholder="https://设备名.网络名.ts.net" maxlength="180" /></label>
          </template>
          <p v-else>仅监听回环地址，用本机浏览器预览或通过 Android USB 调试接入。手机同网扫码请选择「同一 Wi-Fi」。</p>
          <div class="toggles">
            <label><input type="checkbox" role="switch" v-model="write" />临时允许协作写入</label>
          </div>
          <button :disabled="busy || (mode==='lan' && !nic)" class="primary">{{ busy ? '正在处理…' : '开启 8 小时' }}</button>
        </form>
      </template>
    </div>
  </section>
</template>
