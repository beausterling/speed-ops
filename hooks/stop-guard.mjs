#!/usr/bin/env node
// Claude Code Stop hook from speed-ops.
// 1. No silent turns: if a message from you arrived over a messenger channel (Telegram plugin by default)
//    and no reply tool call came after it, block the stop so the assistant answers.
// 2. Goal guard: if ~/.speed-ops/goal.md has a goal (and no "waiting:" line), block the stop until it's done.
// Loop safety: at most MAX_BLOCKS blocks in a row, then it lets the turn end.
// Fail open: any error → exit 0 (never wedge the session).
import fs from 'node:fs';
import path from 'node:path';

const HOME = process.env.HOME;
const DIR = process.env.SPEED_OPS_DIR || path.join(HOME, '.speed-ops');
const GOAL = path.join(DIR, 'goal.md');
fs.mkdirSync(path.join(DIR, 'logs'), { recursive: true });
const STATE = path.join(DIR, 'logs', 'stop-guard.state');
const LOG = path.join(DIR, 'logs', 'stop-guard.log');
const MAX_BLOCKS = 6;
// Change these two if your messenger is not the official Telegram channel plugin.
const REPLY_TOOL = process.env.SPEED_OPS_REPLY_TOOL || 'mcp__plugin_telegram_telegram__reply';
const CHANNEL = process.env.SPEED_OPS_CHANNEL || '<channel source="plugin:telegram:telegram"';

const log = (m) => { try { fs.appendFileSync(LOG, `${new Date().toISOString()} ${m}\n`); } catch {} };

function unanswered(transcript) {
  const lines = fs.readFileSync(transcript, 'utf8').split('\n');
  let pending = null; // last incoming message id with no reply after it
  for (const line of lines) {
    if (!line) continue;
    let r; try { r = JSON.parse(line); } catch { continue; }
    if (r.type === 'queue-operation' && r.operation === 'enqueue' && typeof r.content === 'string' && r.content.startsWith(CHANNEL)) {
      const m = r.content.match(/message_id="(\d+)"/);
      pending = m ? m[1] : '?';
    } else if (r.type === 'user' && typeof r.message?.content === 'string' && r.message.content.startsWith(CHANNEL)) {
      // direct (non-queued) delivery
      const m = r.message.content.match(/message_id="(\d+)"/);
      pending = m ? m[1] : '?';
    } else if (r.type === 'assistant' && Array.isArray(r.message?.content)) {
      if (r.message.content.some((c) => c.type === 'tool_use' && c.name === REPLY_TOOL)) pending = null;
    }
  }
  return pending;
}

function goal() {
  if (!fs.existsSync(GOAL)) return null;
  const t = fs.readFileSync(GOAL, 'utf8').trim();
  if (!t || /^waiting:/im.test(t)) return null;
  return t;
}

try {
  const input = JSON.parse(fs.readFileSync(0, 'utf8') || '{}');
  let st = { n: 0 };
  try { st = JSON.parse(fs.readFileSync(STATE, 'utf8')); } catch {}

  const reasons = [];
  const msg = input.transcript_path ? unanswered(input.transcript_path) : null;
  if (msg) reasons.push(`The user's message ${msg} has no reply yet. They see nothing until you call ${REPLY_TOOL} (load it with ToolSearch "select:${REPLY_TOOL}" if needed). Reply now, then end the turn.`);
  const g = goal();
  if (g) reasons.push(`Open goal in ${GOAL}:\n${g}\nKeep working until it's met, then delete goal.md and tell the user. If you're legitimately blocked (waiting on a background job or on the user), add a line "waiting: <why>" to goal.md.`);

  if (reasons.length && st.n < MAX_BLOCKS) {
    st.n += 1;
    fs.writeFileSync(STATE, JSON.stringify(st));
    log(`block #${st.n}: ${msg ? 'unanswered ' + msg : ''}${g ? ' goal' : ''}`);
    process.stdout.write(JSON.stringify({ decision: 'block', reason: reasons.join('\n\n') }));
  } else {
    if (reasons.length) log(`gave up after ${st.n} blocks (letting the turn end)`);
    if (st.n) fs.writeFileSync(STATE, JSON.stringify({ n: 0 }));
  }
} catch (e) {
  log(`error ${e.message}`);
}
process.exit(0);
