// 只使用合成任务和独立目录。创建三个真正的 MCP stdio 进程。
const fs = require('node:fs'),
  path = require('node:path'),
  assert = require('node:assert/strict')
const { Client } = require('@modelcontextprotocol/sdk/client/index.js')
const { StdioClientTransport } = require('@modelcontextprotocol/sdk/client/stdio.js')
const root = path.resolve(__dirname, '../../build')
fs.mkdirSync(root, { recursive: true })
const profile = fs.mkdtempSync(path.join(root, 'shared-check-'))
const home = path.join(profile, 'PersonalDesk')
fs.mkdirSync(home)
const target = process.argv[2] || path.join(__dirname, 'dist', 'desk-mcp.cjs')
const portable = path.basename(target).toLowerCase() === 'cangye.exe'
const storeFile = path.join(home, 'store.cjs')
require('esbuild').buildSync({
  entryPoints: [path.join(__dirname, 'tasks.ts')],
  platform: 'node',
  bundle: true,
  outfile: storeFile,
})
const local = require(storeFile).taskStore(home)
const env = { LOCALAPPDATA: profile, PERSONAL_DESK_TEST_DATA: home, NODE_NO_WARNINGS: '1' }
const clients = []
async function connect(host) {
  const client = new Client({ name: host, version: '1.0.0' })
  clients.push(client)
  // 便携版经由真实的 Python 入口启动内置 Node，完全隔离当前用户的任务与授权。
  const launch = portable
    ? { command: target, args: ['--desk-mcp', host] }
    : { command: process.execPath, args: [target, host] }
  await client.connect(new StdioClientTransport({ ...launch, env }))
  assert.equal((await client.listTools()).tools.length, 7)
  return async (name, args = {}, fail = false) => {
    const r = await client.callTool({ name: 'task_' + name, arguments: args })
    if (fail) {
      assert.ok(r.isError)
      return r.content[0].text
    }
    if (r.isError) throw Error(r.content[0].text)
    return JSON.parse(r.content[0].text)
  }
}
async function run() {
  const hosts = ['codex', 'opencode', 'dsh']
  const [a, b, c] = await Promise.all(hosts.map(connect))
  assert.match(await a('list', {}, true), /权限/)
  const p = local.policy.read()
  for (const h of hosts) for (const key in p.clients[h]) p.clients[h][key] = true
  const granted = local.policy.save(p)
  const initial = local.version()
  const data = { title: '共享测试', description: '备注', date: '2028-02-29', request: 'test-1' }
  const { task } = await a('create', data)
  const id = task.id
  assert.equal((await a('create', data)).duplicate, true)
  assert.match(await a('create', { ...data, title: '不同内容' }, true), /编号/)
  assert.equal((await b('list')).total, 1)
  const indexed = await b('list', { q: '备注    CoDeX 共享 p2', range: '24h' })
  assert.equal(indexed.total, 1)
  assert.ok(indexed.items[0].number > 0)
  assert.equal((await c('list', { q: '#' + indexed.items[0].number })).items[0].id, id)
  assert.equal((await c('list', { q: '#' + indexed.items[0].number + '0' })).total, 0)
  assert.equal((await c('list', { q: '备注 另一条' })).total, 0)
  assert.notEqual(local.version(), initial)
  assert.equal(local.all()[0].id, id)
  const revision = (await c('get', { id })).task.revision
  const results = await Promise.allSettled([
    b('update', { id, revision, status: 'doing', request: 'b1' }),
    c('update', { id, revision, status: 'done', request: 'c1' }),
  ])
  assert.equal(results.filter((r) => r.status === 'fulfilled').length, 1)
  assert.match(results.find((r) => r.status === 'rejected').reason.message, /已变更/)
  const now = (await a('get', { id })).task
  assert.equal(now.description, '备注')
  assert.notEqual(now.revision, revision)
  assert.throws(() => local.edit('save', { id, updatedAt: revision, title: '过期' }), /已变更/)
  console.log('三个进程共库、版本冲突、重复请求保护通过')
  const post = await b('post', { id, channel: 'request', body: '请复核', request: 'p1' })
  await c('post', { id, channel: 'request', reply: post.message, body: '已复核', request: 'p2' })
  assert.match(
    await a('post', { id, channel: 'decision', reply: post.message, body: '跨组回复', request: 'p3' }, true),
    /同一/,
  )
  const other = (await b('create', { title: '其他任务', request: 'b-other' })).task
  assert.match(
    await a(
      'post',
      { id: other.id, channel: 'request', reply: post.message, body: '跨任务', request: 'p4' },
      true,
    ),
    /同一/,
  )
  await a('report', { id, run: 'parent', state: 'running', title: '总调度', request: 'r1' })
  await b('report', {
    id,
    run: 'child',
    parent: 'parent',
    state: 'done',
    title: '检查',
    model: 'test',
    request: 'r2',
  })
  assert.match(
    await c('report', { id, run: 'child', state: 'failed', title: '冒用', request: 'r3' }, true),
    /占用/,
  )
  const cursor = (await a('list')).cursor
  await Promise.all(
    Array.from({ length: 60 }, (_, k) =>
      [a, b, c][k % 3]('post', { id, channel: 'progress', body: '验收 ' + k, request: 'load-' + k }),
    ),
  )
  const first = await a('changes', { id, after: cursor, limit: 30 })
  const second = await c('changes', { id, after: first.next, limit: 30 })
  assert.equal(new Set([...first.items, ...second.items].map((x) => x.body)).size, 60)
  assert.equal((await c('changes', { id, after: second.next })).items.length, 0)
  assert.equal((await c('get', { id, channel: 'request' })).recent.length, 2)
  const recent = await c('get', { id, channel: 'progress', limit: 49 })
  const earlier = await a('get', { id, channel: 'progress', limit: 49, before: recent.recent[0].seq })
  assert.equal(earlier.recent.length, 11)
  assert.equal(recent.groups.find((g) => g.channel === 'progress').total, 60)
  assert.ok(earlier.recent.at(-1).seq < recent.recent[0].seq)
  console.log('父子协作、分组和引用、60 条并发留言增量分页通过')
  granted.clients.dsh.board = false
  const next = local.policy.save(granted)
  assert.match(await c('post', { id, channel: 'request', body: '无权限', request: 'revoked' }, true), /权限/)
  assert.equal((await b('changes', { after: second.next })).items.length, 0)
  next.clients.codex.read = false
  local.policy.save(next)
  assert.match(await a('list', {}, true), /权限/)
  assert.throws(() => local.policy.save(next), /变更/)
  local.edit('archive', { id, updatedAt: now.revision })
  assert.match(await b('get', { id }, true), /归档/)
  assert.deepEqual(
    (await b('changes', { after: 0 })).items.filter((x) => x.task === id).map((x) => x.action),
    ['archive'],
  )
  const saved = fs.mkdtempSync(path.join(home, 'backup-'))
  local.backup(saved)
  const copy = require(storeFile).taskStore(saved)
  try {
    assert.equal(copy.all().length, 2)
    assert.ok(copy.all().find((t) => t.id === id).archived)
    assert.throws(() => copy.access('codex', 'list'), /权限/)
    copy.edit('restore', { id, updatedAt: copy.all().find((t) => t.id === id).updatedAt })
    assert.equal(copy.access('user', 'get', { id }).runs.length, 2)
    assert.equal(copy.access('user', 'get', { id, channel: 'progress', limit: 80 }).recent.length, 60)
  } finally {
    copy.close()
  }
  console.log('动态撤权、归档、备份通过')
}
run()
  .catch((e) => {
    console.error(e)
    process.exitCode = 1
  })
  .finally(async () => {
    await Promise.all(clients.map((c) => c.close()))
    local.close()
  })
