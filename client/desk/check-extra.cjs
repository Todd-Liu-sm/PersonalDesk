// 安全边界、归档、观察投影和工作台派单。所有输入和文件均为隔离的合成样本。
const fs = require('node:fs'),
  path = require('node:path'),
  assert = require('node:assert/strict')
const { DatabaseSync } = require('node:sqlite')
const { gzipSync, zstdCompressSync } = require('node:zlib')
const root = path.resolve(__dirname, '../../build')
fs.mkdirSync(root, { recursive: true })
const home = fs.mkdtempSync(path.join(root, 'desk-extra-'))
const file = (p) => path.join(home, p)
function load(mod) {
  const target = file(mod + '.cjs')
  require('esbuild').buildSync({
    entryPoints: [path.join(__dirname, mod)],
    platform: 'node',
    bundle: true,
    outfile: target,
  })
  return require(target)
}
function put(name, data) {
  fs.mkdirSync(path.dirname(file(name)), { recursive: true })
  fs.writeFileSync(file(name), data)
}
function db(name, sql) {
  fs.mkdirSync(path.dirname(file(name)), { recursive: true })
  const c = new DatabaseSync(file(name))
  try {
    c.exec(sql)
  } finally {
    c.close()
  }
}
function testObserve() {
  const { observe } = require('./observe.cjs')
  db(
    '.codex/state_5.sqlite',
    [
      'create table threads(id,title,source,model,updated_at_ms,agent_role,tokens_used,archived);',
      'create table thread_spawn_edges(parent_thread_id,child_thread_id);',
      "insert into threads values('p','title-a','{}','model-p',1800000000000,'lead',25,0),('c','token=abcxyz','{}','model-c',1800000000010,'role',0,0),('a','old','{}',null,0,null,null,1);",
      "insert into thread_spawn_edges values('p','c')",
    ].join(''),
  )
  db(
    '.local/share/opencode/opencode.db',
    [
      'create table session_v2 (id,title,parent_id,time_updated);',
      'create table session_message (session_id,seq,type,data);',
      "insert into session_v2 values('s','title-oc',null,1800000000020);",
      "insert into session_message values('s',1,'assistant','" +
        JSON.stringify({ modelID: 'fixture-oc', tokens: { input: 6, output: 9 }, text: '_not_a_field_' }) +
        "')",
    ].join(''),
  )
  db(
    '.dsh/sessions/.segments/sessions.sqlite',
    [
      'create table session_summary(session_id,parent_session,agent_preset,last_event_time,created_at);',
      'create table session_llm_calls(session_id,seq,model,input_tokens,output_tokens);',
      "insert into session_summary values('t','par','helper',1800000000050,0);",
      "insert into session_llm_calls values('t',2,'fixture-dsh',11,4);",
    ].join(''),
  )
  put(
    'local/sessions/first/session.v4.jsonl.zstd',
    zstdCompressSync(
      Buffer.from(
        [
          JSON.stringify({ id: 'legacy' }),
          JSON.stringify({
            type: 'assistant/message',
            data: { message: { source: { model: 'fixture-legacy' }, text: '_not_a_field_' } },
          }),
        ].join('\n'),
      ),
    ),
  )
  db(
    '.duoagent/billing.sqlite3',
    [
      'create table timeline(id,source,job,stage,at,detail);',
      "insert into timeline values(1,'auto','demo','执行','2026-12-28T23:35:00Z','fixture-duo'),(2,'auto','demo','待验收','2026-12-28T23:35:01Z','_not_a_field_')",
    ].join(''),
  )
  const read = (p) => observe(p, home, file('local'))
  assert.deepEqual(read({ observe: {} }).sources, [])
  const p = { observe: { codex: true, dsh: true, opencode: true, duo: true } }
  const out = read(p)
  assert.ok(out.sources.every((s) => s.ok))
  assert.equal(out.rows.length, 6)
  assert.ok(out.rows.every((x) => x.tokens === null))
  assert.doesNotMatch(JSON.stringify(out), /title-a|title-oc|_not_a_field_|abcxyz/)
  const rows = read({ ...p, captureTitles: true, showUsage: true }).rows
  assert.doesNotMatch(JSON.stringify(rows), /abcxyz|_not_a_field_/)
  assert.equal(rows.find((r) => r.id === 'Codex:c').parent, 'Codex:p')
  assert.equal(rows.find((r) => r.id === 'Codex:p').title, 'title-a')
  assert.equal(rows.find((r) => r.id === 'OpenCode:s').tokens, 15)
  assert.equal(rows.find((r) => r.id === 'DSH:t').tokens, 15)
  assert.equal(rows.find((r) => r.id === 'DSH 本地:legacy').model, 'fixture-legacy')
  assert.equal(rows.find((r) => r.host === 'duo').state, 'waiting')
  assert.equal(read({ observe: { codex: true } }).rows.length, 2)
  console.log('五种合成来源、按端关闭、标题与用量开关、父子关系、字段过滤通过')
}
async function testFeed() {
  const { pack, unpack, reader, parse } = load('sources.cjs')
  const src = ['测试', '公开示例', 'https://example.com/feed']
  const item = parse(
    '<rss><channel><item><title>同题</title><link>https://example.com/01</link><description>简介</description></item></channel></rss>',
    src,
  )[0]
  assert.throws(() => parse('<!DOCTYPE html><rss/>', src))
  const archive = pack([item, { ...item, url: 'https://example.com/02', secret: 'omit' }], home)
  assert.equal(unpack(archive.file).items.length, 2)
  assert.doesNotMatch(JSON.stringify(unpack(archive.file)), /secret|omit/)
  put('broken.gz', 'bad')
  assert.throws(() => unpack(file('broken.gz')), /损坏/)
  put(
    'mix.gz',
    gzipSync(
      JSON.stringify({
        format: 'desk-public-v1',
        items: [item, item, { ...item, url: 'file:///example' }, null],
      }),
    ),
  )
  assert.equal(unpack(file('mix.gz')).skipped, 3)
  put('too-large.gz', gzipSync(Buffer.alloc(3000001)))
  assert.throws(() => unpack(file('too-large.gz')), /超过/)
  let fail = false
  const a = reader(home, async () => {
    if (fail) throw Error('offline')
    return Array.from({ length: 420 }, (_, i) => ({ ...item, url: item.url + '?n=' + i, at: i + 10 }))
  })
  const name = a.read().sources[0][1]
  assert.equal((await a.refresh([name])).items.length, 350)
  fail = true
  const same = await a.refresh([name])
  assert.equal(same.items.length, 350)
  assert.deepEqual(same.errors, [name])
  assert.throws(() => a.add('https://example.com/test'))
  assert.ok(a.add('example/test').extra.length)
  assert.throws(() => a.add('Example/Test'), /已经/)
  assert.equal(a.remove('example/test').extra.length, 0)
  console.log('公开信息去重、上限、降级、损坏、压缩归档与隐私检查通过')
}
async function testSkill() {
  const name = 'sample'
  const dir = file('.agents/skills/' + name)
  const original = '---\nname: sample\ndescription: test\n---\nbody'
  put('.agents/skills/' + name + '/SKILL.md', original)
  put(
    'Cangye-Migration-01/capabilities.json',
    JSON.stringify({ skills: { [name]: { source: dir }, alien: { source: home } } }),
  )
  put('SKILL.md', '---\nname: other\n---\nbody')
  const mgr = load('capabilities.cjs').manager({
    home,
    local: home,
    root: home,
    user: home,
    dialog: { showMessageBox: async () => ({ response: 1 }) },
  })
  const s = mgr.skill(name)
  assert.throws(() => mgr.skill('alien'), /未找到/)
  await mgr.saveSkill({ ...s, name, text: original + ' updated' })
  await assert.rejects(() => mgr.saveSkill({ ...s, name, text: original + ' stale' }), /修改/)
  assert.equal(mgr.skill(name).text, original + ' updated')
  assert.equal(
    fs.readFileSync(path.join(file('skill-backups'), fs.readdirSync(file('skill-backups'))[0]), 'utf8'),
    original,
  )
  console.log('技能范围限定、备份、版本冲突通过')
}
async function testPhone(store) {
  const phone = load('mobile.cjs').mobile(store, { assets: __dirname })
  const api = async (url, data, origin) => {
    const u = new URL(url)
    const r = await fetch(u.origin + '/api', {
      method: 'POST',
      headers: {
        Origin: origin || u.origin,
        'Content-Type': 'application/json',
        Authorization: 'Bearer ' + u.hash.slice(1),
      },
      body: JSON.stringify(data),
    })
    return r.status
  }
  try {
    await assert.rejects(() => phone.start('http://test.invalid', false))
    const a = await phone.start('', false)
    await assert.rejects(() => phone.start('', true))
    assert.equal(await api(a.url, { action: 'list' }), 200)
    assert.equal(await api(a.url, { action: 'list' }, 'https://test.invalid'), 403)
    assert.equal(await api(a.url + 'z', { action: 'list' }), 403)
    assert.equal(await api(a.url, { action: 'create', title: 'x', request: 'p' }), 403)
    phone.stop()
    assert.equal((await phone.status()).on, false)
    const b = await phone.start('', true)
    assert.equal(await api(a.url, { action: 'list' }), 403)
    assert.equal(await api(b.url, { action: 'send', request: 'no' }), 400)
    assert.equal(await api(b.url, { action: 'create', title: 'x', request: 'p' }), 200)
    assert.equal(await api(b.url, { action: 'create', title: 'x', request: 'p' }), 200)
    assert.equal(store.all().length, 1)
    console.log('手机只读、拒绝错误来源和无效访问、换码撤销、重试不重建通过')
  } finally {
    phone.stop()
  }
}
function testDuo(store) {
  const { applyPlan } = require('./duo.cjs')
  const id = store.all()[0].id
  const steps = [
    { role: 'code', harness: 'h1', model: 'm1', id: 'work', status: 'running' },
    { id: 'check', role: 'review', harness: 'h2', model: 'm2', needs: ['work'], status: 'waiting' },
  ]
  const known = new Map()
  const update = (state) => applyPlan(store, id, { id: 'fake', state, steps }, known)
  update('running')
  update('running')
  steps.forEach((s) => (s.status = 'ok'))
  update('ok')
  const result = store.access('user', 'get', { id })
  assert.equal(result.runs.length, 3)
  assert.equal(result.recent.filter((x) => x.run).length, 6)
  assert.equal(result.runs.find((r) => r.model === 'm2').parent, 'duo-fake-work')
  console.log('本地调度步骤回写、依赖与重复事件去重通过')
}
async function run() {
  testObserve()
  await testFeed()
  await testSkill()
  const store = load('tasks.ts').taskStore(home)
  try {
    await testPhone(store)
    testDuo(store)
  } finally {
    store.close()
  }
}
run().catch((e) => {
  console.error(e)
  process.exitCode = 1
})
