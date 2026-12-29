/**
 * 前后端共享的 API 契约。
 *
 * 为什么需要：client 与 host 曾各自定义 Task/TaskRow 两套形状，36 处 API 调用全是内联泛型。
 * 后端改字段时前端不会编译报错，只会在运行时变成 undefined。这里把"HTTP 返回什么"
 * 收敛成单一事实来源，两侧共用。
 *
 * 约定：本文件只放类型与纯常量，不 import 任何运行时依赖（client bundle 会打到浏览器）。
 */

// ---------------------------------------------------------------------------
// 字典
// ---------------------------------------------------------------------------

export interface DictionaryEntry {
  id: string
  kind: string
  code: string
  name: string
  config: Record<string, unknown>
  builtin: number
  active: number
  sortOrder: number
}

// ---------------------------------------------------------------------------
// 任务
// ---------------------------------------------------------------------------

/** 任务在 HTTP 层的形状：与 repo 的 TaskRow 一致，但 allDay 是布尔。 */
export interface PublicTask {
  id: string
  parentId: string | null
  title: string
  description: string
  typeCode: string
  statusCode: string
  priorityCode: string
  aiPolicyCode: string
  dueAt: string | null
  /** 动态有效截止时间（自身为空时继承最近祖先） */
  effectiveDueAt: string | null
  allDay: boolean
  estimatedMinutes: number | null
  source: string
  workspacePath: string | null
  /** 动态有效工作区（自身为空时继承最近祖先） */
  effectiveWorkspacePath: string | null
  archived: number
  extra: Record<string, unknown>
  recurrenceCode: string | null
  recurrenceRule: Record<string, unknown>
  recurrenceMasterId: string | null
  recurrenceLastGenerated: string | null
  createdAt: string
  updatedAt: string
  completedAt: string | null
  cancelledAt: string | null
}

export interface TaskReminderView {
  id: string
  taskId: string
  offsetMinutes: number
  methodCode: string
  firedAt: string | null
}

export interface TaskDetailView {
  task: PublicTask
  children: PublicTask[]
  sessions: Array<Record<string, unknown>>
  reminders: TaskReminderView[]
  events: Array<Record<string, unknown>>
}

export interface TaskSessionView {
  taskId: string
  sessionId: string
  roleCode: string
  workspace: string | null
  note: string | null
  createdAt: string
  lastActivityAt: string | null
}

// ---------------------------------------------------------------------------
// 草稿
// ---------------------------------------------------------------------------

export type DraftKind = 'task' | 'subtask_plan' | 'daily_plan' | 'report' | 'completion' | 'mail'

export interface DraftView {
  id: string
  kindCode: DraftKind | string
  sessionId: string | null
  payload: Record<string, unknown>
  statusCode: string
  /** 非空表示已「暂存」：仍是待确认，但不再自动弹窗 */
  deferredAt: string | null
  /** 累计暂存次数 */
  deferCount: number
  createdAt: string
  updatedAt: string
}

// ---------------------------------------------------------------------------
// 提醒
// ---------------------------------------------------------------------------

export interface ReminderPolicyView {
  enabled: boolean
  immediatePriorities: string[]
  digestPriorities: string[]
  digestAt: string
  quietHours: { start: string; end: string } | null
  quietHoursBypassPriorities: string[]
  hourlyLimit: number
  dailyLimit: number
  catchupWindowHours: number
  catchupMaxItems: number
  breakerCooldownMinutes: number
  channel: 'auto' | 'wechat' | 'browser'
  /** 草稿通知：哪些草稿类型推送到微信（空数组 = 全部不推） */
  draftNotifyKinds: string[]
}

export interface ReminderChannelStatus {
  installed: boolean
  configured: boolean
  botId: string | null
  targetId: string | null
  botLabel: string | null
  circuitOpen: boolean
  circuitUntil: string | null
  queued: number
}

export interface ReminderTargetOption {
  targetId: string
  label: string
  kind: string
}

export interface ReminderBotOption {
  botId: string
  label: string
  targets: ReminderTargetOption[]
}

export interface ReminderOptionsView {
  installed: boolean
  bots: ReminderBotOption[]
}

export interface DueReminderView {
  reminderId: string
  taskId: string
  title: string
  dueAt: string
  offsetMinutes: number
  methodCode: string
}

