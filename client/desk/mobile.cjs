// 临时手机入口。默认只用回环地址，显式选中本机私有网卡才启用临时 HTTPS。令牌仅在内存，禁止通过该接口调整权限或执行任意命令。
const http = require('node:http')
const https = require('node:https')
const os = require('node:os')
const { isIPv4 } = require('node:net')
const execute = require('node:util').promisify(require('node:child_process').execFile)
function interfaces() {
  const result = []
  for (const [name, addresses] of Object.entries(os.networkInterfaces()))
    for (const {address, internal} of addresses || [])
      if (!internal && isIPv4(address) && /^(10\.|172\.(1[6-9]|2\d|3[01])\.|192\.168\.)/.test(address))
        result.push({ name, address })
  return result
}
async function certificate(exe, argsFor, address) {
  const {stdout} = await execute(exe, argsFor(['--desk-tls', address]), {
    windowsHide: true, timeout: 20000, maxBuffer: 16384,
  })
  return JSON.parse(stdout)
}
const { randomBytes } = require('node:crypto')
const fs = require('node:fs'),
  path = require('node:path')
const QRCode = require('qrcode')
const { check, DeskError } = require('./policy.ts')
const PORT = 17866
const local = 'http://127.0.0.1:' + PORT
function mobile(store, options = {}) {
  let server,
    session,
    timeout,
    starting = false
  let generation = 0
  const adapters = options.interfaces || interfaces
  const base = options.assets || __dirname
  function stop() {
    generation++
    clearTimeout(timeout)
    session = null
    if (server) {
      server.close()
      server.closeAllConnections()
      server = null
    }
    return { on: false }
  }
  async function status() {
    if (!session || Date.now() >= session.until) return stop()
    const url = session.origin + '/#' + session.key + (session.der ? '.' + session.der : '')
    return {
      on: true,
      write: session.write,
      until: session.until,
      url,
      local: session.origin === local,
      lan: !!session.der,
      qr: await QRCode.toDataURL(url, { width: session.der ? 520 : 300, margin: 4 }),
    }
  }
  async function start(origin, write) {
    check(!session && !starting, '请先关闭现有连接')
    const lan = typeof origin === 'string' && origin.startsWith('lan:') ? origin.slice(4) : ''
    const id = generation
    check(typeof origin === 'string' && origin.length <= 180, '地址不合法')
    check(
      (lan && adapters().some(x => x.address === lan)) || !origin || /^https:\/\/[a-z0-9-]+\.[a-z0-9.-]+\.ts\.net$/.test(origin),
      '请填写受信任的 Tailscale HTTPS 主机名',
    )
    starting = true
    try {
      const tls = lan ? await options.certificate(lan) : null
      check(id === generation, '配对已取消')
      const s = {
        origin: lan ? 'https://' + lan + ':' + PORT : (origin || local),
        der: tls?.der,
        key: randomBytes(32).toString('base64url'),
        until: Date.now() + 8 * 3600 * 1000,
        write: write === true,
      }
      const app = (lan ? https : http).createServer(
        { maxHeaderSize: 8192, requestTimeout: 15000, headersTimeout: 8000,
          ...(lan ? { key: tls.key, cert: tls.cert, minVersion: 'TLSv1.2', handshakeTimeout: 6000 } : {}) },
        async (req, res) => {
          res.setHeader('Cache-Control', 'no-store')
          res.setHeader('X-Content-Type-Options', 'nosniff')
          res.setHeader('Referrer-Policy', 'no-referrer')
          res.setHeader(
            'Content-Security-Policy',
            "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
          )
          const end = (code, data) => {
            res.writeHead(code, { 'Content-Type': 'application/json; charset=utf-8' })
            res.end(JSON.stringify(data))
          }
          try {
            if (req.headers.host !== new URL(s.origin).host && (lan || req.headers.host !== new URL(local).host)) return end(403, {})
            if (!lan && req.method === 'GET' && ['/', '/phone.js'].includes(req.url)) {
              res.writeHead(200, {
                'Content-Type':
                  req.url === '/' ? 'text/html; charset=utf-8' : 'text/javascript; charset=utf-8',
              })
              return res.end(fs.readFileSync(path.join(base, req.url === '/' ? 'phone.html' : 'phone.js')))
            }
            if (
              req.method !== 'POST' ||
              req.url !== '/api' ||
              req.headers.origin !== s.origin ||
              req.headers.authorization !== 'Bearer ' + s.key ||
              req.headers['content-type'] !== 'application/json'
            )
              return end(403, {})
            const parts = []
            let size = 0
            for await (const chunk of req) {
              size += chunk.length
              if (size > 16000) return end(413, {})
              parts.push(chunk)
            }
            if (session !== s || Date.now() >= s.until) return end(403, {})
            const x = JSON.parse(Buffer.concat(parts).toString())
            if (x.action === 'cursor') return end(200, {cursor: store.cursor(), write: s.write})
            if (x.action === 'list')
              return end(200, {
                write: s.write,
                ...store.access('user', 'list', {
                  limit: 100,
                  q: x.q,
                  range: x.range,
                  offset: Number.isSafeInteger(x.offset) && x.offset >= 0 ? x.offset : 0,
                }),
              })
            if (x.action === 'get') {
              check(!x.channel || ['progress','request','decision','handoff'].includes(x.channel), '分组无效')
              check(x.before == null || (Number.isSafeInteger(x.before) && x.before > 0), '游标无效')
              return end(200, store.access('user', 'get', { id: x.id, channel:x.channel, before:x.before, limit: 40 }))
            }
            if (!s.write) return end(403, {})
            check(typeof x.request === 'string' && x.request.length > 0, '请刷新页面')
            if (x.action === 'create')
              return end(200, store.access('mobile', 'create', { title: x.title, description:x.description, priority:x.priority, request: x.request }))
            if (x.action === 'post')
              return end(
                200,
                store.access('mobile', 'post', {
                  id: x.id,
                  channel: x.channel,
                  body: x.body,
                  reply: x.reply,
                  request: x.request,
                }),
              )
            if (x.action === 'update') {
              check(['todo', 'doing', 'done'].includes(x.status), '状态无效')
              return end(
                200,
                store.access('mobile', 'update', {
                  id: x.id,
                  status: x.status,
                  revision: x.revision,
                  request: x.request,
                }),
              )
            }
            end(400, {})
          } catch (e) {
            end(400, { error: e instanceof DeskError ? e.message : '操作未完成' })
          }
        },
      )
      app.maxConnections = 24
      await new Promise((resolve, reject) => {
        app.once('error', reject)
        app.listen(PORT, options.bindAddress || lan || '127.0.0.1', () => {
          app.removeListener('error', reject)
          resolve()
        })
      })
      if (id !== generation) { app.close(); app.closeAllConnections(); throw new DeskError('配对已取消') }
      server = app
      session = s
      timeout = setTimeout(stop, 8 * 3600 * 1000)
      try { return await status() } catch (error) { stop(); throw error }
    } finally {
      starting = false
    }
  }
  return { start, stop, status }
}
module.exports = { mobile, interfaces, certificate }
