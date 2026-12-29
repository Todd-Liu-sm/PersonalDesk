// 实际启动本机 Codex CLI，独立 CODEX_HOME + 本机 Responses 回环服务，禁用外部代理。
const fs = require('node:fs'),
  path = require('node:path'),
  http = require('node:http')
const { once } = require('node:events'),
  { setTimeout: sleep } = require('node:timers/promises'),
  { execFileSync } = require('node:child_process'),
  assert = require('node:assert/strict')
const entry = path.resolve(__dirname, '../../build')
fs.mkdirSync(entry, { recursive: true })
const home = fs.mkdtempSync(path.join(entry, 'codex-check-'))
function bundle(file) {
  const out = path.join(home, file + '.cjs')
  require('esbuild').buildSync({
    platform: 'node',
    bundle: true,
    entryPoints: [path.join(__dirname, file)],
    outfile: out,
  })
  return require(out)
}
const store = bundle('tasks.ts').taskStore(home)
const { runner } = bundle('codex.cjs')
const dispatch = runner(store, home)
const todo = store.access('user', 'create', { title: '验收派单' }).task
const state = {
  id: todo.id,
  revision: todo.revision,
  folder: home,
  text: 'reply only task-check-ok',
  write: false,
  model: 'local-fixture',
}
const requests = []
const server = http.createServer(async (req, res) => {
  if (req.method !== 'POST' || !req.url.endsWith('/responses')) {
    res.writeHead(404)
    res.end()
    return
  }
  for await (const chunk of req) {
  }
  requests.push(req.url)
  const output = {
    type: 'message',
    id: 'msg_local',
    status: 'completed',
    role: 'assistant',
    content: [{ type: 'output_text', text: 'task-check-ok', annotations: [] }],
  }
  const response = {
    id: 'resp_local',
    object: 'response',
    created_at: Date.now() / 1000,
    model: 'local-fixture',
    output: [],
    status: 'in_progress',
  }
  res.writeHead(200, { 'Content-Type': 'text/event-stream' })
  let seq = 0
  function event(type, payload) {
    res.write(
      'event: ' + type + '\ndata: ' + JSON.stringify({ type, sequence_number: seq++, ...payload }) + '\n\n',
    )
  }
  event('response.created', { response })
  event('response.output_item.added', {
    output_index: 0,
    item: { ...output, content: [], status: 'in_progress' },
  })
  event('response.output_text.delta', {
    output_index: 0,
    item_id: output.id,
    content_index: 0,
    delta: 'task-check-ok',
  })
  event('response.output_item.done', { output_index: 0, item: output })
  event('response.completed', {
    response: {
      ...response,
      status: 'completed',
      output: [output],
      usage: { input_tokens: 30, output_tokens: 4, total_tokens: 34 },
    },
  })
  res.end()
})
async function main() {
  assert.ok(dispatch.available())
  execFileSync('git', ['init', '--quiet'], { cwd: home, windowsHide: true })
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  const env = [
    'SYSTEMROOT',
    'COMSPEC',
    'WINDIR',
    'PATH',
    'PATHEXT',
    'SYSTEMDRIVE',
    'NUMBER_OF_PROCESSORS',
    'PROCESSOR_ARCHITECTURE',
    'LANG',
  ]
  for (const k of Object.keys(process.env)) if (!env.includes(k.toUpperCase())) delete process.env[k]
  Object.assign(process.env, {
    CODEX_HOME: home,
    USERPROFILE: home,
    LOCALAPPDATA: home,
    APPDATA: home,
    HOME: home,
    TEMP: home,
    TMP: home,
    NO_PROXY: '127.0.0.1,localhost',
    HTTP_PROXY: 'http://127.0.0.1:1',
    HTTPS_PROXY: 'http://127.0.0.1:1',
    CI: '1',
    DO_NOT_TRACK: '1',
  })
  fs.writeFileSync(
    path.join(home, 'config.toml'),
    [
      'model_provider="lab"',
      'model="local-fixture"',
      'check_for_update_on_startup=false',
      '[model_providers.lab]',
      'name="Offline"',
      'base_url="http://127.0.0.1:' + server.address().port + '/v1"',
      'wire_api="responses"',
      '[analytics]',
      'enabled=false',
    ].join('\n'),
  )
  assert.throws(() => dispatch.create(state), /允许/)
  store.policy.save({ ...store.policy.read(), codexLaunch: true })
  assert.throws(() => dispatch.create({ ...state, write: true }), /写入/)
  const run = dispatch.create(state)
  assert.throws(() => dispatch.create(state), /运行/)
  for (let n = 0; n < 300 && dispatch.active(); n++) await sleep(100)
  if (dispatch.active()) dispatch.stop(run)
  const item = dispatch.jobs()[0]
  console.log('Codex', item.state, item.step, '本机请求', requests.length, '用量', item.tokens)
  assert.equal(item.state, 'done')
  assert.equal(item.result, 'task-check-ok')
  const result = store.access('user', 'get', { id: todo.id })
  assert.equal(result.runs[0].state, 'done')
  assert.ok(!JSON.stringify(result).includes(item.result))
  assert.equal(item.tokens, 34)
}
main()
  .catch((e) => {
    console.error(e.message.slice(0, 110))
    process.exitCode = 1
  })
  .finally(() => {
    server.close()
    server.closeAllConnections()
    if (!dispatch.active()) store.close()
  })