export interface ReminderQueueEntry {
  id: string
  reminderId: string | null
  rootTaskId: string
  taskId: string
  title: string
  body: string
  priorityCode: string
  dueAt: string | null
  attempts: number
  nextAttemptAt: string
  lastError: string | null
  createdAt: string
}

// ---------------------------------------------------------------------------
// 设置
// ---------------------------------------------------------------------------

export interface WorkbenchSettings {
  defaultWorkspace: string
  autoCreateTypeFolders: boolean
  desktopNotify: boolean
  /** 每天可投入时长（分钟），用于「今日容量」对比；缺省 390（6.5 小时） */
  dailyCapacityMinutes: number
}

// ---------------------------------------------------------------------------
// 技能目录（AI 会话前的 Skill 选择器）
// ---------------------------------------------------------------------------

/** 技能摘要：不含正文（正文由模型侧 skill 工具按需加载）。 */
export interface SkillSummary {
  name: string
  description: string
  whenToUse?: string
  provider: string
  source: string
  userInvocable: boolean
  modelInvocable: boolean
}

/**
 * available=false 表示宿主未注册 skills 服务（或技能发现失败），
 * 此时 skills 为空数组，前端隐藏选择器、保持既有行为。
 */
export interface SkillsResponse { ok: true; available: boolean; skills: SkillSummary[]; error?: string }

// ---------------------------------------------------------------------------
// 响应封装
// ---------------------------------------------------------------------------

/** 所有成功响应都带 ok: true；失败响应形状见 ApiError。 */
export interface ApiError {
  ok?: false
  error: string
}

export interface TasksResponse { ok: true; tasks: PublicTask[]; archivedOnly: boolean }
export interface TaskResponse { ok: true; task: PublicTask; cascade?: boolean }
export type TaskDetailResponse = { ok: true } & TaskDetailView
export interface SettingsResponse { ok: true; settings: WorkbenchSettings }
export interface ReminderPolicyResponse { ok: true; policy: ReminderPolicyView }
export interface ReminderChannelResponse { ok: true; status: ReminderChannelStatus; options: ReminderOptionsView; queue: ReminderQueueEntry[] }
export interface ReminderChannelSaveResponse { ok: true; status: ReminderChannelStatus }
export interface ReminderTestResponse { ok: boolean; reason?: string }
export interface DueRemindersResponse { ok: true; reminders: DueReminderView[] }
export interface DraftResponse { ok: true; draft: DraftView | null; /** 仅无 session_id 的列表查询返回 */ deferredDrafts?: DraftView[] }
export interface DraftsResponse { ok: true; drafts: DraftView[] }
export interface DeletedResponse { ok: true; deleted: boolean }

// ---------------------------------------------------------------------------
// 邮件（v3.1）
// ---------------------------------------------------------------------------

/**
 * 账户卡片：面板与 AI 工具看到的账户形状。
 * 授权码永不出现，只用 hasPassword 表示「已保存」。
 */
export interface MailAccountCard {
  name: string
  /** 内置服务商 id；'' 表示自定义服务器 */
  provider: string
  user: string
  senderName: string
  hasPassword: boolean
  imap: { host: string; port: number; secure: boolean }
  smtp: { host: string; port: number; secure: boolean }
  inboxFolder: string
  isDefault: boolean
}

/**
 * 卡片编辑输入。字符串字段是三态契约：
 * 省略 = 保留已存值；'' = 清除；非空 = 覆盖。
 */
export interface MailAccountInput {
  name: string
  /** 保存前的账户名（重命名用） */
  originalName?: string
  provider?: string
  user?: string
  password?: string
  senderName?: string
  authUser?: string
  imap?: { host?: string; port?: number; secure?: boolean }
  smtp?: { host?: string; port?: number; secure?: boolean }
  inboxFolder?: string
  /** true = 删除该账户 */
  remove?: boolean
}

