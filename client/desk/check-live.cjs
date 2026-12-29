const fs = require('node:fs'),
  path = require('node:path'),
  assert = require('node:assert/strict')
const { _electron } = require(
  process.env.DESK_PLAYWRIGHT || 'playwright-core',
)
const { Client } = require('@modelcontextprotocol/sdk/client/index.js')
const { StdioClientTransport } = require('@modelcontextprotocol/sdk/client/stdio.js')
if (!process.env.DESK_TEST_DUO_PORT) throw Error('请使用 tests/workbench.py 运行隔离测试')
const root = path.resolve(__dirname, '../../build')
fs.mkdirSync(root, { recursive: true })
const home = fs.mkdtempSync(path.join(root, 'live-check-'))
fs.writeFileSync(
  path.join(home, 'radar.json'),
  JSON.stringify({
    items: [
      {
        topic: '开源社区',
        source: '示例来源',
        title: '离线订阅归档验收',
        url: 'https://example.com/demo',
        summary: '阅读存档',
        at: Date.now(),
      },
    ],
    errors: [],
    at: Date.now(),
  }),
)
const env = { ...process.env, PERSONAL_DESK_TEST_DATA: home }
delete env.ELECTRON_RUN_AS_NODE
const exe = process.argv[2],
  dist = exe ? path.join(path.dirname(exe), 'resources/app') : path.join(__dirname, 'dist')
