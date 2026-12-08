#!/usr/bin/env python3
"""Decision queue gate: at most 3 decisions open at a time, spread across your waking day (07:00-23:00).

The list is a markdown table you can edit by hand (default ~/.speed-ops/decision-queue.md). Status words:
  active ...   sent to you, waiting on your answer (max 3)
  queued [P1|P2|P3] ...   waiting its turn (old "open" rows count as queued P3)
  anything else (done, killed, paused, expired, todo (mine), default...) = closed
Commands
  dq.py ask --item TEXT --default TEXT [--prio P1] [--due "YYYY-MM-DD HH:MM"|"HH:MM"] [--urgent]
            [--msg-file F] [--video F]       add a decision; sent at once if a slot is free, else queued
  dq.py done ID [note]       You answered: closes the row (frees a slot)
  dq.py tick [--force]       run every 30 min (cron / launchd / systemd timer): expire overdue, top up to 3, send
  dq.py list                 active + queued, in send order
Rules: max 3 active; new sends at least 60 min apart (urgent ones skip the gap, never the cap);
an unanswered decision expires after 3 waking hours (or its due time) and its default is taken: for anything
public, paid or irreversible the default is always "don't do it". Nothing is sent 23:00-07:00.
"""
import argparse, datetime as dt, json, os, re, subprocess, sys
from pathlib import Path

HOME = Path.home()
QUEUE = Path(os.environ.get("DQ_QUEUE", HOME / ".speed-ops/decision-queue.md"))
STATE = Path(os.environ.get("DQ_STATE", HOME / ".speed-ops/state.json"))
# DQ_SEND = any command that reads a message on stdin and delivers it to you (Telegram bot, Slack webhook, ntfy, email...).
# With --video FILE "" it should send a file. Unset = print to stdout.
SEND = os.environ.get("DQ_SEND", "")
CAP, GAP_MIN, WAIT_H, DAY_START, DAY_END = 3, 60, 3, 7, 23
now = (dt.datetime.fromisoformat(os.environ["DQ_NOW"]) if os.environ.get("DQ_NOW") else dt.datetime.now()).replace(second=0, microsecond=0)


def load_state():
    try:
        return json.loads(STATE.read_text())
    except Exception:
        return {"last_send": None, "rows": {}, "expired_unreported": []}


def save_state(s):
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(s, indent=1))


def read_rows():
    if not QUEUE.exists():
        QUEUE.parent.mkdir(parents=True, exist_ok=True)
        QUEUE.write_text("| # | asked | decision | default | status |\n|---|---|---|---|---|\n")
    lines = QUEUE.read_text().splitlines()
    rows = []
    for i, ln in enumerate(lines):
        if not ln.startswith("| ") or ln.startswith("| #") or ln.startswith("|---"):
            continue
        cells = ln.strip().strip("|").split("|")
        if len(cells) < 5:
            continue
        rid, asked = cells[0].strip(), cells[1].strip()
        status, default = cells[-1].strip(), cells[-2].strip()
        item = "|".join(cells[2:-2]).strip()
        rows.append(dict(i=i, id=rid, asked=asked, item=item, default=default, status=status))
    return lines, rows


def write_row(lines, r):
    lines[r["i"]] = f"| {r['id']} | {r['asked']} | {r['item']} | {r['default']} | {r['status']} |"


def kind(status):
    s = status.lower()
    if s.startswith("active"):
        return "active"
    if s.startswith("queued") or s.startswith("open"):
        return "queued"
    return "closed"


def prio(r):
    m = re.match(r"queued\s+P([123])", r["status"], re.I)
    return int(m.group(1)) if m else 3


