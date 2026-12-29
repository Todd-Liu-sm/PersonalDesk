import { openWorkbenchDb } from './vendor/workbench/src/db/database'
import { seedDictionaries } from './vendor/workbench/src/db/seed'
import {
  createTask,
  listTasks,
  getTask,
  updateTask,
  listArchivedTasks,
  addTaskMemory,
  getTaskMemory,
} from './vendor/workbench/src/db/repo'
import { localDateString } from './vendor/workbench/src/shared/dates'
import { join } from 'node:path'
import { writeFileSync, mkdirSync } from 'node:fs'
import { DatabaseSync } from 'node:sqlite'
import { createHash } from 'node:crypto'
import { taskFilter, TASKS_TIME_RANGES } from './search'
import { Feed } from './vendor/dsh-go/feed.mjs'
import { policyStore, check, channels, states } from './policy'

const columns =
  'e.seq,e.task,e.actor,e.action,e.at,e.channel,e.reply,e.message,e.run,e.parent,e.title,e.model,e.state,e.tokens'
const eventSQL =
  'SELECT ' + columns + ',m.content AS body FROM desk_log e LEFT JOIN task_memories m ON m.id=e.message '
function plain(t: any) {
  return {
    id: t.id,
    number: t.number,
    activityAt: t.activityAt,
    title: t.title,
    description: t.description,
    date: t.extra.date,
    priority: t.priorityCode,
    status: t.statusCode,
    revision: t.updatedAt,
    created: t.createdAt,
    source: t.source,
  }
}
function str(x: unknown, limit: number, empty = false) {
  check(
    typeof x === 'string' && x.length <= limit && (empty || x.trim()) && !x.includes('\0'),
    '文本为空、过长或格式无效',
  )
  return x.trim()
}
function dateText(x: unknown) {
  check(
    typeof x === 'string' && /^\d{4}-\d\d-\d\d$/.test(x) && localDateString(new Date(x + 'T12:00:00')) === x,
    '日期无效，请用 YYYY-MM-DD',
  )
  return x
}
export function taskStore(dataDir: string) {
  const policy = policyStore(dataDir)
  // 首次建库也可能有多个客户端同时接入。只在这里串行初始化迁移。
  mkdirSync(dataDir, { recursive: true })
  const mutex = new DatabaseSync(join(dataDir, 'startup.db'))
  let db: DatabaseSync
  try {
    mutex.exec('PRAGMA busy_timeout=7000; BEGIN IMMEDIATE')
    db = openWorkbenchDb({ dataDir })
    db.exec('PRAGMA busy_timeout=4500')
    if (!db.prepare('SELECT 1 FROM dictionaries LIMIT 1').get()) seedDictionaries(db)
    // 保留上游表。日志只记录事件索引，留言正文复用 task_memories。
    db.exec(`CREATE TABLE IF NOT EXISTS desk_log(
    seq INTEGER PRIMARY KEY AUTOINCREMENT,task TEXT NOT NULL REFERENCES tasks(id),
    actor TEXT NOT NULL,action TEXT NOT NULL,at TEXT NOT NULL,
    channel TEXT,reply TEXT,message TEXT REFERENCES task_memories(id),
    run TEXT,parent TEXT,title TEXT,model TEXT,state TEXT,tokens INTEGER,
    request TEXT,fingerprint TEXT,UNIQUE(actor,request)) STRICT;
    CREATE INDEX IF NOT EXISTS desk_task_seq ON desk_log(task,seq);
    CREATE INDEX IF NOT EXISTS desk_channel_seq ON desk_log(task,channel,seq);
    CREATE INDEX IF NOT EXISTS desk_run ON desk_log(task,run,seq);`)
    mutex.exec('COMMIT')
  } finally {
    mutex.close()
  }

  function indexed(tasks: any[]) {
    const rows = db.prepare('SELECT task, min(seq) AS number, max(at) AS activityAt FROM desk_log GROUP BY task').all()
    const activity = new Map(rows.map((r) => [r.task, r]))
    return tasks.map((t) => {
      const meta = activity.get(t.id)
      return { ...t, number: meta?.number, activityAt: meta?.activityAt ?? t.updatedAt }
    })
  }
  function all() {
    return indexed([...listTasks(db), ...listArchivedTasks(db)])
  }
  // DSH Go 的 Feed 折叠同一执行的连续状态，保留留言与操作。原始事件仍可按游标逐条读。
  function activity() {
    const feed = new Feed({ maxEntries: 160 })
    for (const e of events(undefined, 0, 640, undefined, true)) {
      const k = e.run ? JSON.stringify([e.task, e.run]) : undefined
      feed.append(e, k ? { k, x: k } : undefined)
    }
    return feed.after(0).map(([, row]: any[]) => row)
  }
  function version() {
    const v = db.prepare('PRAGMA data_version').get()!
    return v.data_version + '-' + db.prepare('SELECT total_changes() AS n').get()!.n
  }
  function transaction(fn: () => any, write = true) {
    db.exec(write ? 'BEGIN IMMEDIATE' : 'BEGIN')
    try {
      const result = fn()
      db.exec('COMMIT')
      return result
    } catch (e) {
      db.exec('ROLLBACK')
      throw e
    }
  }
  function log(task: string, actor: string, action: string, data: any = {}) {
    return Number(
      db
        .prepare(
          `INSERT INTO desk_log(task,actor,action,at,channel,reply,message,run,parent,title,model,state,tokens,request,fingerprint)
    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)`,
        )
        .run(
          task,
          actor,
          action,
          new Date().toISOString(),
          data.channel ?? null,
          data.reply ?? null,
          data.message ?? null,
          data.run ?? null,
          data.parent ?? null,
          data.title ?? null,
          data.model ?? null,
          data.state ?? null,
          data.tokens ?? null,
          data.request ?? null,
          data.fingerprint ?? null,
        ).lastInsertRowid,
    )
  }
  function current(id: string, archived = false) {
    const t = getTask(db, str(id, 64))
    check(t && (!t.archived || archived), '任务不存在或已归档')
    return t
  }
  function save(actor: string, input: any, op = 'save', req: any = {}) {
    const before = input.id ? current(input.id, op === 'restore') : null
    if (before) check(before.updatedAt === input.updatedAt, '任务已变更，请重新读取后再修改')
    // 工作台只建单层任务，调用上游不自行开事务的原语，避免嵌套事务。
    const at = new Date(Math.max(Date.now(), before ? Date.parse(before.updatedAt) + 1 : 0)).toISOString()
    if (op !== 'save') {
      check(actor === 'user' && before && ['archive', 'restore'].includes(op), '操作无效')
      check(!db.prepare('SELECT 1 FROM tasks WHERE parent_id=?').get(before.id), '请先处理子任务')
      const row = updateTask(db, before.id, { archived: op === 'archive' }, actor, at)!
      log(row.id, actor, op)
      return row
    }
    const title = str(input.title ?? before?.title, 160)
    const description = str(input.description ?? before?.description ?? '', 5000, true)
    const date = dateText(input.date ?? before?.extra.date ?? localDateString())
    const priorityCode = input.priorityCode ?? before?.priorityCode ?? 'p2'
    const statusCode = input.statusCode ?? before?.statusCode ?? 'todo'
    const asset = actor === 'user' ? (input.asset ?? before?.extra.asset ?? '') : (before?.extra.asset ?? '')
    check(
      ['todo', 'doing', 'done'].includes(statusCode) &&
        ['p0', 'p1', 'p2', 'p3'].includes(priorityCode) &&
        (!asset || /^[a-f0-9]{32,64}$/.test(asset)),
      '任务状态、优先级或资料编号无效',
    )
    const info = {
      title,
      description,
      priorityCode,
      allDay: true,
      dueAt: new Date(date + 'T12:00:00').toISOString(),
      extra: { ...before?.extra, date, asset },
    }
    const row = before
      ? updateTask(
          db,
          before.id,
          { ...info, ...(statusCode !== before.statusCode ? { statusCode } : {}) },
          actor,
          at,
        )!
      : createTask(
          db,
          {
            ...info,
            statusCode,
            typeCode: 'personal',
            aiPolicyCode: 'none',
            source: actor === 'user' ? 'manual' : actor,
          },
          actor,
          at,
        )
    log(row.id, actor, before ? 'update' : 'create', { state: statusCode, ...req })
    return row
  }
  function events(id?: string, after = 0, limit = 100, channel?: string, latest = false, before?: number) {
    const filters = ['e.seq>?'],
      params: any[] = [after]
    if (before) {
      filters.push('e.seq<?')
      params.push(before)
    }
    if (id) {
      filters.push('e.task=?')
      params.push(id)
    } else
      filters.push("(e.action='archive' OR EXISTS(SELECT 1 FROM tasks t WHERE t.id=e.task AND t.archived=0))")
    if (channel) {
      filters.push('e.channel=?')
      params.push(channel)
    }
    const result = db
      .prepare(
        eventSQL +
          'WHERE ' +
          filters.join(' AND ') +
          ' ORDER BY e.seq ' +
          (latest ? 'DESC' : 'ASC') +
          ' LIMIT ?',
      )
      .all(...params, limit)
    return latest ? result.reverse() : result
  }
  function access(actor: string, action: string, x: any = {}) {
    const user = actor === 'user'
    const scope = (
      {
        list: 'read',
        get: 'read',
        changes: 'read',
        post: 'board',
        report: 'report',
        create: 'create',
        update: 'update',
      } as any
    )[action]
    check(typeof scope === 'string', '操作无效')
    return transaction(() => {
      // 手机请求须先在回环入口校验临时会话和读写模式，MCP 不接收此身份。
      if (!user && actor !== 'mobile') policy.allow(actor, scope)
      if (action === 'list') {
        check(x.range == null || TASKS_TIME_RANGES.includes(x.range), '时间范围无效')
        const match = taskFilter(str(x.q ?? '', 160, true), x.range ?? 'all')
        const rows = indexed(listTasks(db)).filter(
          (t) =>
            (!x.status || x.status === t.statusCode) &&
            (!x.date || x.date === t.extra.date) &&
            match(t),
        )
        const start = x.offset || 0,
          limit = x.limit || 20
        return {
          total: rows.length,
          cursor: db.prepare('SELECT coalesce(max(seq),0) AS n FROM desk_log').get()!.n,
          items: rows
            .slice(start, start + limit)
            .map((t) => ({ ...plain(t), description: t.description.slice(0, 160) })),
        }
      }
      if (action === 'changes') {
        if (x.id) current(x.id)
        const rows = events(x.id, x.after, x.limit, x.channel)
        return { items: rows, next: rows.at(-1)?.seq ?? x.after }
      }
      if (action === 'get') {
        const task = plain({ ...current(x.id), ...db.prepare('SELECT min(seq) AS number,max(at) AS activityAt FROM desk_log WHERE task=?').get(x.id) })
        const runs = db
          .prepare(
            `SELECT ${columns}, (SELECT min(at) FROM desk_log r WHERE r.task=e.task AND r.run=e.run) AS started FROM desk_log e WHERE seq IN
        (SELECT max(seq) FROM desk_log WHERE task=? AND run IS NOT NULL GROUP BY run) ORDER BY seq`,
          )
          .all(x.id)
        const decisions = db
          .prepare(eventSQL + "WHERE task=? AND channel IN ('decision','handoff') ORDER BY seq DESC LIMIT 8")
          .all(x.id)
        const groups = db
          .prepare(
            'SELECT channel,count(*) AS total,max(seq) AS last FROM desk_log WHERE task=? AND channel IS NOT NULL GROUP BY channel',
          )
          .all(x.id)
        return {
          task,
          recent: events(x.id, 0, x.limit ?? 12, x.channel, true, x.before),
          runs,
          decisions,
          groups,
        }
      }
      let req: any = {}
      if (x.request) {
        const request = str(x.request, 120)
        const fingerprint = createHash('sha256')
          .update(JSON.stringify([action, Object.entries(x).sort()]))
          .digest('hex')
        const old = db
          .prepare('SELECT seq,task,fingerprint,message FROM desk_log WHERE actor=? AND request=?')
          .get(actor, request)
        if (old) {
          check(old.fingerprint === fingerprint, '此请求编号已用于不同内容')
          return {
            duplicate: true,
            task: plain(current(old.task as string)),
            seq: old.seq,
            message: old.message,
          }
        }
        req = { request, fingerprint }
      }
      if (action === 'create' || action === 'update') {
        if (action === 'update') check(x.id && x.revision, '更新需要任务编号及版本')
        const row = save(
          actor,
          {
            id: action === 'update' ? x.id : undefined,
            updatedAt: x.revision,
            title: x.title,
            description: x.description,
            date: x.date,
            statusCode: x.status,
            priorityCode: x.priority,
          },
          'save',
          req,
        )
        return { task: plain(row) }
      }
      const task = current(x.id)
      if (action === 'post') {
        check(channels.includes(x.channel), '留言分组无效')
        if (x.reply) {
          const previous = getTaskMemory(db, str(x.reply, 64))
          check(previous?.taskId === task.id && previous.kind === x.channel, '请在同一任务同一组中回复')
        }
        const row = addTaskMemory(db, {
          taskId: task.id,
          kind: x.channel,
          sourceSessionId: actor,
          content: str(x.body, 2400),
        })!
        return {
          message: row.id,
          seq: log(task.id, actor, 'post', { ...req, message: row.id, channel: x.channel, reply: x.reply }),
        }
      }
      check(action === 'report' && states.includes(x.state), '阶段状态无效')
      const run = str(x.run, 100)
      const prior = (id: string) =>
        db
          .prepare(
            'SELECT actor,parent,title,model,tokens FROM desk_log WHERE task=? AND run=? ORDER BY seq DESC LIMIT 1',
          )
          .get(task.id, id)
      const prev = prior(run)
      const parent = x.parent == null ? (prev?.parent ?? null) : str(x.parent, 100)
      check(
        !prev || (prev.actor === actor && prev.parent === parent),
        '执行编号已由其他执行者占用或不可变更父级',
      )
      if (parent) check(parent !== run && prior(str(parent, 100)), '请先登记上级执行')
      if (x.tokens != null) check(Number.isSafeInteger(x.tokens) && x.tokens >= 0, '用量无效')
      return {
        seq: log(task.id, actor, 'report', {
          ...req,
          run,
          parent,
          title: str(x.title ?? prev?.title, 140),
          model: str(x.model ?? prev?.model ?? '', 120, true),
          tokens: x.tokens ?? prev?.tokens,
          state: x.state,
        }),
      }
    }, scope !== 'read')
  }
  function cursor() {
    return db.prepare('SELECT coalesce(max(seq),0) AS n FROM desk_log').get()!.n
  }
  function snapshot() {
    return transaction(
      () => ({ version: version(), tasks: all(), events: activity() }),
      false,
    )
  }
  function backup(folder: string) {
    const path = join(folder, 'workbench.db')
    db.prepare('VACUUM INTO ?').run(path)
    const copy = new DatabaseSync(path, { readOnly: true })
    try {
      const rows = listTasks(copy, { includeArchived: true })
      writeFileSync(join(folder, 'tasks.json'), JSON.stringify(rows, null, 2), { flag: 'wx' })
      writeFileSync(
        join(folder, 'activity.json'),
        JSON.stringify(copy.prepare(eventSQL + 'ORDER BY seq').all(), null, 2),
        { flag: 'wx' },
      )
    } finally {
      copy.close()
    }
  }
  return {
    all,
    edit: (op: string, data: any) => {
      transaction(() => save('user', data, op))
      return all()
    },
    backup,
    access,
    policy,
    snapshot,
    cursor,
    version,
    close: () => db.close(),
  }
}
