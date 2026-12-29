// PersonalDesk 对应 Codeg 检索所需的字段。原始任务编号为 UUID，搜索用首次登记的事件号。
export interface ForgeSourceItem {number: number; title: string; url: string}
export interface ForgeSourceMeta extends ForgeSourceItem {owner_repo: string; items?: ForgeSourceItem[]}
export interface WorkTask {
  id: number
  title: string
  updated_at: string
  config?: {display_text: string}
  agent_type?: string
  source_meta?: ForgeSourceMeta
  work_branch?: string
  base_branch?: string
}