def add_waking(t, hours):
    """t + hours, counting only 07:00-23:00."""
    left = hours * 60
    while left > 0:
        if t.hour >= DAY_END or t.hour < DAY_START:
            t = (t if t.hour < DAY_START else t + dt.timedelta(days=1)).replace(hour=DAY_START, minute=0)
            continue
        end = t.replace(hour=DAY_END, minute=0)
        step = min(left, int((end - t).total_seconds() // 60))
        t += dt.timedelta(minutes=step)
        left -= step
    return t


def parse_due(s):
    if not s:
        return None
    if re.fullmatch(r"\d{1,2}:\d{2}", s):
        h, m = map(int, s.split(":"))
        return now.replace(hour=h, minute=m)
    return dt.datetime.strptime(s, "%Y-%m-%d %H:%M")


def fmt(t):
    return t.strftime("%H:%M") if t.date() == now.date() else t.strftime("%a %H:%M")


def send_text(text):
    if os.environ.get("DQ_DRY") or not SEND:
        print("---- MESSAGE ----\n" + text)
        return True
    p = subprocess.run([SEND], input=text, text=True, capture_output=True)
    print(p.stdout.strip() or p.stderr.strip())
    return p.returncode == 0


def tick(force=False, quiet_ok=False):
    s = load_state()
    lines, rows = read_rows()
    awake = DAY_START <= now.hour < DAY_END
    if s.get("hold_until") and now < dt.datetime.fromisoformat(s["hold_until"]):
        awake = False
    if not awake and not force:
        print("quiet hours: nothing sent")
        return
    # 1. expire overdue active decisions: take the default
    for r in rows:
        if kind(r["status"]) != "active":
            continue
        meta = s["rows"].get(r["id"], {})
        due = dt.datetime.fromisoformat(meta["due"]) if meta.get("due") else None
        if due and now >= due:
            r["status"] = f"no answer by {fmt(due)} → default taken: {r['default'][:120]} ({now:%m-%d %H:%M})"
            write_row(lines, r)
            s["expired_unreported"].append(r["id"])
            with open(STATE.parent / "defaults-todo.md", "a") as f:
                f.write(f"- [ ] #{r['id']} {now:%m-%d %H:%M} default taken: {r['default']} :: {r['item'][:160]}\n")
    active = [r for r in rows if kind(r["status"]) == "active"]
    queued = [r for r in rows if kind(r["status"]) == "queued"]

    def due_of(r):
        d = s["rows"].get(r["id"], {}).get("due_req")
        return dt.datetime.fromisoformat(d) if d else dt.datetime.max

    queued.sort(key=lambda r: (not s["rows"].get(r["id"], {}).get("urgent", False), due_of(r), prio(r), r["i"]))
    room = CAP - len(active)
    last = dt.datetime.fromisoformat(s["last_send"]) if s.get("last_send") else None
    gap_ok = force or last is None or (now - last).total_seconds() >= GAP_MIN * 60
    is_urgent = lambda r: s["rows"].get(r["id"], {}).get("urgent", False)
    urg = [q for q in queued if is_urgent(q)][:max(room, 0)]
    rest = [q for q in queued if not is_urgent(q)]
    room_rest = max(room, 0) - len(urg)
    late = now.hour * 60 + now.minute >= 21 * 60 + 30   # no new non-urgent batch in your last 90 min awake
    pick = urg + (rest[:max(room_rest, 0)] if gap_ok and not late else [])
    if not pick:
        QUEUE.write_text("\n".join(lines) + "\n")
        save_state(s)
        print(f"active {len(active)}/{CAP}, queued {len(queued)}, nothing to send" + ("" if gap_ok else " (gap)"))
        return
    out = [f"📋 Decisions ({len(active) + len(pick)} of {CAP} open)"]
    exp = [r for r in rows if r["id"] in s["expired_unreported"]]
    if exp:
        out.append("No answer, so I took the default on: " + "; ".join(f"#{r['id']} ({r['default'][:60]})" for r in exp))
    payload_sends = []
    for r in pick:
        meta = s["rows"].setdefault(r["id"], {})
        due = parse_due(meta.get("due_req", "")[:16].replace("T", " ")) if meta.get("due_req") else None
        due = due or add_waking(now, WAIT_H)
        meta.update(sent=now.isoformat(), due=due.isoformat())
        r["status"] = f"active (sent {now:%m-%d %H:%M}, reply by {fmt(due)})"
        write_row(lines, r)
        out.append(f"\n{r['id']}. {r['item']}\nDefault: {r['default']} · reply by {fmt(due)}")
        if meta.get("msg_file") or meta.get("video"):
            payload_sends.append(meta)
    left = len(queued) - len(pick)
    out.append(f'\nReply "go {pick[0]["id"]}", "kill {pick[0]["id"]}" or "{pick[0]["id"]}: <note>".'
               + (f" {left} more waiting; they come as you clear these." if left else ""))
    QUEUE.write_text("\n".join(lines) + "\n")
    if send_text("\n".join(out)):
        for m in payload_sends:
            if os.environ.get("DQ_DRY"):
                print("WOULD SEND PAYLOAD", m); continue
            if m.get("video") and Path(m["video"]).exists():
                subprocess.run([SEND, "--video", m["video"], ""])
            if m.get("msg_file") and Path(m["msg_file"]).exists():
                subprocess.run([SEND, m["msg_file"]])
        s["last_send"] = now.isoformat()
        s["expired_unreported"] = []
    save_state(s)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask")
    a.add_argument("--item", required=True)
    a.add_argument("--default", required=True)
    a.add_argument("--prio", default="P2")
    a.add_argument("--due")
    a.add_argument("--urgent", action="store_true")
    a.add_argument("--msg-file")
    a.add_argument("--video")
    d = sub.add_parser("done")
    d.add_argument("id")
    d.add_argument("note", nargs="*")
    t = sub.add_parser("tick")
    t.add_argument("--force", action="store_true")
    sub.add_parser("list")
    o = ap.parse_args()
    s = load_state()
    lines, rows = read_rows()
    if o.cmd == "ask":
        nums = [int(m.group()) for r in rows for m in [re.match(r"\d+", r["id"])] if m]
        rid = str(max(nums, default=0) + 1)
        item = o.item.replace("|", "/").replace("\n", " ")
        lines.append(f"| {rid} | {now:%m-%d} | {item} | {o.default.replace('|', '/')} | queued {o.prio} |")
        QUEUE.write_text("\n".join(lines) + "\n")
        meta = {"urgent": o.urgent}
        if o.due:
            meta["due_req"] = parse_due(o.due).isoformat()
        for k in ("msg_file", "video"):
            v = getattr(o, k)
            if v:
                keep = STATE.parent / f"{rid}-{Path(v).name}"
                keep.parent.mkdir(parents=True, exist_ok=True)
                keep.write_bytes(Path(v).read_bytes()) if k == "msg_file" else None
                meta[k] = str(keep) if k == "msg_file" else str(Path(v).resolve())
        s["rows"][rid] = meta
        save_state(s)
        tick()
        _, rows = read_rows()
        r = next(r for r in rows if r["id"] == rid)
        print(("SENT #" if kind(r["status"]) == "active" else "QUEUED #") + rid)
    elif o.cmd == "done":
        r = next((r for r in rows if r["id"] == o.id), None)
        if not r:
            sys.exit(f"no row {o.id}")
        r["status"] = f"done {now:%m-%d %H:%M}: " + (" ".join(o.note) or "answered")
        write_row(lines, r)
        QUEUE.write_text("\n".join(lines) + "\n")
        print(f"closed #{o.id}")
    elif o.cmd == "tick":
        tick(force=o.force)
    elif o.cmd == "list":
        act = [r for r in rows if kind(r["status"]) == "active"]
        q = [r for r in rows if kind(r["status"]) == "queued"]
        q.sort(key=lambda r: (not s["rows"].get(r["id"], {}).get("urgent", False),
                              s["rows"].get(r["id"], {}).get("due_req", "9999"), prio(r), r["i"]))
        print(f"ACTIVE {len(act)}/{CAP}")
        for r in act:
            print(f"  {r['id']}. {r['item'][:110]}  [{r['status']}]")
        print(f"QUEUED {len(q)}")
        for r in q:
            print(f"  {r['id']}. P{prio(r)} {r['item'][:110]}")


if __name__ == "__main__":
    main()
