const { Worker } = require('node:worker_threads')
const path = require('node:path')
const { runner } = require('./codex.cjs')
const { check } = require('./policy.ts')

function live({ store, root, home, win, dialog, exe, argsFor }) {
  const codex = runner(store, root)
  const context = require('./context.cjs').settings({ home, store, folder: codex.folder, win, dialog })
  const { mobile, interfaces, certificate } = require('./mobile.cjs')
  const phone = mobile(store, {certificate: address => certificate(exe, argsFor, address)})
  let worker,
    latest,
    version,
    reading = false,
    at = 0,
    pending = false
  function stop() {
    if (worker) worker.terminate()
    worker = null
    latest = null
    reading = false
    at = 0
  }
  function sample(policy) {
    if (version !== policy.version) {
      stop()
      version = policy.version
    }
    if (!Object.values(policy.observe).some(Boolean)) return null
    if (!worker) {
      const w = new Worker(path.join(__dirname, 'observe.cjs'))
      worker = w
      w.on('message', (result) => {
        if (worker !== w) return
        reading = false
        if (result.version === version) latest = result
      })
      w.on('error', () => {
        if (worker === w) {
          stop()
          latest = { error: true }
        }
      })
    }
    if (!reading && Date.now() - at >= 2500) {
      reading = true
      at = Date.now()
      worker.postMessage(policy)
    }
    return latest || { loading: true }
  }
  const handlers = {
    context: context.change,
    edit: (op, data) => {
      const tasks = store.edit(op, data)
      if (op === 'archive')
        try {
          context.forget(data.id)
        } catch {}
      return tasks
    },
    mobile: async (action, origin, write) => {
      if (action === 'interfaces') return interfaces()
      if (action === 'status') return phone.status()
      if (action === 'stop') return phone.stop()
      check(action === 'start', '未识别的操作')
      const lan = typeof origin === 'string' && origin.startsWith('lan:')
      if (lan) check(interfaces().some(x => x.address===origin.slice(4)), '请重新选择本机网卡')
      const { response } = await dialog.showMessageBox(win, {
        message: '开启临时手机入口？',
        type: 'question',
        detail:
          (lan ? '将在所选私网地址 ' + origin.slice(4) + ':17866 提供加密连接。只在信任的网络开启，防火墙提示时只允许专用网络。' : '本机仅监听 127.0.0.1:17866。') + '持有链接且能连接此地址的人可' +
          (write ? '查看任务和留言、创建任务、更新状态和发言。' : '查看任务、执行信息和留言。') +
          '链接 8 小时后失效。请勿分享二维码或映射到公网。',
        buttons: ['取消', '开启'],
        defaultId: 0,
        cancelId: 0,
      })
      return response === 1 ? phone.start(origin, write) : null
    },
    sync: (prev, watch) => {
      const p = store.policy.read()
      const snap = prev !== store.version() ? store.snapshot() : null
      if (!watch && worker) stop()
      return {
        snap,
        jobs: watch ? codex.jobs() : [],
        native: watch ? sample(p) : null,
        policy: p,
        folder: codex.folder(),
        available: codex.available(),
      }
    },
    prefs: async (value) => {
      const old = store.policy.read()
      const added = Object.keys(old.observe).filter((k) => !old.observe[k] && value.observe[k])
      const clients = Object.keys(old.clients).filter((k) =>
        Object.keys(old.clients[k]).some((s) => !old.clients[k][s] && value.clients[k][s]),
      )
      const messages = []
      if (added.length)
        messages.push('仅在查看协作台时读取 ' + added.join('、') + ' 的执行元数据。不会写入共享库。')
      if (value.captureTitles && !old.captureTitles) messages.push('会话标题可能含隐私，将在本机显示。')
      if (clients.length)
        messages.push(
          clients.join('、') +
            ' 将获得所选任务与留言权限。读取到的内容可能发给模型，写入直接影响所有客户端。',
        )
      if (!old.workspaceWrite && value.workspaceWrite)
        messages.push('允许在派单时选择工作区写入模式，项目文件可能被修改。')
      if (messages.length) {
        const { response } = await dialog.showMessageBox(win, {
          type: 'question',
          buttons: ['取消', '确认修改'],
          defaultId: 0,
          cancelId: 0,
          message: '确认扩大授权范围？',
          detail: messages.join('\n\n'),
        })
        if (response !== 1) return null
      }
      const p = store.policy.save(value)
      stop()
      return p
    },
    board: (id, channel, before) =>
      store.access('user', 'get', { id, channel, before, limit: channel ? 60 : 160 }),
    post: (data) =>
      store.access('user', 'post', {
        id: data.id,
        body: data.body,
        channel: data.channel,
        reply: data.reply,
        request: data.request,
      }),
    choose: async () => {
      const res = await dialog.showOpenDialog(win, {
        title: '选择 Codex 工作目录',
        properties: ['openDirectory'],
      })
      return res.canceled ? codex.folder() : codex.choose(res.filePaths[0])
    },
    send: async (data) => {
      check(!pending, '正在确认上一份派单')
      pending = true
      try {
        const { response } = await dialog.showMessageBox(win, {
          type: 'question',
          defaultId: 0,
          cancelId: 0,
          buttons: ['取消', '发送到 Codex'],
          message: '使用本机 Codex 账户执行？',
          detail: [
            data.folder,
            data.write ? '工作区可写，可能修改文件' : '只读沙箱',
            data.model || '使用 Codex 的默认模型',
            '会消耗当前账号额度。Codex 可按本机配置调用工具并读取项目资料。任务正文如下。',
            data.text,
          ].join('\n\n'),
        })
        if (response !== 1) return null
        return codex.create(data)
      } finally {
        pending = false
      }
    },
    cancel: (run) => codex.stop(run),
  }
  win.on('close', (e) => {
    if (codex.active()) {
      e.preventDefault()
      win.minimize()
    }
  })
  win.on('closed', stop)
  win.on('closed', phone.stop)
  return handlers
}
module.exports = { live }
