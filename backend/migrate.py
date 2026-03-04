"""
Run this script once to migrate your existing SQLite database
to add the new columns (message_type, meta, conversation_id on adoption_requests).

Usage:
    cd backend
    python migrate.py
"""
import sqlite3, os

DB_PATH = os.path.join(os.path.dirname(__file__), "pawlo.db")

def migrate():
    if not os.path.exists(DB_PATH):
        print("No existing database found — will be created fresh on next server start.")
        return

    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    migrations = [
        ("messages",          "message_type",    "TEXT NOT NULL DEFAULT 'text'"),
        ("messages",          "meta",             "TEXT"),
        ("adoption_requests", "conversation_id",  "INTEGER REFERENCES conversations(id)"),
        ("otp_records",       "purpose",          "TEXT NOT NULL DEFAULT 'register'"),
        # Security: brute-force protection on OTPs
        ("otp_records",       "failed_attempts",  "INTEGER NOT NULL DEFAULT 0"),
    ]

    for table, col, definition in migrations:
        try:
            cur.execute(f"ALTER TABLE {table} ADD COLUMN {col} {definition}")
            print(f" Added {table}.{col}")
        except sqlite3.OperationalError as e:
            if "duplicate column" in str(e):
                print(f"⏭  {table}.{col} already exists — skipping")
            else:
                print(f"❌ {table}.{col}: {e}")

    # Create otp_records table if not exists
    cur.execute("""
        CREATE TABLE IF NOT EXISTS otp_records (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            email      TEXT NOT NULL,
            code       TEXT NOT NULL,
            expires_at DATETIME NOT NULL,
            used       INTEGER NOT NULL DEFAULT 0,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS ix_otp_records_email ON otp_records (email)")
    print(" otp_records table ready")

    conn.commit()
    conn.close()
    # Create push_subscriptions table for PWA notifications
    cur.execute("""
        CREATE TABLE IF NOT EXISTS push_subscriptions (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            endpoint   TEXT NOT NULL,
            p256dh     TEXT NOT NULL,
            auth       TEXT NOT NULL,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        )
    """)
    cur.execute("CREATE INDEX IF NOT EXISTS ix_push_sub_user ON push_subscriptions (user_id)")
    cur.execute("CREATE UNIQUE INDEX IF NOT EXISTS ix_push_sub_endpoint ON push_subscriptions (endpoint)")
    print(" push_subscriptions table ready")

    print("\n Migration complete!")

if __name__ == "__main__":
    migrate()
