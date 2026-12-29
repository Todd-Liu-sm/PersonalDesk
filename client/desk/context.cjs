// 项目接续仅用目录的本机散列和任务编号，不保存会话号码或对话正文。
const fs = require('node:fs'),
  path = require('node:path')
const { createHash, randomUUID } = require('node:crypto')
const { check } = require('./policy.ts')
const key = (folder) => createHash('sha256').update(path.resolve(folder).toLowerCase()).digest('hex')
function settings({ home, store, folder, win, dialog }) {
  const file = path.join(home, 'context-v1.json')
  function read() {
    if (!fs.existsSync(file)) return { version: '', period: 30, links: {} }
    const p = JSON.parse(fs.readFileSync(file, 'utf8'))
    check([7, 30, 90, 180].includes(p.period) && typeof p.links === 'object', '接续设置无法读取')
    return p
  }
  function save(value) {
    check(value.version === read().version, '接续设置已变更，请刷新后重试')
    const version = randomUUID()
    const tmp = file + '.' + version + '.tmp'
    fs.writeFileSync(tmp, JSON.stringify({ ...value, version }), { flag: 'wx' })
    fs.renameSync(tmp, file)
  }
  function state() {
    const p = read(),
      dir = folder()
    return { version: p.version, period: p.period, linked: p.links[key(dir)] || '', dir }
  }
  async function change(op, x = {}) {
    if (op === 'read') return state()
    const dir = folder(),
      hash = key(dir),
      data = read()
    check(x.version === data.version, '接续设置已变更，请刷新后重试')
    if (op === 'period') {
      check([7, 30, 90, 180].includes(x.period), '不支持的自动折叠周期')
      data.period = x.period
    } else {
      check(x.dir === dir, '当前工作目录已变更')
      if (op === 'pin') {
        const { task } = store.access('user', 'get', { id: x.id, limit: 1 })
        const { response } = await dialog.showMessageBox(win, {
          type: 'question',
          buttons: ['取消', '关联'],
          defaultId: 0,
          cancelId: 0,
          message: '在此目录接续共享任务？',
          detail: [
            dir,
            task.title,
            '启用后，已授权的 Codex 和 OpenCode 在此目录收到接续请求时，会通过已有上下文钩子提示任务编号，可按权限查询任务。每个目录只保留一个关联。',
          ].join('\n\n'),
        })
        if (response !== 1) return state()
        check(
          folder() === dir &&
            store.access('user', 'get', { id: x.id, limit: 1 }).task.revision === task.revision,
          '任务或目录已变更，请重新核对',
        )
        data.links[hash] = task.id
      } else {
        check(op === 'unpin' && data.links[hash] === x.id, '关联任务已变更')
        delete data.links[hash]
      }
    }
    save(data)
    return state()
  }
  function forget(id) {
    const p = read()
    if (!Object.values(p.links).includes(id)) return
    p.links = Object.fromEntries(Object.entries(p.links).filter(([, v]) => v !== id))
    save(p)
  }
  return { state, change, forget }
}
module.exports = { settings }
