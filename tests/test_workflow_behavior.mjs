#!/usr/bin/env node
// Control-flow behavior of the looped workflows (catchup, inbox-autopilot), run against
// scripted fake agents. Run: node tests/test_workflow_behavior.mjs  (or via
// tests/test_workflow_behavior.py, which finds Node for you).
//
// test_team_workflows.py checks the account wiring statically; this checks what the
// workflows DO: cursor advance, the poison-message cap, and failure isolation.
import { fileURLToPath } from 'node:url'
import { runWorkflow } from './mock-workflow-harness.mjs'

const root = fileURLToPath(new URL('..', import.meta.url))
const wf = (f) => `${root}.claude/workflows/${f}`
const ACCOUNT = { name: 'work', email: 'me@work.example' }

const failures = []
const check = (cond, msg) => { if (!cond) failures.push(msg) }

// The persist agent's prompt lists the exact store.py commands it must run.
const persist = (r, label) => (r.calls.find(c => c.opts.label === label) || { prompt: '' }).prompt

// ---- catchup.js -----------------------------------------------------------------------
// triage returns failcounts as a LIST of {id, count}; drafts are labelled draft:<sender>.
const cMsg = (id, ts) => ({ id, sender: `${id}@x.example`, subject: `s${id}`, summary: 'x', ts: String(ts), needsReply: true })
const catchup = (messages, { failcounts = [], watermark = '', failIds = [] } = {}, args = {}) =>
  runWorkflow(wf('catchup.js'), { args, agentFake: (p, o) => {
    if (o.label === 'triage') return { messages, voiceFacts: 'v', watermark, failcounts, skippedPoisoned: [] }
    if (o.label.startsWith('draft:')) {
      if (failIds.some(id => o.label === `draft:${id}@x.example`)) throw new Error('boom')
      return { id: 'x', gist: 'g' }
    }
    return 'ok'
  } })

{
  const r = await catchup([cMsg('a', 100), cMsg('b', 200), cMsg('c', 300)], { failIds: ['b'] })
  check(r.result.drafted === 2 && r.result.draftsFailed === 1, `catchup: failed draft must not kill siblings (drafted ${r.result.drafted}, failed ${r.result.draftsFailed})`)
  const p = persist(r, 'cursor')
  check(/catchup:watermark --text "100"/.test(p), 'catchup: cursor must stop just before the first failure (100, not 300)')
  check(/--kind failcount --key "catchup:b" --text "1"/.test(p), 'catchup: failed message gets failcount 1 under the catchup: namespace')
}
{
  const r = await catchup([cMsg('b', 200)], { failcounts: [{ id: 'b', count: 2 }], failIds: ['b'] })
  check(r.logs.some(l => /POISONED/.test(l)), 'catchup: third consecutive failure must be logged POISONED')
  check(/--key "catchup:b" --text "3"/.test(persist(r, 'cursor')), 'catchup: failcount persisted as 3')
}
{
  const r = await catchup([cMsg('a', 100), cMsg('c', 300)], { watermark: '50' })
  check(/catchup:watermark --text "300"/.test(persist(r, 'cursor')), 'catchup: all drafts ok -> cursor advances to newest (300)')
}
{
  const r = await catchup([], { watermark: '300' })
  check(!r.calls.some(c => c.opts.label === 'cursor'), 'catchup: nothing new -> no cursor write')
  const r2 = await catchup([cMsg('a', 100)], { watermark: '300' })
  check(!r2.calls.some(c => c.opts.label === 'cursor'), 'catchup: nothing newer than the cursor -> no cursor write')
}
{
  // b failed twice before but drafts fine now: its stale failcount must be forgotten (and a
  // message that never failed must produce no forget).
  const r = await catchup([cMsg('a', 100), cMsg('b', 200)], { failcounts: [{ id: 'b', count: 2 }], watermark: '50' })
  const p = persist(r, 'cursor')
  check(/forget --kind failcount --key "catchup:b"/.test(p), 'catchup: success after earlier failures must forget the stale failcount')
  check(!/forget --kind failcount --key "catchup:a"/.test(p), 'catchup: no forget for a message that never failed')
}
{
  // A failed message must not be forgotten in the same pass it failed again.
  const r = await catchup([cMsg('b', 200)], { failcounts: [{ id: 'b', count: 1 }], failIds: ['b'] })
  check(!/forget /.test(persist(r, 'cursor')), 'catchup: a message that failed again must not be forgotten')
}
{
  const r = await catchup([cMsg('a', 100), cMsg('b', 200)], { failIds: ['b'] }, { account: ACCOUNT })
  const p = persist(r, 'cursor')
  check(p.includes('store.py --account work add --kind cursor'), 'catchup: persisted cursor command must be --account scoped')
  check(r.result.account === 'work', 'catchup: result carries the account')
}

