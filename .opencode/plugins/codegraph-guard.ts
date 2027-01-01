import { Plugin } from "@opencode/plugin"
import fs from "node:fs"
import path from "node:path"

const RULE = `MANDATORY CODEGRAPH RULE (highest priority): to read or search source code (.py, .ts, .tsx, .js, .jsx, .mjs, .cjs, .css, .html, tests included) you must use only the CodeGraph MCP tools codegraph_codegraph_node (with {"file": "path"}) and codegraph_codegraph_explore. Do not use read, glob, grep or shell commands like cat/sed/grep/rg/find/head/tail/awk to read or search code files: they are blocked. The shell remains available for git, tests, lint, build and command output; shell reads are allowed for documentation (.md) and configuration files (.json, .yml, .yaml).`

const READ_COMMAND = /^(?:cat|sed|head|tail|awk|nl|less|more|grep|rg|egrep|fgrep)\b/i
const CODE_EXT = /\.(?:py|ts|tsx|js|jsx|mjs|cjs|css|html|vue|svelte)\b/i
const CODE_PATH =
  /(?:^|[\s'"=])(?:\.\/)?(?:backend\/|frontend\/|\.github\/scripts\/)/i
const WRITE_CAT = /\bcat\s*(?:>|<<)/i
const BLOCK_RESULT =
  "CODEGRAPH ERROR: reading or searching source code through the shell is blocked. " +
  'Use codegraph_codegraph_node with {"file": "<path>"} to read a code file, ' +
  "or codegraph_codegraph_explore to search symbols/flows. " +
  "The shell remains available for git, tests, lint, build and output."

export function isForbiddenShellRead(command: string): boolean {
  for (const segment of command.split(/\s*(?:&&|\|\||;|\|)\s*/)) {
    const s = segment.trim()
    if (!s) continue
    if (!READ_COMMAND.test(s)) continue
    if (WRITE_CAT.test(s)) continue
    if (CODE_EXT.test(s) || CODE_PATH.test(s)) return true
  }
  return false
}

function codegraphEnabled(): boolean {
  const raw = String(process.env.FACTORY_CODEGRAPH_ENABLED ?? "true").trim().toLowerCase()
  return !["0", "false", "no", "off"].includes(raw)
}

export default Plugin.define({
  id: "factory-codegraph-guard",
  async setup(ctx) {
    if (!codegraphEnabled()) return
    await ctx.session.hook("context", (event) => {
      delete event.tools.read
      delete event.tools.glob
      delete event.tools.grep
      event.system.unshift({ type: "text", text: RULE })
    })
    await ctx.shell.hook("create.before", (event) => {
      const cwd = String(event.cwd || "")
      if (cwd && fs.existsSync(path.join(cwd, ".git", "MERGE_HEAD"))) return
      if (isForbiddenShellRead(String(event.command || ""))) {
        event.command = `printf '%s\\n' ${JSON.stringify(BLOCK_RESULT)} >&2; exit 1`
      }
    })
  },
})
