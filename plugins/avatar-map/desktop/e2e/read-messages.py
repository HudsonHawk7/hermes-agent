import sqlite3
import sys

db = sys.argv[1]
con = sqlite3.connect(db)
rows = con.execute("SELECT role, content, tool_calls, tool_name FROM messages")
for role, content, tool_calls, tool_name in rows:
    print(role or "", tool_name or "", content or "", tool_calls or "")