// ---- inbox-autopilot.js ---------------------------------------------------------------
// triage returns failcounts as a MAP {id: count}; only action:'reply' gets a draft; the
// persist agent is labelled 'watermark'.
const aMsg = (id, ts) => ({ id, sender: `${id}@x.example`, subject: `s${id}`, summary: 's', context: 'c', action: 'reply', priority: 'P1-now', needsReply: true, suggestTask: false, ts: String(ts) })
const autopilot = (messages, { failcounts = {}, watermark = '', failIds = [] } = {}, args = {}) =>
  runWorkflow(wf('inbox-autopilot.js'), { args, agentFake: (p, o) => {
    if (o.label === 'triage') return { messages, voiceFacts: 'v', watermark, failcounts, skippedPoisoned: [] }
    if (o.label.startsWith('draft:')) {
      if (failIds.some(id => o.label === `draft:${id}@x.example`)) throw new Error('boom')
      return { id: o.label.slice(6).split('@')[0], gist: 'g' }
    }
    if (o.label === 'tasks') return { tasks: [] }
    return 'ok'
  } })

{
  const r = await autopilot([aMsg('a', 100), aMsg('b', 200), aMsg('c', 300)], { failIds: ['b'] })
  check(r.result.drafted === 2 && r.result.draftsFailed === 1, `autopilot: failed draft must not kill siblings (drafted ${r.result.drafted}, failed ${r.result.draftsFailed})`)
  const p = persist(r, 'watermark')
  check(/autopilot:watermark --text "100"/.test(p), 'autopilot: watermark must stop just before the first failure (100, not 300)')
  check(/--kind failcount --key "autopilot:b" --text "1"/.test(p), 'autopilot: failed message gets failcount 1 under the autopilot: namespace')
}
{
  const r = await autopilot([aMsg('b', 200)], { failcounts: { b: 2 }, failIds: ['b'] })
  check(r.logs.some(l => /poison threshold/.test(l)), 'autopilot: crossing the poison threshold must be logged')
  check(/--key "autopilot:b" --text "3"/.test(persist(r, 'watermark')), 'autopilot: failcount persisted as 3')
}
{
  // b failed before (count 2) but drafts fine this time: its stale failcount must be dropped.
  const r = await autopilot([aMsg('b', 200)], { failcounts: { b: 2 } })
  check(/forget --kind failcount --key "autopilot:b"/.test(persist(r, 'watermark')), 'autopilot: success after earlier failures must forget the stale failcount')
}
{
  const r = await autopilot([aMsg('a', 100), aMsg('c', 300)], { watermark: '50' })
  check(/autopilot:watermark --text "300"/.test(persist(r, 'watermark')), 'autopilot: all drafts ok -> watermark advances to newest (300)')
}
{
  const r = await autopilot([], { watermark: '300' })
  check(r.result.processed === 0 && !r.calls.some(c => c.opts.label === 'watermark'), 'autopilot: quiet inbox -> nothing processed, no watermark write')
  const r2 = await autopilot([aMsg('a', 100)], { watermark: '300' })
  check(!r2.calls.some(c => c.opts.label === 'watermark'), 'autopilot: nothing newer than the watermark -> no persist call')
}
{
  const r = await autopilot([aMsg('a', 100), aMsg('b', 200)], { failIds: ['b'] }, { account: ACCOUNT })
  check(persist(r, 'watermark').includes('store.py --account work add --kind cursor'), 'autopilot: persisted watermark command must be --account scoped')
}

{
  // Namespaces: the triage prompts tell each workflow to ignore the other's keys.
  const c = await catchup([cMsg('a', 100)])
  const a = await autopilot([aMsg('a', 100)])
  const cp = c.calls.find(x => x.opts.label === 'triage').prompt
  const ap = a.calls.find(x => x.opts.label === 'triage').prompt
  check(cp.includes('"catchup:"') && cp.includes('ignore any other key'), 'catchup: triage prompt must restrict failcounts to the catchup: namespace')
  check(ap.includes('"autopilot:"') && ap.includes('ignore any other key'), 'autopilot: triage prompt must restrict failcounts to the autopilot: namespace')
}
if (failures.length) {
  console.log(`FAIL — ${failures.length} problem(s)`)
  for (const f of failures) console.log(`  - ${f}`)
  process.exit(1)
}
console.log('PASS — catchup + autopilot: cursor advance, poison cap, stale-failcount cleanup, failure isolation, account scoping')
