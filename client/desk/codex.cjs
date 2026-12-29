// 仅启动本机已安装的 Codex。固定可执行文件和参数，正文只从 stdin 传递。
const path = require('node:path'),
  fs = require('node:fs')
const { randomUUID } = require('node:crypto')
const { spawn } = require('node:child_process')
const { check } = require('./policy.ts')
const bin = (process.env.DESK_CODEX && path.isAbsolute(process.env.DESK_CODEX) && /\.exe$/i.test(process.env.DESK_CODEX)) ? process.env.DESK_CODEX : path.join(
  process.env.APPDATA,
  'npm/node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x86_64-pc-windows-msvc/bin/codex.exe',
)
function runner(store, root, program = bin) {
  const jobs = new Map()
  let folder = root
  function create(data) {
    const policy = store.policy.read()
    check(policy.codexLaunch, '请先在「连接与权限」允许从工作台启动 Codex')
    check(!data.write || policy.workspaceWrite, '未开启工作区写入')
    check(fs.existsSync(program), '未找到本机 Codex CLI')
    check(typeof data.text === 'string' && data.text.trim() && data.text.length <= 6000, '派单内容无效')
    check(
      typeof data.model === 'string' && /^[\w.:\/-]{0,100}$/.test(data.model) && !data.model.startsWith('-'),
      '模型名称无效',
    )
    check(data.folder === folder && fs.statSync(folder).isDirectory(), '请重新选择工作目录')
    const { task } = store.access('user', 'get', { id: data.id })
    check(task.revision === data.revision, '任务已变更，请重新读取后再修改')
    check(![...jobs.values()].some((j) => j.id === task.id && j.live), '此任务已在运行')
    const run = 'codex-' + randomUUID()
    const item = {
      id: task.id,
      run,
      title: 'Codex · ' + task.title.slice(0, 110),
      model: data.model || '',
      state: 'running',
      result: '',
      step: '等待响应',
      at: Date.now(),
      live: true,
    }
    const event = (state, step) => {
      item.state = state
      item.step = step
      item.at = Date.now()
      // 最终回复仅在当前窗口展示，不自动进入公共留言板。
      try {
        store.access('user', 'report', {
          id: item.id,
          run,
          title: item.title,
          model: item.actual || (item.model ? '指定 ' + item.model : ''),
          state,
          tokens: item.tokens,
        })
      } catch {
        item.logFailed = true
      }
    }
    const args = ['exec', '--json', '--sandbox', data.write ? 'workspace-write' : 'read-only', '--cd', folder]
    if (data.model) args.push('--model', data.model)
    args.push('-')
    const child = spawn(program, args, {
      cwd: folder,
      stdio: ['pipe', 'pipe', 'ignore'],
      windowsHide: true,
      env: {
        ...process.env,
        PERSONAL_DESK_TASK_ID: task.id,
        PERSONAL_DESK_RUN_ID: run,
        PERSONAL_DESK_HOST: 'codex',
      },
    })
    jobs.set(run, item)
    item.cancel = () => {
      if (child.kill()) item.stopping = true
    }
    event('running', '等待响应')
    let buf = '',
      seen = false,
      aborted = false,
      discard = false
    const children = new Map()
    function record(obj) {
      const v = obj.item
      const reported = obj.model ?? obj.turn?.model
      if (
        ['thread.started', 'turn.started', 'turn.completed'].includes(obj.type) &&
        typeof reported === 'string' &&
        /^[\w.:\/-]{1,100}$/.test(reported)
      )
        item.actual = reported
      if (obj.type === 'thread.started' && typeof obj.thread_id === 'string') item.thread = obj.thread_id
      if (obj.type === 'turn.completed') {
        seen = true
        const u = obj.usage
        if (Number.isSafeInteger(u?.input_tokens) && Number.isSafeInteger(u?.output_tokens))
          item.tokens = u.input_tokens + u.output_tokens
      }
      if (obj.type === 'turn.failed') aborted = true
      if (!v) return
      item.at = Date.now()
      item.step =
        {
          command_execution: '运行命令',
          mcp_tool_call: '调用 MCP',
          file_change: '处理文件',
          agent_message: '整理回复',
          collab_tool_call: '分派子智能体',
          web_search: '查找资料',
        }[v.type] || '执行中'
      if (v.type === 'agent_message' && obj.type === 'item.completed' && typeof v.text === 'string')
        item.result = v.text.slice(-24000)
      if (v.type === 'collab_tool_call' && Array.isArray(v.receiver_thread_ids)) {
        for (const id of v.receiver_thread_ids.slice(0, 40)) {
          if (typeof id !== 'string' || id.length > 80) continue
          const sub = v.agents_states?.[id]?.status
          const state =
            {
              completed: 'done',
              errored: 'failed',
              shutdown: 'cancelled',
              running: 'running',
              pending_init: 'waiting',
            }[sub] || 'waiting'
          if (children.get(id) === state) continue
          children.set(id, state)
          const model = v.agents_states?.[id]?.model
          try {
            store.access('user', 'report', {
              id: item.id,
              run: 'thread-' + id,
              parent: run,
              title: 'Codex 子智能体 · ' + id.slice(-8),
              state,
              model: typeof model === 'string' && /^[\w.:\/-]{1,100}$/.test(model) ? model : undefined,
            })
          } catch {
            item.logFailed = true
          }
        }
      }
    }
    child.stdout.setEncoding('utf8')
    child.stdout.on('data', (chunk) => {
      buf += chunk
      const lines = buf.split('\n')
      buf = lines.pop()
      for (const line of lines) {
        if (discard) {
          discard = false
          continue
        }
        try {
          record(JSON.parse(line))
        } catch {}
      }
      if (buf.length > 2_000_000) {
        buf = ''
        discard = true
      }
    })
    child.stdin.on('error', () => {
      aborted = true
    })
    child.on('error', () => {
      aborted = true
    })
    child.on('close', (code) => {
      if (!discard && buf.trim())
        try {
          record(JSON.parse(buf))
        } catch {}
      item.live = false
      if (item.stopping) event('cancelled', '已停止本次执行')
      else if (!aborted && seen && code === 0) event('done', '执行结束，请核对结果')
      else event('failed', '未收到成功回执，请检查 Codex 登录、额度与工作目录')
      const stale = [...jobs.values()].filter((j) => !j.live)
      for (const j of stale.slice(0, -20)) jobs.delete(j.run)
    })
    child.stdin.end(data.text, 'utf8')
    return run
  }
  return {
    folder: () => folder,
    choose: (value) => {
      folder = value
      return folder
    },
    available: () => fs.existsSync(program),
    create,
    active: () => [...jobs.values()].some((j) => j.live),
    jobs: () => [...jobs.values()].map(({ cancel, ...j }) => j).reverse(),
    stop: (run) => {
      const j = jobs.get(run)
      check(j?.live, '执行已经结束')
      j.cancel()
    },
  }
}
module.exports = { runner }
