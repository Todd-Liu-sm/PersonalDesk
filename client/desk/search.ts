import { searchTerms, taskMatchesSearch } from './vendor/codeg/task-search'
import { taskMatchesTimeRange, TASKS_TIME_RANGES, type TasksTimeRange } from './vendor/codeg/tasks-time-filter'
export { TASKS_TIME_RANGES }

// 界面、MCP 和移动端按完全相同的字段筛选。任务标识永远使用原 UUID，短号只用于检索。
export function taskFilter(query = '', range: TasksTimeRange = 'all', now = Date.now()) {
  const terms = searchTerms(query)
  return (row: any) => {
    const item = {
      id: row.number ?? Number.NaN,
      title: row.title,
      updated_at: row.activityAt ?? row.updatedAt,
      agent_type: row.source === 'manual' ? '工作台 manual' : row.source,
      config: { display_text: [row.description, row.priorityCode, row.id].join('\n') },
    }
    return taskMatchesTimeRange(item, range, now) && taskMatchesSearch(item, terms, null)
  }
}
