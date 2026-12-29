// 使用 tests/workbench.py 准备的独立资料库与合成用户目录。
const fs = require('node:fs'),
  path = require('node:path'),
  assert = require('node:assert/strict')
const { _electron } = require(
  process.env.DESK_PLAYWRIGHT || 'playwright-core',
)
if (!process.env.DESK_TEST_DUO_PORT) throw Error('请使用 tests/workbench.py 运行隔离测试')
const home = fs.mkdtempSync(path.resolve(__dirname, '../../build/desk-test-'))
const env = { ...process.env, PERSONAL_DESK_TEST_DATA: home }
delete env.ELECTRON_RUN_AS_NODE
const exe = process.argv[2]
async function run(first) {
  const app = await _electron.launch({
    executablePath: exe || path.join(process.env.DESK_ELECTRON, 'electron.exe'),
    args: exe ? [] : [path.join(__dirname, 'dist')],
    env,
    timeout: 45000,
  })
  try {
    const page = await app.firstWindow()
    page.on('pageerror', (e) => console.error(e.message.slice(0, 120)))
    page.setDefaultTimeout(25000)
    const click = async (name) => {
      const scope = (await page.locator('dialog[open]').count()) ? page.locator('dialog') : page
      await scope.getByRole('button', { name, exact: true }).first().click()
    }
    await page.locator('.fc-daygrid-day').first().waitFor()
    if (!first) {
      await page.locator('.task').first().waitFor()
      assert.equal(await page.locator('.task').count(), 1)
      await click('完成')
      await page.locator('.task.done').waitFor()
      await page.locator('.task .title').click()
      await click('归档')
      await page.locator('dialog').waitFor({ state: 'hidden' })
      await click('归档')
      await click('恢复')
      await click('全部任务')
      await page.locator('.task.done').waitFor()
      await app.evaluate(({ dialog }, folder) => {
        dialog.showOpenDialog = async () => ({ filePaths: [folder], canceled: false })
      }, home)
      await click('备份任务')
      await page.locator('.notice').filter({ hasText: '任务备份已保存' }).waitFor()
      const backup = path.join(
        home,
        fs.readdirSync(home).find((n) => n.startsWith('工作台备份-')),
      )
      const db = new (require('node:sqlite').DatabaseSync)(path.join(backup, 'workbench.db'), {
        readOnly: true,
      })
      assert.equal(db.prepare('PRAGMA integrity_check').get().integrity_check, 'ok')
      const task = JSON.parse(fs.readFileSync(path.join(backup, 'tasks.json'), 'utf8'))[0]
      assert.equal(task.statusCode, 'done')
      assert.equal(db.prepare('SELECT id FROM tasks').get().id, task.id)
      assert.ok(task.extra.asset)
      db.close()
      console.log('SQLite + JSON backup OK')
      console.log('reopen, complete, archive, restore OK')
      return
    }
    await page.locator('article').first().waitFor({ timeout: 28000 })
    console.log('asset count on page', await page.locator('article').count())
    await page.locator('input[type=search]').fill('工作台测试资料')
    await page.waitForFunction(
      () =>
        document.querySelector('.assets .bar small')?.textContent.includes('匹配') &&
        !document.querySelector('.assets .empty'),
    )
    await page.locator('.assets article .title').first().waitFor()
    await page.locator('article .title').first().click()
    await page.locator('dialog pre').waitFor()
    await click('从资料创建任务')
    await page.locator('dialog input[maxlength="160"]').fill('日历本地合成验收')
    await click('保存任务')
    await page.locator('.task').first().waitFor()
    await page.locator('[title="查看关联资料"]').click()
    await page.locator('dialog pre').waitFor()
    await click('关闭')
    await page.locator('input[type=search]').fill('synthetic-no-real-text-8de930')
    await page.getByText('没有找到匹配的资料').waitFor()
    assert.ok((await page.locator('.search').boundingBox()).height < 60)
    await page.locator('.fc-next-button').click()
    await page.locator('.fc-backToday-button').click()
    await page.locator('.fc-day-today .fc-event').waitFor()
    await page.screenshot({ path: path.join(home, 'check.png') })
    console.log('search, link, save OK', home)
    await page.locator('[title="准备派单草稿"]').click()
    await click('DuoAgent')
    await click('填入草稿，暂不发送')
    const view = async () =>
      app.evaluate(({ BrowserWindow }) => BrowserWindow.getAllWindows()[0].contentView.children.length)
    await page.locator('aside button.on').filter({ hasText: 'DuoAgent' }).waitFor({ timeout: 21000 })
    assert.equal(await view(), 1)
    assert.ok(
      await app.evaluate(async ({ BrowserWindow }) =>
        BrowserWindow.getAllWindows()[0].contentView.children[0].webContents.executeJavaScript(
          "document.querySelector('#text').value==='日历本地合成验收'",
        ),
      ),
    )
    // 只在测试应用的隔离页替换模拟单子的读取结果。无模型调用和真实派单。
    assert.ok(
      await app.evaluate(async ({ BrowserWindow }) => {
        const wc = BrowserWindow.getAllWindows()[0].contentView.children[0].webContents
        return wc.executeJavaScript(`(async()=>{
        const task=document.querySelector('#text').dataset.deskTask
        if(!task||typeof window.personalDeskStatus!=='function')return false
        const original=window.fetch
        const id='synthetic_01'
        window.fetch=(url,o)=>{
          if(url!='/api/job'||JSON.parse(o.body).id!==id)return original(url,o)
          return Promise.resolve(new Response(JSON.stringify({id,form:{text:'演示'},state:'ok',demo:true,requests:0,started:new Date().toISOString(),plan:[{id:'work',role:'test',harness:'fixture',model:'fixture-duo',needs:[]}],results:{work:{status:'ok',output:'fixture-private'}}})))
        }
        window.personalDeskJob={task,id}
        location.hash='job/'+id
        return true
      })()`)
      }),
    )
    await click('协作台')
    await page.locator('.branch').filter({ hasText: 'fixture-duo' }).waitFor()
    assert.equal(await page.getByText('fixture-private').count(), 0)
    await click('藏页资料库')
    await page.locator('aside button.on').filter({ hasText: '藏页资料库' }).waitFor()
    assert.equal(await view(), 1)
    assert.ok(
      await app.evaluate(async ({ BrowserWindow }) =>
        BrowserWindow.getAllWindows()[0].contentView.children[0].webContents.executeJavaScript(
          `new Promise(resolve=>{let n=0;const t=setInterval(()=>{if(document.querySelector('.app-shell .searchbox')){clearInterval(t);resolve(true)}else if(++n>100){clearInterval(t);resolve(false)}},100)})`,
        ),
      ),
    )
    await click('今日与计划')
    await page.locator('main').waitFor()
    console.log('draft only, embedded views OK')
  } catch (e) {
    console.error('验收异常', e.message.slice(0, 320))
    throw e
  } finally {
    const timer = setTimeout(() => {
      app.process().kill()
      process.exit(1)
    }, 6000)
    await app.close()
    clearTimeout(timer)
  }
}
run(true)
  .then(() => run(false))
  .catch((e) => {
    console.error(e.message.slice(0, 450))
    process.exitCode = 1
  })