/** 邮件设置视图。available=false 表示邮件运行时未就绪。 */
export interface MailConfigView {
  available: boolean
  error?: string
  writable: boolean
  /** 乐观并发用的设置版本；保存时原样带回 */
  revision: number
  accounts: MailAccountCard[]
  defaultAccount: string | null
  /** 邮件数据目录：附件与发件暂存的落盘根（默认 <工作台数据目录>/email）。 */
  mailDataDir: string
  /** true = 跟随工作台数据目录（未自定义） */
  mailDataDirIsDefault: boolean
  /** 未自定义时的默认目录，用于面板占位提示 */
  defaultMailDataDir: string
  notifyNewMail: boolean
  /** 可选的服务商 id（内置 8 个） */
  providers: string[]
}

export interface MailFolderView {
  name: string
  path: string
  specialUse: string | null
  subscribed: boolean
}

export interface MailAddressView { name: string; address: string }

export interface MailListItemView {
  uid: number
  subject: string
  from: MailAddressView | null
  /** ISO 8601；未知时 '' */
  date: string
  seen: boolean
  flagged: boolean
  size: number
  hasAttachments: boolean
}

export interface MailAttachmentView {
  filename: string
  contentType: string
  size: number
  part: string
}

export interface MailMessageView {
  account: string
  folder: string
  uid: number
  subject: string
  date: string
  from: MailAddressView[]
  to: MailAddressView[]
  cc: MailAddressView[]
  /** 纯文本正文（HTML 邮件已转文本，超长会截断） */
  text: string
  truncated: boolean
  attachments: MailAttachmentView[]
}

/** 邮件 ↔ 任务关联。uid 只在同一文件夹内稳定，跨会话以 messageId 兜底。 */
export interface MailLinkView {
  id: string
  taskId: string
  account: string
  folder: string
  uid: number
  messageId: string | null
  subject: string
  fromText: string
  sentAt: string | null
  createdAt: string
}

/**
 * 「待发送邮件」草稿的 payload（draft_kind = 'mail'）。
 * AI 只能写这种草稿；用户确认后由工作台真正发出。
 */
export interface MailDraftPayload {
  account: string
  to: string
  cc?: string
  subject: string
  text: string
  attachmentPaths?: string[]
  /** 由某封邮件「回复/转发」而来时记录来源，确认时走 reply 而不是 send */
  reply?: { folder: string; uid: number; mode: 'reply' | 'reply-all' | 'forward' }
  /** 关联的任务（可选，仅记录用） */
  taskId?: string | null
  /** 草稿来源：panel | ai */
  source?: string
}

export interface MailConfigResponse { ok: true; config: MailConfigView }
export interface MailFoldersResponse { ok: true; folders: MailFolderView[] }
export interface MailListResponse { ok: true; messages: MailListItemView[]; count: number; account: string; folder: string }
export interface MailMessageResponse { ok: true; message: MailMessageView }
export interface MailMarkResponse { ok: true; seen: boolean; flagged: boolean; movedTo?: string }
export interface MailSendResponse { ok: true; account: string; messageId: string; accepted: string[]; rejected: string[]; response: string }
export interface MailTestResponse { ok: boolean; account: string; imapHost: string; imapPort: number; ms: number; error?: string }
export interface MailAttachmentResponse { ok: true; path: string; filename: string; size: number; contentType: string }

/** 压缩包内的一项（用于在面板里浏览 zip，不必依赖系统窗口）。 */
export interface MailZipEntryView {
  name: string
  size: number
  compressedSize: number
  isDirectory: boolean
  /** 该条目加密：应用内无法解压，需要用系统程序输密码 */
  encrypted: boolean
}

export interface MailZipEntriesResponse {
  ok: true
  filename: string
  entries: MailZipEntryView[]
  /** 条目过多时只回前若干条 */
  truncated: boolean
  /** 整包是否含加密条目（银行流水类压缩包常见） */
  encrypted: boolean
}

export interface MailExtractedFileView {
  name: string
  path: string
  size: number
}

export interface MailZipExtractResponse {
  ok: true
  dir: string
  files: MailExtractedFileView[]
  /** 未能解出的条目（加密、路径不安全、体积超限等） */
  skipped: string[]
}

export interface MailLinksResponse { ok: true; links: MailLinkView[] }
export interface MailUnreadAccountView { account: string; inbox: number }
export interface MailUnreadResponse { ok: true; accounts: MailUnreadAccountView[]; total: number; notifyNewMail: boolean }
export interface MailTaskDraftResponse { ok: true; draft: DraftView }
