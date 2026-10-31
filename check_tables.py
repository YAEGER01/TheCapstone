import sqlite3
conn = sqlite3.connect('db.sqlite3')
cur = conn.cursor()
cur.execute("SELECT name FROM sqlite_master WHERE type='table'")
for r in cur.fetchall():
    n = r[0]
    if 'DUE' in n or 'DEDUCT' in n or 'AID' in n or 'CONTRIB' in n or 'TRANSACT' in n or 'FUND' in n or 'CLAIM' in n:
        print(n)
conn.close()
