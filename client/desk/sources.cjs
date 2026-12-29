// 只获取公开订阅的标题、时间、摘要与链接，不下载附件，不使用浏览器 Cookie。
const { XMLParser } = require('fast-xml-parser')
const fs = require('node:fs'),
  path = require('node:path')
const { randomUUID } = require('node:crypto')
const { gzipSync, gunzipSync } = require('node:zlib')
const { check } = require('./policy.ts')
const defaults = [
  ['工作台', 'Dimo', 'https://github.com/DimoADE/Dimo/releases.atom'],
  ['工作台', 'CC Switch', 'https://github.com/farion1231/cc-switch/releases.atom'],
  ['工作台', 'PiDeck', 'https://github.com/ayuayue/PiDeck/releases.atom'],
  ['工作台', 'Codeg', 'https://github.com/spacering-net/codeg/releases.atom'],
  ['工作台', 'DSH Go', 'https://github.com/ccch1mneyyy/dsh-Go/releases.atom'],
  ['智能体', 'DeepSeek Harness', 'https://github.com/deepseek-ai/deepseek-harness/releases.atom'],
  ['智能体', 'OpenCode', 'https://github.com/anomalyco/opencode/releases.atom'],
  ['智能体', 'Codex', 'https://github.com/openai/codex/releases.atom'],
  ['移动端', 'HAPI', 'https://github.com/tiann/hapi/releases.atom'],
  ['移动端', 'Happier', 'https://github.com/happier-dev/happier/releases.atom'],
  ['开源社区', 'GitHub Blog', 'https://blog.github.com/feed/'],
  ['开源社区', 'Hugging Face', 'https://huggingface.co/blog/feed.xml'],
  ['开源社区', 'Hacker News', 'https://news.ycombinator.com/rss'],
]
const parser = new XMLParser({
  ignoreAttributes: false,
  processEntities: false,
  parseTagValue: false,
  trimValues: true,
  maxNestedTags: 40,
})
const list = (x) => (x === undefined ? [] : Array.isArray(x) ? x : [x])
// 冷归档只包含公开条目，不携带账号、订阅配置、任务、权限或本机路径。
function publicRow(item) {
  if (!item || !Number.isSafeInteger(item.at) || item.at < 0 || item.at > 8640000000000000) return
  const fields = { topic: 80, source: 140, title: 155, summary: 170, url: 1100 }
  for (const [key, n] of Object.entries(fields)) {
    const v = item[key]
    if (typeof v !== 'string' || v.length > n || (!v.trim() && key !== 'summary') || /[\x00-\x1f]/.test(v))
      return
  }
  try {
    const url = new URL(item.url)
    if (url.protocol !== 'https:' || url.username || url.password) return
    url.hash = ''
    if (url.href.length > 1100) return
    const { topic, source, title, summary, at } = item
    return { topic, source, title, summary, at, url: url.href }
  } catch {}
}
function archiveRows(rows) {
  const items = new Map()
  for (const item of rows.slice(0, 350)) {
    const v = publicRow(item)
    if (v && !items.has(v.url)) items.set(v.url, v)
  }
  return Array.from(items.values())
}
function pack(rows, dir) {
  const items = archiveRows(rows)
  check(items.length && items.length === rows.length, '条目异常，未写出。请刷新订阅后重试')
  const name =
    '公开订阅-' + new Date().toISOString().slice(0, 10) + '-' + randomUUID().slice(0, 8) + '.json.gz'
  const bytes = gzipSync(JSON.stringify({ format: 'desk-public-v1', items }))
  const file = path.join(dir, name)
  fs.writeFileSync(file, bytes, { flag: 'wx' })
  check(JSON.stringify(unpack(file).items) === JSON.stringify(items), '未能核对归档')
  return { file, size: bytes.length, count: items.length }
}
function unpack(file) {
  const info = fs.statSync(file)
  check(info.isFile() && info.size <= 2_500_000, '仅支持工作台的公开订阅压缩包')
  let data
  try {
    data = JSON.parse(gunzipSync(fs.readFileSync(file), { maxOutputLength: 3_000_000 }).toString('utf8'))
  } catch {
    check(false, '压缩包损坏或超过大小限制')
  }
  check(
    data?.format === 'desk-public-v1' && Array.isArray(data.items) && data.items.length <= 350,
    '归档格式无效',
  )
  const items = archiveRows(data.items)
  check(items.length, '归档没有可读取的公开链接')
  return { name: path.basename(file), items, skipped: data.items.length - items.length }
}
function clean(x, max = 170) {
  return String(x?.['#text'] ?? (typeof x === 'string' ? x : ''))
    .slice(0, 6000)
    .replaceAll('&lt;', '<')
    .replaceAll('&gt;', '>')
    .replaceAll('&amp;', '&')
    .replaceAll('&quot;', '"')
    .replace(/<[^>]*>/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, max)
}
function parse(xml, [topic, source, url]) {
  check(!/<!DOCTYPE|<!ENTITY/i.test(xml), '不支持含外部声明的订阅')
  const raw = parser.parse(xml)
  const entries = raw.feed?.entry ?? raw.rss?.channel?.item
  check(entries, '没有有效的订阅条目')
  const rows = []
  for (const e of list(entries).slice(0, 25)) {
    const link = list(e.link).find((x) => !x?.['@_rel'] || x['@_rel'] === 'alternate')
    const value = link?.['@_href'] ?? link
    if (typeof value !== 'string' || value.length > 1024) continue
    try {
      const target = new URL(value, url)
      if (target.protocol !== 'https:' || target.username || target.password) continue
      target.hash = ''
      const title = clean(e.title, 155)
      if (!title) continue
      rows.push({
        topic,
        source,
        title,
        url: target.href,
        summary: clean(e.summary || e.description || e.content),
        at: Date.parse(e.updated || e.published || e.pubDate) || Date.now(),
      })
    } catch {}
  }
  check(rows.length, '暂无可用链接')
  return rows
}
async function fetchFeed(source) {
  const r = await fetch(source[2], {
    headers: { Accept: 'application/atom+xml, application/rss+xml, application/xml, text/xml' },
    redirect: 'error',
    credentials: 'omit',
    signal: AbortSignal.timeout(12000),
  })
  check(r.ok, '订阅返回错误')
  const data = []
  let size = 0
  for await (const part of r.body) {
    size += part.length
    check(size <= 2500000, '订阅过大')
    data.push(part)
  }
  return parse(Buffer.concat(data).toString('utf8'), source)
}
function reader(home, fetcher = fetchFeed) {
  const file = path.join(home, 'radar.json')
  let busy = false
  function read() {
    if (!fs.existsSync(file)) return { items: [], sources: defaults, errors: [], at: 0 }
    const data = JSON.parse(fs.readFileSync(file, 'utf8'))
    return { ...data, sources: [...defaults, ...(data.extra || [])] }
  }
  function save(data) {
    const tmp = file + '.' + randomUUID() + '.tmp'
    const { sources, ...value } = data
    fs.writeFileSync(tmp, JSON.stringify(value), { flag: 'wx' })
    fs.renameSync(tmp, file)
    return read()
  }
  function add(key) {
    check(!busy, '正在更新')
    const data = read()
    const name = String(key).trim()
    check(
      (/^[\w-]{1,40}\/[\w.-]{1,90}$/.test(name) && !name.includes('..') && !name.endsWith('/.')) ||
        /^\d{1,18}$/.test(name),
      '请填 GitHub 的 owner/repo 或 B 站 UID',
    )
    const s = name.includes('/')
      ? ['关注项目', name, 'https://github.com/' + name + '/releases.atom']
      : ['B 站', 'UP ' + name, 'https://rsshub.app/bilibili/user/video/' + name]
    check(!data.sources.some((x) => x[2].toLowerCase() === s[2].toLowerCase()), '已经订阅')
    return save({ ...data, extra: [...(data.extra || []), s] })
  }
  function remove(name) {
    check(!busy, '正在更新')
    const d = read()
    return save({ ...d, extra: (d.extra || []).filter((x) => x[1] !== name) })
  }
  async function refresh(names) {
    check(!busy, '正在更新')
    busy = true
    try {
      const data = read()
      const sources = data.sources.filter((x) => names.includes(x[1])).slice(0, 24)
      check(names.length <= 24, '单次最多 24 个订阅，请减少选择')
      check(sources.length, '请选择订阅源')
      const entries = new Map(data.items.map((x) => [x.url, x]))
      const before = entries.size,
        errors = []
      for (let i = 0; i < sources.length; i += 4) {
        await Promise.all(
          sources.slice(i, i + 4).map(async (source) => {
            try {
              for (const item of await fetcher(source)) entries.set(item.url, item)
            } catch {
              errors.push(source[1])
            }
          }),
        )
      }
      const items = [...entries.values()].sort((a, b) => b.at - a.at).slice(0, 350)
      return save({ ...data, items, errors, at: Date.now(), count: entries.size - before })
    } finally {
      busy = false
    }
  }
  return { read, refresh, add, remove }
}
module.exports = { reader, parse, defaults, fetchFeed, pack, unpack }
