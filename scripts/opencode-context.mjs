import { execFile } from "node:child_process"
import { promisify } from "node:util"

const execute = promisify(execFile)

// 只修改本次发给模型的上下文。宿主负责持久化原始消息。
export function contextPlugin(python, script, profile) {
  return {
    id: "cangye-context",
    async setup(ctx) {
      await ctx.session.hook("context", async (event) => {
        const message = event.messages.findLast((item) => item.role === "user")
        if (!message || event.messages.at(-1) !== message) return
        const parts = message.content ?? message.parts ?? message.text
        const prompt = typeof parts === "string" ? parts :
          parts?.filter((item) => item.type === "text").map((item) => item.text).join("\n")
        if (!prompt) return
        try {
          const input = { prompt, cwd: ctx.location.directory, session_id: event.sessionID }
          const pending = execute(python, ["-I", "-B", script, profile, "opencode"], {
            timeout: 3000, windowsHide: true, encoding: "utf8",
          })
          pending.child.stdin.on("error", () => {})
          pending.child.stdin.end(JSON.stringify(input))
          const { stdout } = await pending
          if (stdout) event.system.push({ type: "text", text: stdout })
        } catch {
          // 藏页离线或超时不能中断原有对话。
        }
      })
    },
  }
}
