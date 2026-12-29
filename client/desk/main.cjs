const { app, BrowserWindow, WebContentsView, dialog, ipcMain, shell } = require('electron')
const fs = require('node:fs'),
  path = require('node:path'),
  { spawn } = require('node:child_process')
const { setTimeout: wait } = require('node:timers/promises')
const { taskStore } = require('./tasks.ts')
const { DeskError } = require('./policy.ts')
const { live } = require('./live.cjs')
const local = process.env.LOCALAPPDATA
const base = path.join(local, 'Cangye')
const home = process.env.PERSONAL_DESK_TEST_DATA || path.join(local, 'PersonalDesk')
const root = app.isPackaged ? path.dirname(process.execPath) : path.resolve(__dirname, '../../..')
const exe = app.isPackaged
  ? path.join(process.resourcesPath, 'Cangye', 'Cangye.exe')
  : path.join(root, '.venv/Scripts/python.exe')
const argsFor = (args) => app.isPackaged ? args : ['-E', '-s', '-X', 'utf8', path.join(root, 'start.py'), ...args]
const programs = process.env.ProgramFiles || path.join(process.env.SystemDrive || 'C:', '/Program Files')
const optional = (env, ...choices) => [process.env[env], ...choices].find(p => p && path.isAbsolute(p) && fs.existsSync(p))
const cc = optional('DESK_CC_SWITCH', path.join(local,'Programs/CC Switch/cc-switch.exe'),path.join(programs,'CC Switch/cc-switch.exe'))
const duoPort = process.env.PERSONAL_DESK_TEST_DATA && Number(process.env.DESK_TEST_DUO_PORT) || 17863
const duo = 'http://127.0.0.1:' + duoPort + '/'
const dsh = optional('DESK_DSH', path.join(local, 'Programs/DSH/DSH.exe'), path.join(programs, 'DSH/DSH.exe'))
app.setPath('userData', path.join(home, 'ui-v2'))
app.setAppUserModelId('local.personal.desk')
let win,
  store,
  active,
  changing = false
const pages = new Map()
function start(exe, args) {
  const child = spawn(exe, args, { windowsHide: true, stdio: 'ignore', detached: true, cwd: root })
  child.on('error', () => {})
  child.unref()
}
async function ensure(check, launch) {
  try {
    return await check()
  } catch {}
  launch()
  for (let i = 0; i < 60; i++) {
    await wait(250)
    try {
      return await check()
    } catch {}
  }
  throw Error('本机服务未就绪')
}
const read = (...parts) => fs.readFileSync(path.join(...parts), 'utf8').trim()
const request = (url, headers) =>
  fetch(url, { headers, redirect: 'error', signal: AbortSignal.timeout(3500) })
