// 此模块不外发数据，不持久化宿主记录。只在用户开启对应来源后读取投影。
const fs = require('node:fs'),
  path = require('node:path'),
  os = require('node:os')
const { DatabaseSync } = require('node:sqlite')
const { parentPort } = require('node:worker_threads')
const { zstdDecompressSync } = require('node:zlib')
function query(file, fn) {
  const db = new DatabaseSync(file, { readOnly: true })
  try {
    db.exec('PRAGMA query_only=ON;PRAGMA busy_timeout=200')
    return fn(db)
  } finally {
    db.close()
  }
}
const columns = (db, t) =>
  new Set(
    db
      .prepare('PRAGMA table_info(' + t + ')')
      .all()
      .map((x) => x.name),
  )
const safe = (x) =>
  String(x || '')
    .replace(
      /(?:bearer\s+|sk-|(?:password|token|secret|api_key|密码|口令)\s*[:=：]\s*)[^\s"']+/gi,
      '[已隐藏]',
    )
    .replace(/[A-Za-z0-9_-]{45,}/g, '…')
    .replace(/[\r\n\t]+/g, ' ')
    .slice(0, 108)
function codex(file, p) {
  return query(file, (db) => {
    const cols = columns(db, 'threads'),
      edges = columns(db, 'thread_spawn_edges')
    const parent = edges.has('parent_thread_id')
      ? '(SELECT parent_thread_id FROM thread_spawn_edges WHERE child_thread_id=t.id LIMIT 1)'
      : 'NULL'
    const source = cols.has('source')
      ? "CASE WHEN json_valid(source) THEN json_extract(source,'$.subagent.thread_spawn.parent_thread_id') END"
      : 'NULL'
    const field = (n) => (cols.has(n) ? n : 'NULL')
    return db
      .prepare(
        `SELECT id,coalesce(${parent},${source}) AS parent,
    ${p.captureTitles ? 'title' : 'NULL'} AS title,${field('model')} AS model,
    ${cols.has('updated_at_ms') ? 'updated_at_ms' : 'updated_at*1000'} AS at,
    ${field('agent_role')} AS role,${p.showUsage ? field('tokens_used') : 'NULL'} AS tokens
    FROM threads t WHERE archived=0 ORDER BY at DESC LIMIT 100`,
      )
      .all()
  })
}
function opencode(file, p) {
  return query(file, (db) => {
    const result = []
    for (const [table, messages] of [
      ['session_v2', 'session_message'],
      ['session', 'message'],
    ]) {
      const c = columns(db, table)
      if (!c.has('id') || !c.has('time_updated')) continue
      const read = (key) => (c.has(key) ? key : 'NULL')
      const rows = db
        .prepare(
          `SELECT id,${read('parent_id')} AS parent,${p.captureTitles ? read('title') : 'NULL'} AS title,time_updated AS at FROM ${table} ORDER BY time_updated DESC LIMIT 60`,
        )
        .all()
      const m = columns(db, messages)
      if (m.has('data') && m.has('session_id')) {
        const order = m.has('seq') ? 'seq' : m.has('time_created') ? 'time_created' : 'rowid'
        const stmt =
          db.prepare(`SELECT coalesce(json_extract(data,'$.modelID'),json_extract(data,'$.model.id'),json_extract(data,'$.modelId'),CASE WHEN json_type(data,'$.model')='text' THEN json_extract(data,'$.model') END) AS model,
       ${p.showUsage ? "coalesce(json_extract(data,'$.tokens.total'),json_extract(data,'$.tokens.input')+json_extract(data,'$.tokens.output'))" : 'NULL'} AS tokens
       FROM ${messages} WHERE session_id=? AND json_valid(data) AND ${m.has('type') ? "type='assistant'" : "json_extract(data,'$.role')='assistant'"} ORDER BY ${order} DESC LIMIT 1`)
        for (const row of rows) Object.assign(row, stmt.get(row.id))
      }
      for (const row of rows) if (!result.some((x) => x.id === row.id)) result.push(row)
    }
    return result
  })
}
const zcache = new Map()
function legacy(dir, p) {
  const files = []
  function collect(root, depth) {
    if (depth > 5) return
    for (const e of fs.readdirSync(root, { withFileTypes: true })) {
      if (e.isSymbolicLink() || e.name.startsWith('.')) continue
      const f = path.join(root, e.name)
      if (e.isDirectory()) collect(f, depth + 1)
      else if (e.isFile() && /^session(?:\.v[34])?\.jsonl\.zstd$/.test(e.name)) {
        const stat = fs.statSync(f)
        if (stat.size < 4000000) files.push({ f, at: stat.mtimeMs })
      }
    }
  }
  collect(dir, 0)
  const rows = []
  for (const { f, at } of files.sort((a, b) => b.at - a.at).slice(0, 16)) {
    if (zcache.get(f)?.at === at) {
      rows.push(zcache.get(f))
      continue
    }
    try {
      const lines = zstdDecompressSync(fs.readFileSync(f), { maxOutputLength: 12000000 })
        .toString('utf8')
        .split('\n')
      const header = JSON.parse(lines[0])
      if (!header.id) continue
      const row = { id: header.id, parent: header.parentSession, role: header.agentPreset, at }
      for (let i = lines.length - 1; i > 0; i--) {
        if (!lines[i].includes('assistant/message')) continue
        const record = JSON.parse(lines[i])
        if (record.type !== 'assistant/message') continue
        row.model = record.data?.message?.source?.model
        if (row.model) break
      }
      if (zcache.size > 100) zcache.clear()
      zcache.set(f, row)
      rows.push(row)
    } catch {}
  }
  return rows
}
function dsh(dir, p) {
  const file = path.join(dir, '.segments/sessions.sqlite')
  const rows = fs.existsSync(file)
    ? query(file, (db) => {
        const rows = db
          .prepare(
            'SELECT session_id AS id,parent_session AS parent,agent_preset AS role,coalesce(last_event_time,created_at) AS at FROM session_summary ORDER BY at DESC LIMIT 60',
          )
          .all()
        if (columns(db, 'session_llm_calls').has('model')) {
          const stmt = db.prepare(
            'SELECT model,' +
              (p.showUsage ? 'input_tokens+output_tokens' : 'NULL') +
              ' AS tokens FROM session_llm_calls WHERE session_id=? ORDER BY seq DESC LIMIT 1',
          )
          for (const row of rows) Object.assign(row, stmt.get(row.id))
        }
        return rows
      })
    : []
  for (const row of legacy(dir, p)) if (!rows.some((x) => x.id === row.id)) rows.push(row)
  return rows
}
function duo(file) {
  return query(file, (db) => {
    const rows = new Map()
    for (const e of db
      .prepare(
        "SELECT source,job,stage,at, CASE WHEN stage='执行' THEN detail ELSE NULL END AS model FROM timeline ORDER BY id DESC LIMIT 250",
      )
      .all()) {
      const id = e.source + '-' + e.job
      if (!rows.has(id))
        rows.set(id, {
          id,
          at: Date.parse(e.at),
          role: e.source,
          title: 'DuoAgent · ' + e.stage,
          state: /失败|错误/.test(e.stage) ? 'failed' : /待验收/.test(e.stage) ? 'waiting' : null,
        })
      if (e.model) rows.get(id).model = e.model
    }
    return [...rows.values()]
  })
}
function observe(p, root = os.homedir(), dshLocal = process.env.DESK_DSH_HOME || path.join(root, '.dsh-local')) {
  const rows = [],
    sources = []
  function add(host, source, fn) {
    if (!p.observe[host]) return
    try {
      const data = fn()
      for (const item of data) {
        if (typeof item.id !== 'string' || !Number.isFinite(item.at)) continue
        rows.push({
          id: source + ':' + item.id,
          parent: item.parent ? source + ':' + item.parent : null,
          host,
          source,
          at: item.at,
          title: safe(item.title) || source + ' · ' + (safe(item.role) || item.id.slice(-8)),
          model: safe(item.model),
          state: item.state || 'recent',
          tokens: p.showUsage && Number.isSafeInteger(item.tokens) ? item.tokens : null,
        })
      }
      sources.push({ source, count: data.length, ok: true })
    } catch {
      sources.push({ source, ok: false })
    }
  }
  add('codex', 'Codex', () => codex(path.join(root, '.codex/state_5.sqlite'), p))
  add('opencode', 'OpenCode', () => opencode(path.join(root, '.local/share/opencode/opencode.db'), p))
  add('duo', 'DuoAgent', () => duo(path.join(root, '.duoagent/billing.sqlite3')))
  add('dsh', 'DSH', () => dsh(path.join(root, '.dsh/sessions'), p))
  add('dsh', 'DSH 本地', () => dsh(path.join(dshLocal, 'sessions'), p))
  return { rows: rows.sort((a, b) => b.at - a.at), sources, at: Date.now() }
}
if (parentPort) parentPort.on('message', (p) => parentPort.postMessage({ ...observe(p), version: p.version }))
module.exports = { observe }
