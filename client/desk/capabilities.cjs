// 目录只展示能力名称与来源，不把宿主配置或授权字段发送给渲染器。
const path = require('node:path'),
  fs = require('node:fs'),
  os = require('node:os')
const { randomUUID, createHash } = require('node:crypto')
const { check, hosts, DeskError } = require('./policy.ts')
const { execFile } = require('node:child_process')
const execute = require('node:util').promisify(execFile)
const hash = (data) => createHash('sha256').update(data).digest('hex')
const dirs = (p) =>
  fs.existsSync(p)
    ? fs
        .readdirSync(p, { withFileTypes: true })
        .filter((x) => x.isDirectory() && !x.name.startsWith('.'))
        .map((x) => x.name)
    : []
function manager({ win, dialog, shell, home, local, root, exe, argsFor, cc, user = os.homedir() }) {
  const json = (file) => {
    try {
      return JSON.parse(fs.readFileSync(file, 'utf8'))
    } catch {
      return {}
    }
  }
  function skills() {
    const raw = json(path.join(local, 'Cangye-Migration-01', 'capabilities.json'))
    const roots = [
      '.agents/skills',
      '.codex/skills',
      '.config/opencode/skills',
      '.claude/skills',
      '.dsh/skills',
    ].map((x) => path.join(user, x))
    roots.push(path.join(root, 'scripts'))
    // 导入清单之外，也支持直接识别和编辑本机用户级技能；多个同名来源只展示，不猜测写入目标。
    raw.skills ||= {}
    const entries = Object.create(null)
    for (const name of new Set(roots.flatMap(dirs))) {
      if (!/^[a-z0-9][a-z0-9-]*$/.test(name) || Object.hasOwn(raw.skills, name)) continue
      const found = roots.map(r => path.join(r, name)).filter(p => fs.existsSync(path.join(p, 'SKILL.md')))
      if (found.length) raw.skills[name] = { status: found.length === 1 ? '本机' : '同名多份', source: found.length === 1 ? found[0] : null }
    }
    for (const [name, v] of Object.entries(raw.skills || {})) {
      if (!/^[a-z0-9][a-z0-9-]*$/.test(name)) continue
      const labels = ['共享目录', 'Codex', 'OpenCode', 'Claude Code', 'DSH', '本项目']
      const available = roots.flatMap((r, i) =>
        fs.existsSync(path.join(r, name, 'SKILL.md')) ? [labels[i]] : [],
      )
      const item = (entries[name] = { description: [v.status || '已登记', ...available].join(' · ') })
      if (!v.source) continue
      const file = path.join(v.source, 'SKILL.md')
      if (!fs.existsSync(file) || fs.lstatSync(file).isSymbolicLink()) continue
      const real = fs.realpathSync(file)
      if (roots.some((r) => path.join(r, name, 'SKILL.md').toLowerCase() === real.toLowerCase()))
        item.file = real
    }
    return { raw, entries }
  }
  function find(name) {
    const file = skills().entries[name]?.file
    check(file && fs.statSync(file).size <= 256 * 1024, '未找到可编辑的用户技能')
    return file
  }
  async function releases() {
    const npm = path.join(user, 'AppData/Roaming/npm/node_modules')
    const localVersions = {
      Codex: json(path.join(npm, '@openai/codex/package.json')).version,
      OpenCode: json(path.join(npm, 'opencode-ai/package.json')).version,
      'DeepSeek Harness': process.env.DESK_DSH_ROOT ? json(path.join(process.env.DESK_DSH_ROOT, 'package.json')).version : '',
      'CC Switch': '',
    }
    if (cc && fs.existsSync(cc)) {
      try {
        const result = await execute(
          path.join(process.env.SYSTEMROOT, 'System32/WindowsPowerShell/v1.0/powershell.exe'),
          [
            '-NoProfile',
            '-NonInteractive',
            '-Command',
            "(Get-Item -LiteralPath $env:DESK_CC_PATH).VersionInfo.ProductVersion",
          ],
          { windowsHide: true, timeout: 4000, env: {...process.env, DESK_CC_PATH: cc} },
        )
        localVersions['CC Switch'] = result.stdout.trim()
      } catch {}
    }
    const cached = json(path.join(home, 'radar.json')).items || []
    const result = {}
    for (const [name, installed] of Object.entries(localVersions)) {
      const entry = cached.find(
        (v) =>
          v.source === name &&
          /^https:\/\/github\.com\/[^/]+\/[^/]+\/releases\/tag\/(?:rust-|dsh-)?v\d+\./.test(v.url),
      )
      const tag = entry?.url.split('/').at(-1)
      const kind = tag && /alpha|beta|preview|rc/i.test(tag) ? '预览版本' : '发布记录'
      const local = ['Codex', 'OpenCode'].includes(name)
        ? '本机 CLI'
        : name === 'DeepSeek Harness'
          ? '本机构建'
          : '本机'
      result[name] = {
        description:
          local + ' ' + (installed || '未检测到') + ' · ' + (tag ? kind + ' ' + tag : '尚未缓存发布信息'),
        url: entry?.url,
      }
    }
    return result
  }
  return {
    register: async (host) => {
      check(hosts.includes(host) && !process.env.PERSONAL_DESK_TEST_DATA, '仅在正式版可接入宿主')
      const { response } = await dialog.showMessageBox(win, {
        type: 'question',
        buttons: ['取消', '备份并接入'],
        defaultId: 0,
        cancelId: 0,
        message: '向 ' + host + ' 添加任务服务？',
        detail:
          '仅追加 personal_desk MCP，配置将由当前 Windows 用户加密备份。已有不同的同名服务会保留。客户端需重新加载，具体权限请另行保存。',
      })
      if (response !== 1) return false
      try {
        await execute(
          exe,
          argsFor(['--desk-connect', '--apply', '--hosts', host]),
          { cwd: root, windowsHide: true, timeout: 60000 },
        )
        return true
      } catch {
        throw new DeskError('未能接入，请核对客户端安装路径和同名服务')
      }
    },
    capabilities: async (tab) => {
      const { raw, entries } = skills()
      const plugins = {},
        mcp = {}
      const cache = path.join(user, '.codex/plugins/cache')
      for (const owner of dirs(cache))
        for (const plugin of dirs(path.join(cache, owner))) {
          const versions = dirs(path.join(cache, owner, plugin))
          plugins[owner + ' / ' + plugin] = { description: '本机缓存 · ' + versions.join('、') }
        }
      let info
      try {
        const out = await execute(
          exe,
          argsFor(['--desk-connect', '--inventory']),
          { cwd: root, windowsHide: true, timeout: 12000 },
        )
        info = JSON.parse(out.stdout)
      } catch {}
      for (const [name, clients] of Object.entries(info?.mcp || raw.mcp || {}))
        if (Array.isArray(clients)) mcp[name] = { description: clients.join(' · ') }
      const updates = tab === 'updates' ? await releases() : {}
      return {
        plugins,
        mcp,
        updates,
        verified: !!info,
        registered: info?.registered || [],
        drift: info?.drift || [],
        unreadable: info?.unreadable || [],
        skills: Object.fromEntries(
          Object.entries(entries).map(([k, v]) => [k, { description: v.description, canOpen: !!v.file }]),
        ),
      }
    },
    openSkill: (name) => shell.openPath(path.dirname(find(name))),
    skill: (name) => {
      const file = find(name),
        bytes = fs.readFileSync(file)
      return { text: bytes.toString('utf8'), hash: hash(bytes), file }
    },
    saveSkill: async (data) => {
      const { name, text } = data,
        file = find(name)
      check(
        typeof text === 'string' &&
          Buffer.byteLength(text) < 256 * 1024 &&
          /^\uFEFF?---\r?\n[\s\S]+?\n---\r?\n/.test(text) &&
          !text.includes('\0'),
        '请保留完整的技能说明头',
      )
      const { response } = await dialog.showMessageBox(win, {
        type: 'question',
        defaultId: 0,
        cancelId: 0,
        buttons: ['取消', '保存到源文件'],
        message: '修改共同使用的技能？',
        detail:
          file + '\n\n共享该文件的客户端下次加载后会读到这些变化。原件会保存在工作台的 skill-backups 目录。',
      })
      if (response !== 1) return false
      const old = fs.readFileSync(file)
      check(file === find(name) && hash(old) === data.hash, '技能已由其他应用修改，请重新打开')
      const dir = path.join(home, 'skill-backups')
      fs.mkdirSync(dir, { recursive: true })
      const id = randomUUID()
      fs.writeFileSync(path.join(dir, name + '-' + id + '.md'), old, { flag: 'wx' })
      const tmp = file + '.' + id + '.tmp'
      fs.writeFileSync(tmp, text, { flag: 'wx' })
      check(hash(fs.readFileSync(file)) === data.hash, '文件已变更，请重新打开')
      fs.renameSync(tmp, file)
      return true
    },
  }
}
module.exports = { manager }
