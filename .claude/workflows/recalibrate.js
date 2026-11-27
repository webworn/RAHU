export const meta = {
  name: 'rahu-recalibrate',
  description: 'The correction loop /learn + /label never had: diff what RAHU applied against what the user changed it to, then refine the learned tagging rules. Read-only against Gmail — writes only to local memory.',
  phases: [
    { title: 'Diff', detail: 'applied label vs current label, per message', model: 'haiku' },
    { title: 'Learn', detail: 'refine tagging rules from genuine overrides', model: 'sonnet' },
  ],
}

// ---- Team binding (multi-account) — one account per run. See design §3–4:
// docs/superpowers/specs/2026-11-27-multi-account-teams-design.md. The command passes
// args.account = {name, email}; with no account this workflow runs exactly as before.
// Every agent task opens with the TEAM block, every memory command is --account-scoped
// (store.py refuses unscoped ones in multi-account mode), and logs + the return value are
// tagged. Inlined per workflow (the DSL has no imports); store.py _team_block() is its twin.
const ACCOUNT = (args && args.account) || null
if (ACCOUNT && !(ACCOUNT.name && ACCOUNT.email)) throw new Error('args.account needs {name, email}')
const TEAM = ACCOUNT ? [
  `TEAM ${ACCOUNT.name} — Google account ${ACCOUNT.email}`,
  `- Pass user_google_email="${ACCOUNT.email}" on EVERY mcp__google-workspace__ call.`,
  '- Use ONLY mcp__google-workspace__ tools. Never the claude_ai Gmail / Google_Calendar / Google_Drive tools — they are connected to a different account.',
  `- Every memory call: python3 .claude/memory/store.py --account ${ACCOUNT.name} <cmd> …`,
  '- Never read, label, draft, or write anything in another account.',
].join('\n') + '\n\n' : ''
const MEM = ACCOUNT ? `python3 .claude/memory/store.py --account ${ACCOUNT.name}` : 'python3 .claude/memory/store.py'
const ACC = ACCOUNT ? { account: ACCOUNT.name } : {}
const teamAgent = (prompt, opts) => agent(TEAM + prompt, opts)
const say = (msg) => log(ACCOUNT ? `[${ACCOUNT.name}] ${msg}` : msg)

const WINDOW = (args && args.window) || '7d'

const CORRECTION_SCHEMA = {
  type: 'object',
  properties: {
    id: { type: 'string' },
    subject: { type: 'string' },
    sender: { type: 'string' },
    applied: { type: 'string', description: 'label RAHU applied at the time' },
    current: { type: 'string', description: 'label now on the message, in place of applied' },
  },
  required: ['id', 'applied', 'current'],
}
const DIFF_SCHEMA = {
  type: 'object',
  properties: {
    sampled: { type: 'number' },
    corrections: { type: 'array', items: CORRECTION_SCHEMA },
  },
  required: ['sampled', 'corrections'],
}

const settle = (p) => p.then(v => ({ ok: true, v }), e => ({ ok: false, e: String(e) }))

phase('Diff')
const diffResult = await settle(teamAgent(
  `Find genuine label corrections per the label-corrections skill, over Gmail newer_than:${WINDOW}.
   1. Recall any audit trail: ${MEM} recall --kind audit --k 40
      --max-chars 1800 — each fact (if any exist) records a message id and the label RAHU
      applied to it.
   2. If audit facts exist, for each one fetch that message's CURRENT labels and compare
      against the applied label recorded in the fact.
   3. If no audit facts exist, fall back: search mail in the window carrying the RAHU
      processed marker, sample up to 40 of them, and use whatever context is available
      (the processed marker / thread) to infer what was applied at the time; skip any
      message where that inference isn't reasonably confident rather than guessing.
   4. For each sampled message, keep it as a correction ONLY if the label RAHU applied is
      now gone and/or replaced by a different label from the same group — an extra label
      added alongside the original one is NOT a correction, skip it. Also skip messages
      RAHU never touched and messages whose current labels exactly match what was applied.
   Return {sampled, corrections:[{id, subject, sender, applied, current}]} — sampled is the
   total messages examined, corrections is only the genuine overrides.`,
  { agentType: 'inbox-triage', label: 'diff', phase: 'Diff', schema: DIFF_SCHEMA }
))

if (!diffResult.ok) {
  say(`Diff phase failed: ${diffResult.e}`)
  return { ...ACC, sampled: 0, corrections: [], updated: [], summary: '', error: diffResult.e }
}

const diff = diffResult.v || {}
const sampled = diff.sampled || 0
const corrections = diff.corrections || []
say(`Diff: sampled ${sampled}, found ${corrections.length} genuine correction(s)`)

if (!corrections.length) {
  return { ...ACC, sampled, corrections: [], updated: [], summary: 'No corrections found — current tagging rules held over the window.' }
}

phase('Learn')
const learnResult = await settle(teamAgent(
  `Refine the RAHU tagging rules from these user corrections, per the label-corrections
   skill: ${JSON.stringify(corrections)}
   For each correction, write a correcting 'tagging' fact — upsert onto the SAME key as
   the original rule where you can infer it (usually the "applied" label's rule key, and/or
   the "current" label's rule key), refining the rule rather than logging the one-off
   incident:
   ${MEM} add --kind tagging --key "<label-key>" --text "<refined rule>; note: user moved <sender/subject pattern> mail from <applied> to <current>"
   NEVER invent a label that isn't already in the learned labelmap / live label list —
   skip any correction that would require one. Return {updated:[<keys written>], summary}.`,
  { agentType: 'memory-curator', label: 'learn', phase: 'Learn',
    schema: { type: 'object',
              properties: { updated: { type: 'array', items: { type: 'string' } }, summary: { type: 'string' } },
              required: ['updated'] } }
))

if (!learnResult.ok) {
  say(`Learn phase failed: ${learnResult.e}`)
  return { ...ACC, sampled, corrections, updated: [], summary: '', error: learnResult.e }
}

const learn = learnResult.v || {}
return { ...ACC,
  sampled,
  corrections,
  updated: learn.updated || [],
  summary: learn.summary || '',
}
