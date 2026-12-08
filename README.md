# speed-ops

A small setup that makes an AI coding assistant (Claude Code) work at the speed of "finished", not "first draft", and stop flooding you with questions.

It came from one idea (Alex Hormozi): speed is the one value. Applied to working with an AI assistant, that means:

## The rules

1. **Speed to finished.** The assistant checks its own work (tests, renders, links) before you see it. Your notes should be about taste, not bugs.
2. **Reversible? Decide and tell.** If it can be undone, the assistant just does it and tells you after.
3. **Public, paid or irreversible? Ask ONE question.** Its recommended answer comes first, so you can reply with one word.
4. **Every question has a default and a deadline.** No answer by the deadline means the default is taken. For anything public, paid or irreversible, the default is always "don't do it".
5. **Max 3 questions open at a time,** spread over your day. The rest wait their turn.
6. **One at a time when you sit down to answer.** One question per message, most important first, numbered ("3 of 7") so you can see the end.
7. **Never silent.** A quick "on it" right away, progress on long jobs, a ping when it's done.

## What's in here

| File | What it does |
|---|---|
| `bin/dq.py` | The decision queue. `ask` adds a question (with a default and a deadline), `done` closes it, `tick` (every 30 min) takes defaults on overdue questions and sends the next ones, keeping max 3 open, 60 min apart, never 23:00-07:00. `list` shows what's open. The queue is a plain markdown table you can edit by hand. |
| `hooks/stop-guard.mjs` | A Claude Code **Stop hook** with two jobs. **No silent turns:** if you messaged the assistant over a chat channel and it didn't reply, it can't end its turn. **Goal guard:** if `~/.speed-ops/goal.md` holds a done-condition, it keeps working until it's met (or writes `waiting: <why>` when it's blocked on you or a background job). It fails open and gives up after 6 blocks in a row, so it can never wedge a session. |
| `examples/settings.json` | The hook wiring for `.claude/settings.json`. |
| `examples/CLAUDE.md` | The rules above, written as instructions for the assistant. |
| `examples/send-telegram.sh` | A sample `DQ_SEND` command (any messenger works: Telegram, Slack webhook, ntfy, email). |

## Install (about 10 minutes)

1. Copy `bin/dq.py` and `hooks/stop-guard.mjs` somewhere, e.g. `~/.speed-ops/`. You need Python 3 and Node.
2. Tell `dq.py` how to reach you. Set `DQ_SEND` to any command that reads a message on stdin and sends it to you, e.g. `examples/send-telegram.sh` with your own bot token. If you leave it unset, it just prints.
3. Add the Stop hook to your project's `.claude/settings.json` (see `examples/settings.json`). If your chat channel isn't the official Telegram channel plugin, set `SPEED_OPS_REPLY_TOOL` (the tool the assistant uses to reply) and `SPEED_OPS_CHANNEL` (the text your incoming messages start with).
4. Paste `examples/CLAUDE.md` into your `CLAUDE.md`, so the assistant knows to use `dq.py ask` for every question.
5. Run `dq.py tick` every 30 minutes with cron, launchd or a systemd timer:
   `*/30 * * * * DQ_SEND=~/.speed-ops/send.sh python3 ~/.speed-ops/dq.py tick`

Try it: `python3 dq.py ask --item "Ship the landing page today?" --default "wait until tomorrow"`, then `python3 dq.py list`.

## Notes

- The deadlines count only waking hours (07:00-23:00), so a question asked at 22:30 doesn't expire overnight.
- Defaults that got taken are logged in `defaults-todo.md` next to the state file. Check it now and then: a question that quietly fell to "wait" is still waiting on you.
- License: MIT.
