import { existsSync, readFileSync, writeFileSync, renameSync, mkdirSync } from 'node:fs'
import { join } from 'node:path'
import { randomUUID } from 'node:crypto'

export const hosts = ['codex', 'opencode', 'dsh', 'dsh-local', 'claude-code', 'claude-desktop', 'trae']
export const scopes = ['read', 'create', 'update', 'board', 'report']
export const observers = ['codex', 'opencode', 'dsh', 'duo']
export const options = ['codexLaunch', 'workspaceWrite', 'showUsage', 'captureTitles', 'intake']
export const channels = ['progress', 'request', 'decision', 'handoff']
export const states = ['running', 'waiting', 'done', 'failed', 'cancelled']
export function check(ok: unknown, reason: string): asserts ok {
  if (!ok) throw new DeskError(reason)
}
export class DeskError extends Error {}
export function policyStore(dir: string) {
  mkdirSync(dir, { recursive: true })
  const path = join(dir, 'access-v1.json')
  function normalize(value: any) {
    const clients = Object.fromEntries(
      hosts.map((host) => [
        host,
        Object.fromEntries(scopes.map((s) => [s, value?.clients?.[host]?.[s] === true])),
      ]),
    )
    const observe = Object.fromEntries(observers.map((host) => [host, value?.observe?.[host] === true]))
    return {
      version: String(value?.version || ''),
      clients,
      observe,
      ...Object.fromEntries(options.map((k) => [k, value?.[k] === true])),
    }
  }
  function read() {
    if (!existsSync(path)) return normalize(null)
    try {
      return normalize(JSON.parse(readFileSync(path, 'utf8')))
    } catch {
      throw new DeskError('权限文件不可用，已暂停访问')
    }
  }
  function save(value: any) {
    check(value.version === read().version, '权限已变更，请刷新')
    const data = normalize({ ...value, version: randomUUID() })
    const tmp = path + '.' + data.version + '.tmp'
    writeFileSync(tmp, JSON.stringify(data, null, 2), { flag: 'wx' })
    renameSync(tmp, path)
    return data
  }
  function allow(host: string, scope: string) {
    const p = read().clients[host]
    check(
      hosts.includes(host) && p?.read && p?.[scope],
      '此客户端没有该权限，请在个人工作台的「连接与权限」调整',
    )
  }
  return { read, save, allow }
}