async function current() {
  const { port } = JSON.parse(read(base, 'endpoint.json'))
  const secret = read(base, 'owner.key')
  const preferred = path.join(local, 'Cangye-Migration-01', 'library')
  const library = fs.existsSync(preferred) ? read(preferred) : null
  if (
    !Number.isInteger(port) ||
    port < 1 ||
    port > 65535 ||
    !/^[a-f0-9]{64}$/.test(secret) ||
    (library !== null && !/^[a-f0-9]{32}$/.test(library))
  )
    throw Error('未绑定')
  const url = 'http://127.0.0.1:' + port + '/'
  const headers = { Authorization: 'Bearer ' + secret }
  const probe = await request(url + 'api/libraries')
  if (probe.status !== 401 || !(await probe.json()).detail?.includes('本机启动器'))
    throw Error('无法确认本机服务')
  const res = await request(url + 'api/libraries', headers)
  if (!res.ok) throw Error('资料库不可用')
  const info = await res.json()
  const id = library ?? info.default
  if (!info.libraries.some((x) => x.id === id && !x.broken)) throw Error('资料库不可用')
  return { url, headers, secret, library: id }
}
let starting
function library() {
  if (!starting)
    starting = ensure(current, () =>
      start(exe, argsFor(['--no-open'])),
    ).finally(() => {
      starting = null
    })
  return starting
}
async function query(suffix) {
  const c = await library()
  const res = await request(c.url + 'api/' + c.library + suffix, c.headers)
  if (!res.ok) throw Error('资料读取失败')
  return res.json()
}
function fit() {
  if (!active) return
  const [w, h] = win.getContentSize()
  active.setBounds({ x: 174, y: 0, width: w - 174, height: h })
}
function protect(wc) {
  wc.setWindowOpenHandler(() => ({ action: 'deny' }))
  wc.on('will-navigate', (ev) => ev.preventDefault())
  wc.on('will-redirect', (ev) => ev.preventDefault())
  wc.session.setPermissionRequestHandler((_, __, cb) => cb(false))
}
async function show(name, draft) {
  if (changing) throw Error('正在打开')
  changing = true
  try {
    let view = null
    if (name !== 'home') {
      if (!['library', 'duo'].includes(name)) throw Error('无效页面')
      let url, baseUrl
      if (name === 'library') {
        const c = await library()
        baseUrl = c.url
        url = c.url + '#access=' + c.secret + '&library=' + c.library
      } else {
        await ensure(
          async () => {
            if ((await (await request(duo + 'health')).text()) !== 'duoagent-desk-v1')
              throw Error('服务未启动')
          },
          () =>
            start(exe, argsFor(['--desk-agents','--no-browser'])),
        )
        baseUrl = duo
        url = duo + (draft ? '#desk' : '#control')
      }
      view = pages.get(name)
      if (
        view &&
        (view.webContents.isDestroyed() ||
          !view.webContents.getURL().startsWith(baseUrl) ||
          view.webContents.isCrashed())
      ) {
        if (active === view) {
          win.contentView.removeChildView(view)
          active = null
        }
        if (!view.webContents.isDestroyed()) view.webContents.close()
        pages.delete(name)
        view = null
      }
      if (!view) {
        view = new WebContentsView({
          webPreferences: {
            sandbox: true,
            contextIsolation: true,
            nodeIntegration: false,
            partition: 'desk-' + name,
          },
        })
        const wc = view.webContents
        protect(wc)
        if (name === 'duo') require('./duo.cjs').follow(wc, store)
        try {
          await wc.loadURL(url)
        } catch {
          wc.close()
          throw Error('模块未启动')
        }
        pages.set(name, view)
      }
      if (name === 'duo' && draft) {
        if (typeof draft.text !== 'string' || draft.text.length > 6000) throw Error('草稿过长')
        store.access('user', 'get', { id: draft.id, limit: 1 })
        const filled = await view.webContents.executeJavaScript(
          '(' +
            function ({ text, id }) {
              const field = document.getElementById('text')
              if (!field || (field.value.trim() && field.value !== text)) return false
              location.hash = 'desk'
              field.value = text
              field.dataset.deskTask = id
              field.personalDeskDraft = text
              field.dispatchEvent(new Event('input', { bubbles: true }))
              field.focus()
              return true
            }.toString() +
            ')(' +
            JSON.stringify(draft) +
            ')',
        )
        if (!filled) throw Error('请先处理派单页已有草稿')
      }
    }
    if (active) win.contentView.removeChildView(active)
    active = view
    if (view) {
      win.contentView.addChildView(view)
      fit()
    }
  } finally {
    changing = false
  }
}
function setup() {
  store = taskStore(home)
  win = new BrowserWindow({
    title: '个人工作台',
    icon: path.join(__dirname, 'icon.png'),
    width: 1360,
    height: 880,
    minWidth: 1090,
    minHeight: 700,
    backgroundColor: '#f5f6f5',
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      sandbox: true,
      contextIsolation: true,
      nodeIntegration: false,
      partition: 'persist:desk-main',
    },
  })
  win.setMenu(null)
  protect(win.webContents)
  const radar = require('./sources.cjs').reader(home)
  let cold = null
  const apps = {
    rustdesk: optional('DESK_RUSTDESK', path.join(programs, 'RustDesk/rustdesk.exe')),
    baidu: optional('DESK_BAIDU', path.join(process.env.APPDATA, 'baidu/BaiduNetdisk/BaiduNetdisk.exe'), path.join(programs,'BaiduNetdisk/BaiduNetdisk.exe')),
    quark: optional('DESK_QUARK', path.join(local, 'Programs/Quark/quark.exe')),
  }
  const handlers = {
    companion: async (name) => {
      if (!Object.hasOwn(apps, name) || !apps[name] || !fs.existsSync(apps[name])) throw new DeskError('本机未找到该客户端')
      if (process.env.PERSONAL_DESK_TEST_DATA) return true
      if (await shell.openPath(apps[name])) throw new DeskError('请从系统开始菜单打开该软件')
      return true
    },
    cold: async (op) => {
      if (op === 'close') {
        cold = null
        return null
      }
      if (op === 'save') {
        const result = await dialog.showOpenDialog(win, {
          title: '仅导出公开订阅条目，选择网盘同步目录可能上传阅读兴趣',
          properties: ['openDirectory', 'createDirectory'],
        })
        if (result.canceled) return null
        return require('./sources.cjs').pack(radar.read().items, result.filePaths[0])
      }
      if (op !== 'open') throw new DeskError('操作无效')
      const result = await dialog.showOpenDialog(win, {
        title: '按需查看公开订阅包，不导入订阅配置',
        properties: ['openFile'],
        filters: [{ name: '公开订阅', extensions: ['gz'] }],
      })
      if (result.canceled) return null
      cold = require('./sources.cjs').unpack(result.filePaths[0])
      return cold
    },
    radar: (op, data) => {
      if (!['read', 'refresh', 'add', 'remove'].includes(op)) throw Error('未知操作')
      return radar[op](data)
    },
    visit: async (url) => {
      if (
        !(radar.read().items.some((x) => x.url === url) || cold?.items.some((x) => x.url === url)) ||
        new URL(url).protocol !== 'https:'
      )
        throw Error('链接无效')
      const { response } = await dialog.showMessageBox(win, {
        message: '在默认浏览器中打开外部链接？',
        detail: url,
        buttons: ['取消', '打开'],
        cancelId: 0,
        defaultId: 0,
      })
      if (response === 1) await shell.openExternal(url)
    },
    ...live({ store, root, home, win, dialog, exe, argsFor }),
    ...require('./capabilities.cjs').manager({ win, dialog, shell, home, local, root, exe, argsFor, cc }),
    searchIds: async (q, offset) => {
      const page = await query(
        '/screen?limit=200&offset=' +
          Math.max(0, Number(offset) || 0) +
          '&q=' +
          encodeURIComponent(q.slice(0, 180)),
      )
      return { ids: page.items.map((x) => x.id), total: page.total }
    },
    cc: () => cc ? shell.openPath(cc) : '未找到 CC Switch',
    sharing: () => query('/sharing'),
    catalog: async (offset) => {
      const data = await query('/screen?limit=200&offset=' + Math.max(0, Number(offset) || 0))
      return {
        rev: data.rev,
        total: data.total,
        groups: data.groups,
        items: data.items.map(({ id, title, source, project, kind, updated, platform, summary, tags }) => ({
          id,
          title,
          source,
          project,
          kind,
          updated,
          platform,
          summary: summary.slice(0, 260),
          tags,
        })),
      }
    },
    list: () => store.all(),
    backup: async () => {
      const pick = await dialog.showOpenDialog(win, {
        title: '选择本地任务备份目录',
        properties: ['openDirectory', 'createDirectory'],
      })
      if (pick.canceled) return ''
      const dir = fs.mkdtempSync(path.join(pick.filePaths[0], '工作台备份-'))
      store.backup(dir)
      return dir
    },
    folder: () => shell.openPath(home),
    dsh: () => dsh ? shell.openPath(dsh) : '未找到 DSH',
    find: async (q = '') => {
      const data = await query('/screen?limit=12&q=' + encodeURIComponent(q.slice(0, 180)))
      return {
        total: data.total,
        items: data.items.map(({ id, title, source, updated, summary, head }) => ({
          id,
          title,
          source,
          updated,
          summary: summary.slice(0, 160),
          head,
        })),
      }
    },
    read: async (id) => {
      if (!/^[a-f0-9]{32,64}$/.test(id)) throw Error('编号无效')
      const doc = await query('/detail/' + id)
      if (doc.item.archived) throw Error('资料已归档')
      const roles = { user: '我', assistant: '助手' }
      const text = doc.messages
        .map((m) => (roles[m.role] ? '【' + roles[m.role] + '】\n' : '') + m.text)
        .join('\n\n')
      return {
        id,
        title: doc.item.title,
        source: doc.item.source,
        head: doc.item.head,
        text: text.slice(-12000),
      }
    },
    switch: show,
  }
  for (const [name, fn] of Object.entries(handlers))
    ipcMain.handle('desk:' + name, async (e, ...args) => {
      if (e.sender !== win.webContents || e.senderFrame !== win.webContents.mainFrame) throw Error('不可用')
      try {
        return await fn(...args)
      } catch (err) {
        throw Error(
          err instanceof DeskError || err.message === '请先处理派单页已有草稿'
            ? err.message
            : '操作失败，请检查模块或数据是否可用',
        )
      }
    })
  win.on('resize', fit)
  win.on('closed', () => {
    for (const v of pages.values()) if (!v.webContents.isDestroyed()) v.webContents.close()
    store.close()
    app.quit()
  })
  win.loadFile(path.join(__dirname, 'index.html'))
}
if (!app.requestSingleInstanceLock()) app.quit()
else {
  app.on('second-instance', () => {
    if (win) {
      win.restore()
      win.focus()
    }
  })
  app
    .whenReady()
    .then(setup)
    .catch(() => {
      dialog.showErrorBox('个人工作台', '本地任务库启动失败。请检查数据目录。')
      app.quit()
    })
}
