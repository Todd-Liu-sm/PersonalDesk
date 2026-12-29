const id = (k) => document.getElementById(k)
const key = location.hash.slice(1) || sessionStorage.getItem('desk')
if (key) sessionStorage.setItem('desk', key)
history.replaceState(null, '', '/')
const labels = {
  todo: '待办',
  doing: '进行中',
  done: '已完成',
  request: '求助',
  progress: '进展',
  handoff: '交接',
  decision: '决定',
  failed: '失败',
  waiting: '待确认',
  running: '执行中',
  cancelled: '已停止',
  mobile: '手机',
  user: '工作台',
}
const el = (tag, text, cls = '') => {
  const a = document.createElement(tag)
  a.textContent = text
  a.className = cls
  return a
}
let selected = '',
  offset = 0,
  writing = false,
  seq = 0,
  editable = false,
  expired = false,
  last = ''
function unchanged(d) {
  const key = JSON.stringify(d)
  if (last === key) {
    id('status').textContent = '核对于 ' + new Date().toLocaleTimeString('zh-CN')
    return true
  }
  last = key
  return false
}
async function api(data) {
  const res = await fetch('/api', {
    method: 'POST',
    headers: { Authorization: 'Bearer ' + key, 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  })
  const out = await res.json()
  if (res.status === 403) {
    expired = true
    sessionStorage.removeItem('desk')
    document.querySelector('main').replaceChildren()
    id('summary').textContent = '未连接'
    throw Error('连接无效或已撤销，请重新扫码。')
  }
  if (!res.ok) throw Error(out.error || '请求失败')
  return out
}
async function write(action, data, form) {
  if (writing || !editable) return
  const b = form?.querySelector('button')
  writing = true
  if (b) b.disabled = true
  const request = form?.dataset.request || crypto.randomUUID()
  if (form) form.dataset.request = request
  try {
    await api({ action, ...data, request })
    if (form) {
      form.reset()
      delete form.dataset.request
    }
    await refresh()
  } catch (e) {
    id('status').textContent = e.message
  } finally {
    writing = false
    if (b) b.disabled = false
  }
}
async function refresh() {
  if (expired) return
  const n = ++seq
  try {
    if (!selected) {
      const d = await api({ action: 'list', offset })
      if (n !== seq || unchanged(d)) return
      editable = d.write
      id('summary').textContent = d.total + ' 项任务 · ' + (editable ? '可协作' : '只读')
      id('new').hidden = !editable
      id('previous').hidden = offset === 0
      id('next').hidden = offset + 100 >= d.total
      id('tasks').replaceChildren(
        ...d.items.map((t) => {
          const card = el('button', '', 'item')
          card.append(el('small', t.date + '　·　' + labels[t.status]), el('b', t.title))
          card.onclick = () => {
            selected = t.id
            id('list').hidden = true
            id('detail').hidden = false
            refresh()
          }
          return card
        }),
      )
      if (!d.total) id('tasks').append(el('p', '暂时没有任务'))
    } else {
      const d = await api({ action: 'get', id: selected })
      if (n !== seq || unchanged(d)) return
      const t = d.task
      const card = el('div', '', 'box')
      card.append(el('small', t.date + ' · ' + labels[t.status]), el('h2', t.title), el('p', t.description))
      if (editable) {
        const group = el('div', '', 'actions')
        for (const status of ['todo', 'doing', 'done']) {
          const b = el('button', labels[status], t.status === status ? 'on' : '')
          b.disabled = t.status === status
          b.onclick = () => write('update', { id: t.id, status, revision: t.revision })
          group.append(b)
        }
        card.append(group)
      }
      for (const r of d.runs)
        card.append(
          el(
            'p',
            (r.parent ? '↳ ' : '') + r.title + ' · ' + (r.model || '模型未报告') + ' · ' + labels[r.state],
          ),
        )
      id('task').replaceChildren(card)
      id('reply').hidden = !editable
      id('messages').replaceChildren(
        ...d.recent
          .filter((e) => e.body)
          .reverse()
          .map((e) => {
            const m = el('div', '', 'box')
            m.append(
              el(
                'small',
                (labels[e.actor] || e.actor) +
                  ' · ' +
                  labels[e.channel] +
                  ' · ' +
                  new Date(e.at).toLocaleString('zh-CN'),
              ),
              el('p', e.body),
            )
            return m
          }),
      )
    }
    id('status').textContent = '更新于 ' + new Date().toLocaleTimeString('zh-CN')
  } catch (e) {
    id('status').textContent = e.message
  }
}
id('back').onclick = () => {
  selected = ''
  id('detail').hidden = true
  id('list').hidden = false
  id('reply').reset()
  delete id('reply').dataset.request
  id('task').replaceChildren()
  id('messages').replaceChildren()
  refresh()
}
id('previous').onclick = () => {
  offset = Math.max(0, offset - 100)
  refresh()
}
id('next').onclick = () => {
  offset += 100
  refresh()
}
id('new').onsubmit = (e) => {
  e.preventDefault()
  write('create', { title: e.target.querySelector('input').value }, e.target)
}
id('reply').onsubmit = (e) => {
  e.preventDefault()
  write(
    'post',
    {
      id: selected,
      channel: e.target.querySelector('select').value,
      body: e.target.querySelector('textarea').value,
    },
    e.target,
  )
}
for (const f of document.forms) f.oninput = () => delete f.dataset.request
refresh()
setInterval(() => {
  if (!document.hidden && !writing) refresh()
}, 3500)
