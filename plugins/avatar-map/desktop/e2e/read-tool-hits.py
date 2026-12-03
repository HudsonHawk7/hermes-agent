"""Real tool_executor rows from a Hermes state.db. Skill text is not a hit."""
import json
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1], timeout=5)
rows = db.execute(
    "SELECT id, IFNULL(tool_name, ''), IFNULL(content, '') "
    "FROM messages WHERE role = 'tool' AND IFNULL(active, 1) = 1 ORDER BY id"
).fetchall()
out = []
for row_id, name, content in rows:
    payload = None
    ok = None
    try:
        parsed = json.loads(content) if content else None
        if isinstance(parsed, dict):
            payload = parsed
            if "ok" in parsed:
                ok = bool(parsed["ok"])
    except json.JSONDecodeError:
        payload = None
    out.append({"id": row_id, "name": name, "content": content, "ok": ok, "payload": payload})
print(json.dumps(out, ensure_ascii=False))
