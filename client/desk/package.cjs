// 本机装配。仅复制 Electron 发布运行时与本次构建，不复制任何用户库和宿主配置。
const fs = require('node:fs'),
  path = require('node:path')
const runtime = process.env.DESK_ELECTRON
if (!runtime || !path.isAbsolute(runtime) || process.arch !== 'x64') throw Error('请设置 x64 DESK_ELECTRON 目录')
const root = path.resolve(__dirname, '../..')
const backend = process.env.DESK_CANGYE
if (!backend || !fs.existsSync(path.join(backend, 'Cangye.exe'))) throw Error('请设置 DESK_CANGYE 目录')
const out = path.resolve(__dirname, '../../release/PersonalDesk-' + require('./package.json').version + '-win-x64')
if (fs.existsSync(out)) throw Error('目标已存在')
if (fs.readFileSync(path.join(runtime, 'version'), 'utf8').trim() !== '44.11.5')
  throw Error('需要已验证的 Electron 44.11.5')
// 先在同卷临时目录完成装配，避免异常中断后留下不完整的正式目录。
const dist = path.join(__dirname, 'dist')
for (const file of [
  'package.json',
  'index.html',
  'main.cjs',
  'preload.cjs',
  'NOTICES.txt',
  'observe.cjs',
  'desk-mcp.cjs',
  'phone.html',
  'phone.js',
])
  fs.accessSync(path.join(dist, file))
fs.mkdirSync(path.dirname(out), { recursive: true })
const stage = fs.mkdtempSync(path.join(path.dirname(out), '.desk-'))
function copyFiles(source, target) {
  fs.mkdirSync(target, { recursive: true })
  for (const entry of fs.readdirSync(source, { withFileTypes: true })) {
    if (entry.name === 'default_app.asar') continue
    const from = path.join(source, entry.name)
    const to = path.join(target, entry.name)
    if (entry.isDirectory()) copyFiles(from, to)
    else if (entry.isFile()) fs.copyFileSync(from, to, fs.constants.COPYFILE_EXCL)
    else throw Error('运行时包含不支持的链接')
  }
}
copyFiles(runtime, stage)
copyFiles(dist, path.join(stage, 'resources/app'))
copyFiles(backend, path.join(stage, 'resources/Cangye'))
copyFiles(path.join(root, 'docs'), path.join(stage, 'docs'))
for (const file of ['LICENSE','NOTICE.md','README.md','THIRD_PARTY.txt']) fs.copyFileSync(path.join(root,file), path.join(stage, file === 'LICENSE' ? 'LICENSE-AGPL.txt' : file))
fs.renameSync(path.join(stage, 'electron.exe'), path.join(stage, 'PersonalDesk.exe'))
fs.renameSync(stage, out)
console.log(out)
