"""Print the call player row from an eval ops.db. One JSON object, or null."""
import json
import sqlite3
import sys

db = sqlite3.connect(sys.argv[1], timeout=5)
row = db.execute("SELECT payload FROM state WHERE key = 'player'").fetchone()
print(row[0] if row else "null")
