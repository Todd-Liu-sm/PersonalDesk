/**
 * 邮件↔任务关联（mail_links）。
 *
 * 邮件正文不进 SQLite：列表与正文都实时走 IMAP，这里只记「哪封邮件属于哪个任务」。
 * uid 只在同一文件夹的同一 UIDVALIDITY 内稳定，因此同一 (task, account, folder, uid)
 * 重复关联是幂等更新，message_id 留给 uid 失效时兜底。
 */
import { randomUUID } from 'node:crypto'
import type { DatabaseSync } from 'node:sqlite'
import { nowIso } from './shared.js'
import type { MailLinkView } from '../../shared/contracts.js'

export interface MailLinkInput {
  taskId: string
  account: string
  folder: string
  uid: number
  messageId?: string | null
  subject?: string
  fromText?: string
  sentAt?: string | null
}

export type MailLinkRow = MailLinkView

interface RawMailLinkRow {
  id: string
  task_id: string
  account: string
  folder: string
  uid: number
  message_id: string | null
  subject: string
  from_text: string
  sent_at: string | null
  created_at: string
}

function parseMailLink(row: RawMailLinkRow | undefined): MailLinkRow | undefined {
  if (row === undefined) return undefined
  return {
    id: row.id,
    taskId: row.task_id,
    account: row.account,
    folder: row.folder,
    uid: Number(row.uid),
    messageId: row.message_id,
    subject: row.subject,
    fromText: row.from_text,
    sentAt: row.sent_at,
    createdAt: row.created_at,
  }
}

/** 幂等：同一 (task_id, account, folder, uid) 再关联一次只刷新元数据。 */
export function addMailLink(db: DatabaseSync, input: MailLinkInput, at = nowIso()): MailLinkRow {
  const existing = db
    .prepare('SELECT * FROM mail_links WHERE task_id = ? AND account = ? AND folder = ? AND uid = ?')
    .get(input.taskId, input.account, input.folder, input.uid) as unknown as RawMailLinkRow | undefined
  if (existing !== undefined) {
    db.prepare(
      `UPDATE mail_links
          SET message_id = COALESCE(?, message_id),
              subject    = ?,
              from_text  = ?,
              sent_at    = COALESCE(?, sent_at)
        WHERE id = ?`,
    ).run(
      input.messageId ?? null,
      input.subject ?? existing.subject,
      input.fromText ?? existing.from_text,
      input.sentAt ?? null,
      existing.id,
    )
    return parseMailLink(
      db.prepare('SELECT * FROM mail_links WHERE id = ?').get(existing.id) as unknown as RawMailLinkRow,
    ) as MailLinkRow
  }
  const id = randomUUID()
  db.prepare(
    `INSERT INTO mail_links (id, task_id, account, folder, uid, message_id, subject, from_text, sent_at, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
  ).run(
    id,
    input.taskId,
    input.account,
    input.folder,
    input.uid,
    input.messageId ?? null,
    input.subject ?? '',
    input.fromText ?? '',
    input.sentAt ?? null,
    at,
  )
  return parseMailLink(db.prepare('SELECT * FROM mail_links WHERE id = ?').get(id) as unknown as RawMailLinkRow) as MailLinkRow
}

/** 不传 taskId 时返回全部关联（任务删除时由外键级联清理）。 */
export function listMailLinks(db: DatabaseSync, taskId?: string): MailLinkRow[] {
  const rows = (
    taskId === undefined
      ? db.prepare('SELECT * FROM mail_links ORDER BY created_at DESC').all()
      : db.prepare('SELECT * FROM mail_links WHERE task_id = ? ORDER BY created_at DESC').all(taskId)
  ) as unknown as RawMailLinkRow[]
  return rows.map((row) => parseMailLink(row) as MailLinkRow)
}

export function removeMailLink(db: DatabaseSync, id: string): boolean {
  const result = db.prepare('DELETE FROM mail_links WHERE id = ?').run(id)
  return Number(result.changes) > 0
}

/** 按 (account, folder, uid) 解除关联：面板从邮件侧取消关联时用。 */
export function removeMailLinkByMessage(
  db: DatabaseSync,
  taskId: string,
  account: string,
  folder: string,
  uid: number,
): boolean {
  const result = db
    .prepare('DELETE FROM mail_links WHERE task_id = ? AND account = ? AND folder = ? AND uid = ?')
    .run(taskId, account, folder, uid)
  return Number(result.changes) > 0
}
