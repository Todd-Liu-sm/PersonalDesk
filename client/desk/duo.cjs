// 只跟随工作台填入、用户确认发送且未替换正文的单子。仅将步骤与模型带回任务。
function applyPlan(store, id, job, known) {
  const report = (run, parent, title, model, state, tokens) => {
    const marker = JSON.stringify([state, tokens])
    if (known.get(run) === marker) return
    store.access('user', 'report', { id, run, parent, title, model, state, tokens })
    known.set(run, marker)
  }
  const root = 'duo-' + job.id
  const status = (v) =>
    ({
      ok: 'done',
      error: 'failed',
      rejected: 'failed',
      blocked: 'cancelled',
      interrupted: 'cancelled',
      waiting: 'waiting',
      running: 'running',
    })[v] || 'waiting'
  report(root, undefined, 'DuoAgent · 派单', '', status(job.state))
  for (const step of job.steps) {
    const role =
      { write: '写作', reason: '分析', review: '复核', code: '编码', test: '测试', extract: '提取' }[
        step.role
      ] || '执行'
    const parent = step.needs?.[0] ? root + '-' + step.needs[0] : root
    report(
      root + '-' + step.id,
      parent,
      role + ' · ' + step.harness,
      step.model,
      status(step.status),
      step.tokens,
    )
  }
}
function follow(wc, store) {
  const running = new Map()
  wc.on('did-navigate-in-page', async (_, url, main) => {
    if (!main || typeof url !== 'string') return
    const job = new URL(url).hash.match(/^#job\/([a-zA-Z0-9_-]+)$/)?.[1]
    if (!job || running.has(job)) return
    try {
      const task = await wc.executeJavaScript(
        'window.personalDeskJob?.id===' + JSON.stringify(job) + ' ? window.personalDeskJob.task : null',
      )
      if (!task) return
      const known = new Map()
      let attempts = 0
      const read = async () => {
        if (wc.isDestroyed()) return
        try {
          const info = await wc.executeJavaScript('window.personalDeskStatus(' + JSON.stringify(job) + ')')
          if (!info || info.id !== job) {
            running.delete(job)
            return
          }
          applyPlan(store, task, info, known)
          if (info.state === 'running' && ++attempts < 3600) running.set(job, setTimeout(read, 1500))
          else running.delete(job)
        } catch {
          running.delete(job)
        }
      }
      running.set(job, null)
      await read()
    } catch {}
  })
  wc.once('destroyed', () => {
    for (const t of running.values()) clearTimeout(t)
    running.clear()
  })
}
module.exports = { applyPlan, follow }