const clients = []
async function connect(name) {
  const c = new Client({ name, version: '1.0' })
  clients.push(c)
  await c.connect(
    new StdioClientTransport({
      command: process.execPath,
      args: [path.join(dist, 'desk-mcp.cjs'), name],
      env: { PERSONAL_DESK_TEST_DATA: home, NODE_NO_WARNINGS: '1' },
    }),
  )
  return async (tool, args, blocked = false) => {
    const result = await c.callTool({ name: 'task_' + tool, arguments: args })
    if (blocked) return assert.ok(result.isError)
    if (result.isError) throw Error(result.content[0].text)
    return JSON.parse(result.content[0].text)
  }
}
async function test() {
  console.log('isolated test', home)
  const app = await _electron.launch({
    executablePath: exe || path.join(process.env.DESK_ELECTRON, 'electron.exe'),
    args: exe ? [] : [dist],
    env,
    timeout: 50000,
  })
  const errors = []
  try {
    const page = await app.firstWindow()
    page.setDefaultTimeout(22000)
    page.on('pageerror', (e) => errors.push(e.message.slice(0, 120)))
    const click = (name, scope = page) => scope.getByRole('button', { name, exact: true }).first().click()
    const nav = (name) => click(name, page.locator('aside'))
    await page.locator('.fc-daygrid-day').first().waitFor()
    await nav('连接与权限')
    await page.locator('.access table').waitFor()
    // 只在隔离进程模拟授权对话框，绝不放行真实派单或外部观测。
    await app.evaluate(({ dialog }) => {
      dialog.showMessageBox = async (_, { message }) => ({
        response: ['确认扩大授权范围？', '开启临时手机入口？', '在此目录接续共享任务？'].includes(message)
          ? 1
          : 0,
      })
    })
    for (const name of ['Codex', 'OpenCode', 'DSH']) {
      for (const scope of ['读取', '创建', '更新', '发言', '报告执行'])
        await page.getByRole('switch', { name: name + scope, exact: true }).check()
    }
    await page.getByRole('switch', { name: '允许从协作台派给 Codex' }).check()
    await click('保存权限')
    await page.locator('.notice').filter({ hasText: '权限已保存' }).waitFor()
    await page.screenshot({ path: path.join(home, 'access.png') })
    const [a, b, c] = await Promise.all(['codex', 'opencode', 'dsh'].map(connect))
    await nav('今日与计划')
    const t0 = Date.now()
    const task = (
      await a('create', {
        title: '整理跨端任务的验收标准',
        description: '逐项检查协作台与客户端的变更。',
        request: 'a',
      })
    ).task
    await page.locator('.task b').filter({ hasText: '整理跨端' }).waitFor()
    const t1 = Date.now()
    await page.locator('.task .title').click()
    const { id, revision } = task
    const updated = await b('update', {
      id,
      revision,
      status: 'doing',
      title: '跨端协作 · 集成验收',
      request: 'b',
    })
    await page.locator('.task b').filter({ hasText: '集成验收' }).waitFor()
    const t2 = Date.now()
    assert.equal((await c('get', { id })).task.revision, updated.task.revision)
    assert.equal(await page.locator('dialog[open] input[maxlength="160"]').inputValue(), task.title)
    await click('保存任务')
    await page.locator('dialog[open] p').filter({ hasText: '其他客户端修改' }).waitFor()
    await click('关闭')
    console.log('MCP→UI create, edit milliseconds', t1 - t0, t2 - t1)
    await a('report', {
      id,
      run: 'main',
      title: '梳理任务与验收目标',
      model: '演示模型 A',
      state: 'running',
      request: 'r0',
    })
    await c('report', {
      id,
      run: 'research',
      parent: 'main',
      title: '调研开源项目',
      model: '演示模型 B',
      state: 'done',
      request: 'r1',
    })
    await b('report', {
      id,
      run: 'review',
      parent: 'main',
      title: '复核并发场景',
      model: '演示模型 C',
      state: 'waiting',
      request: 'r2',
    })
    await a('post', { id, channel: 'decision', body: '以同一份任务库作为数据来源。', request: 'm1' })
    await a('create', { title: '设计移动端入口', request: 't2' })
    await c('create', { title: '归类项目资料', request: 't3', status: 'done' })
    await page.locator('.task').nth(2).waitFor()
    await page.locator('.task').filter({ hasText: '集成验收' }).locator('[title="查看协作和留言"]').click()
    await page.locator('.branch').nth(2).waitFor()
    await page.waitForTimeout(750)
    assert.equal(await page.locator('.branch').count(), 3)
    await page.locator('.queue input').fill('CoDeX 集成')
    await page.locator('.queue .line').first().waitFor()
    assert.equal(await page.locator('.queue .line').count(), 1)
    await page.locator('.queue input').fill('')
    await page.locator('.time-filters button').filter({hasText:'24 小时'}).click()
    await page.screenshot({ path: path.join(home, 'team.png') })
    await click('分组留言')
    await page.locator('.chips button').filter({ hasText: '决定' }).click()
    await click('回复')
    await page.locator('.compose textarea').fill('核对通过，继续推进。')
    await click('发送留言')
    await page.locator('.post').nth(1).waitFor()
    assert.equal((await b('get', { id, channel: 'decision' })).recent.length, 2)
    await click('交接摘要')
    await page.locator('.post').nth(1).waitFor()
    await click('关联此目录')
    await page.getByRole('button', { name: '取消关联' }).waitFor()
    assert.ok(
      Object.values(JSON.parse(fs.readFileSync(path.join(home, 'context-v1.json'))).links).includes(id),
    )
    await click('取消关联')
    await page.getByRole('button', { name: '关联此目录' }).waitFor()
    assert.deepEqual(JSON.parse(fs.readFileSync(path.join(home, 'context-v1.json'))).links, {})
    await click('派给 Codex')
    await click('核对后发送给 Codex')
    await page.waitForTimeout(300)
    assert.ok(await page.locator('dialog[open]').count())
    await click('关闭')
    await nav('连接与权限')
    await page.getByRole('switch', { name: 'DSH读取', exact: true }).uncheck()
    await click('保存权限')
    await page.waitForTimeout(500)
    await c('list', {}, true)
    await click('Skills')
    await page.locator('.cap').first().waitFor()
    console.log('skill names', await page.locator('.cap').count())
    await click('插件')
    await page.locator('.cap').first().waitFor()
    await click('MCP 服务')
    await page.locator('.cap').filter({ hasText: 'personal_desk' }).first().waitFor()
    await click('版本与更新')
    await page.locator('.cap').filter({ hasText: 'DeepSeek Harness' }).first().waitFor()
    assert.equal(await page.locator('.cap').count(), 4)
    await click('手机接续')
    await page.getByRole('switch', { name: '临时允许协作写入' }).check()
    await click('开启 8 小时')
    const url = await page.getByLabel('临时访问链接').inputValue()
    assert.equal(new URL(url).hostname, '127.0.0.1')
    const opened = app.waitForEvent('window', { timeout: 5000 })
    await app.evaluate(({ BrowserWindow }, url) => {
      const view = new BrowserWindow({
        width: 390,
        height: 810,
        useContentSize: true,
        show: true,
        webPreferences: {
          nodeIntegration: false,
          contextIsolation: true,
          sandbox: true,
          backgroundThrottling: false,
        },
      })
      view.loadURL(url)
    }, url)
    const phone = await opened
    await phone.locator('#tasks .item').first().waitFor({ timeout: 7000 })
    await phone.locator('#new input').fill('手机端测试任务')
    await phone.locator('#new button').click()
    await phone.getByText('手机端测试任务').click({ timeout: 6000 })
    await phone.getByRole('button', { name: '进行中', exact: true }).click({ timeout: 6000 })
    await phone.locator('.actions .on').filter({ hasText: '进行中' }).waitFor({ timeout: 5000 })
    await phone.locator('#reply textarea').fill('本地连接成功')
    await phone.locator('#reply button').click()
    await phone.getByText('本地连接成功').waitFor({ timeout: 6000 })
    await phone.screenshot({ path: path.join(home, 'phone.png') })
    await app.evaluate(({ BrowserWindow }) =>
      BrowserWindow.getAllWindows()
        .find((w) => w.webContents.getURL().startsWith('http://127.0.0.1:17866'))
        ?.destroy(),
    )
    await click('停止并撤销链接')
    await page.getByRole('button', { name: '开启 8 小时' }).waitFor()
    assert.equal((await a('list', { q: '手机端' })).items[0].status, 'doing')
    console.log('phone add, update, post, MCP readback and revoke OK')
    await nav('信息订阅')
    await page.locator('.feed-source').first().waitFor()
    await page.getByText('离线订阅归档验收').waitFor()
    const folder = (destination) =>
      app.evaluate(({ dialog }, target) => {
        dialog.showOpenDialog = async () => ({ canceled: false, filePaths: [target] })
      }, destination)
    await folder(home)
    await click('压缩归档')
    await page.locator('.notice').filter({ hasText: '已核对 1 条' }).waitFor()
    await folder(
      path.join(
        home,
        fs.readdirSync(home).find((n) => n.endsWith('.json.gz')),
      ),
    )
    await click('按需打开')
    await page.getByText('按需阅读', { exact: true }).waitFor()
    await page.locator('button[title="带来源创建任务"]').click()
    assert.equal(await page.locator('dialog[open] input[maxlength="160"]').inputValue(), '离线订阅归档验收')
    assert.match(await page.locator('dialog[open] textarea').inputValue(), /example.com/)
    await click('关闭')
    await click('返回近期缓存')
    await page.locator('.feed-source').first().waitFor()
    console.log('synthetic feed → archive → task draft OK')
    await nav('资料与记忆')
    await page.locator('.record').first().waitFor({ timeout: 40000 })
    await page.getByLabel('自动折叠周期').selectOption('7')
    await page.locator('.notice').filter({ hasText: '自动摘录周期' }).waitFor()
    assert.equal(JSON.parse(fs.readFileSync(path.join(home, 'context-v1.json'))).period, 7)
    await page.locator('.indexer input[type=search]').fill('工作台测试资料')
    await page.locator('.indexer input[type=search]').press('Enter')
    await page.locator('.indexer .record').first().waitFor({ timeout: 18000 })
    await page.locator('.indexer .switcher button').filter({ hasText: '分层记忆' }).click()
    await page.locator('.record').first().waitFor()
    console.log('grouped messages, permissions, skill + memory index OK')
    assert.deepEqual(errors, [])
  } catch (e) {
    console.error(errors)
    throw e
  } finally {
    await Promise.all(clients.map((c) => c.close()))
    const timer = setTimeout(() => {
      app.process().kill()
      process.exit(1)
    }, 8000)
    await app.close()
    clearTimeout(timer)
  }
}
test().catch((e) => {
  console.error(
    e.message.slice(0, 600),
    e.stack
      .split('\n')
      .filter((x) => x.includes('check-live'))
      .slice(-3),
  )
  process.exitCode = 1
})
