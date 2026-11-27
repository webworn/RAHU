#!/usr/bin/env node
// Team-binding checks for every workflow (design §3–4). Run: node tests/test_team_workflows.mjs
//
// With args.account each agent task must open with the TEAM block, scope every memory
// command with --account, and the run must come back tagged with the account. Without
// args.account the workflows must behave exactly as before (no TEAM, no --account).
import { readFileSync, readdirSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { runWorkflow } from './mock-workflow-harness.mjs'

const root = fileURLToPath(new URL('..', import.meta.url))
const wf = (f) => `${root}.claude/workflows/${f}`
const ACCOUNT = { name: 'work', email: 'me@work.example' }
const MSG = { id: 'm1', sender: 'a@x.example', subject: 'Hi', summary: 's', context: 'c',
  action: 'reply', priority: 'P1-now', needsReply: true, suggestTask: true, ts: '1700000000000' }

// Label-keyed fake that drives every branch: a message needing reply + task, a flagged
// draft (Opus pass), a prior failcount (stale-forget), and a correction to learn from.
function makeFake({ failcounts, failDrafts }) {
  return (prompt, opts) => {
    const l = (opts && opts.label) || ''
    if (l.startsWith('triage')) return { messages: [MSG], voiceFacts: 'v', watermark: '', failcounts, skippedPoisoned: [] }
    if (l.startsWith('draft:')) { if (failDrafts) throw new Error('draft boom'); return { id: 'm1', gist: 'g', flagged: true } }
    if (l.startsWith('opus-redraft:')) return { id: 'm1', gist: 'g2' }
    if (l === 'tasks') return { tasks: ['t'] }
    if (l === 'profile-report') return { summary: 's', labelmapOk: true }
    if (l === 'diff') return { sampled: 2, corrections: [{ id: 'm1', applied: 'A', current: 'B' }] }
    if (l === 'learn') return { updated: ['k'], summary: 's' }
    return 'ok'
  }
}

const CASES = [
  ['inbox-autopilot.js', { failcounts: { m1: 1 } }],
  ['inbox-autopilot.js', { failcounts: {}, failDrafts: true }],
  ['catchup.js', { failcounts: [] }],
  ['catchup.js', { failcounts: [], failDrafts: true }],
  ['morning-briefing.js', { failcounts: {} }],
  ['learn-voice.js', { failcounts: {} }],
  ['recalibrate.js', { failcounts: {} }],
]

const failures = []
const check = (cond, msg) => { if (!cond) failures.push(msg) }

for (const [file, fakeOpts] of CASES) {
  const tag = `${file}${fakeOpts.failDrafts ? ' (failing drafts)' : ''}`

  const t = await runWorkflow(wf(file), { agentFake: makeFake(fakeOpts), args: { account: ACCOUNT } })
  check(t.calls.length > 0, `${tag}: no agent calls`)
  for (const [i, c] of t.calls.entries()) {
    check(c.prompt.startsWith('TEAM work — Google account me@work.example\n'), `${tag} call ${i} (${c.opts.label}): missing TEAM header`)
    check(c.prompt.includes('user_google_email="me@work.example"'), `${tag} call ${i}: missing user_google_email`)
    check(!c.prompt.includes('${MEM}'), `${tag} call ${i}: unexpanded \${MEM}`)
    check(!/store\.py(?! --account work\b)/.test(c.prompt), `${tag} call ${i} (${c.opts.label}): unscoped store.py command`)
  }
  check(t.result && t.result.account === 'work', `${tag}: result.account = ${t.result && t.result.account}`)
  for (const m of t.logs) check(m.startsWith('[work] '), `${tag}: untagged log "${m}"`)

  const s = await runWorkflow(wf(file), { agentFake: makeFake(fakeOpts), args: {} })
  for (const [i, c] of s.calls.entries()) {
    check(!c.prompt.startsWith('TEAM '), `${tag} single-mode call ${i}: has TEAM header`)
    check(!c.prompt.includes('--account'), `${tag} single-mode call ${i}: has --account`)
  }
  check(s.result && !('account' in s.result), `${tag} single-mode: result has account`)
  for (const m of s.logs) check(!m.startsWith('['), `${tag} single-mode: tagged log "${m}"`)
}

// A half-specified account must fail loudly, not run with user_google_email="undefined".
for (const file of new Set(CASES.map(c => c[0]))) {
  let threw = false
  try { await runWorkflow(wf(file), { agentFake: makeFake({ failcounts: {} }), args: { account: { name: 'work' } } }) } catch { threw = true }
  check(threw, `${file}: accepted args.account without email`)
}

// Guard matcher (settings.example.json) compiles as JS RegExp and hits only hosted Google tools.
const settings = JSON.parse(readFileSync(`${root}.claude/settings.example.json`, 'utf8'))
const guard = settings.hooks.PreToolUse.find(h => h.hooks.some(x => x.command.includes('account-guard.sh')))
check(guard, 'account-guard hook not registered in settings.example.json')
if (guard) {
  const re = new RegExp(guard.matcher)
  for (const n of ['mcp__claude_ai_Gmail__search_threads', 'mcp__claude_ai_Google_Calendar__list_events', 'mcp__claude_ai_Google_Drive__create_file'])
    check(re.test(n), `guard matcher misses ${n}`)
  for (const n of ['mcp__google-workspace__search_gmail_messages', 'mcp__claude_ai_ClickUp__clickup_search'])
    check(!re.test(n), `guard matcher wrongly hits ${n}`)
}

// Protocol lint (§4.1): no team agent may start or message another agent.
for (const f of readdirSync(`${root}.claude/agents`).filter(f => f.endsWith('.md'))) {
  const tools = (readFileSync(`${root}.claude/agents/${f}`, 'utf8').match(/^tools:(.*)$/m) || [, ''])[1]
  check(!/\b(Agent|SendMessage|Task)\b/.test(tools), `${f} grants an agent-messaging tool: ${tools}`)
}

if (failures.length) {
  console.log(`FAIL — ${failures.length} problem(s)`)
  for (const f of [...new Set(failures)]) console.log(`  - ${f}`)
  process.exit(1)
}
console.log(`PASS — team binding across ${CASES.length} workflow runs, guard matcher, agent lint`)
