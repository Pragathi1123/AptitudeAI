
import sqlite3
import hashlib
import secrets
import hmac
import re
from datetime import datetime


# --------------------------------
# 1. DATABASE CONNECTION
# --------------------------------

def get_connection():
    conn = sqlite3.connect("aptitudeai.db")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# --------------------------------
# 2. CREATE DATABASE TABLES
# --------------------------------

def create_table():
    conn = get_connection()
    cursor = conn.cursor()

    # Student accounts
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL
        )
    """)

    # Test history
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS test_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT,
            difficulty TEXT,
            score INTEGER,
            total_questions INTEGER,
            accuracy REAL,
            completed_at TEXT
        )
    """)

    # Add user_id to an existing test_history table if required
    cursor.execute("PRAGMA table_info(test_history)")
    columns = [column[1] for column in cursor.fetchall()]

    if "user_id" not in columns:
        cursor.execute("""
            ALTER TABLE test_history
            ADD COLUMN user_id INTEGER
        """)

    # Question history
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS question_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            topic TEXT NOT NULL,
            difficulty TEXT NOT NULL,
            question_text TEXT NOT NULL,
            normalized_question TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(user_id, topic, difficulty, normalized_question)
        )
    """)

    # Chat conversations
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS chat_conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id)
                ON DELETE CASCADE
        )
    """)

    # Individual chat messages
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (conversation_id)
                REFERENCES chat_conversations(id)
                ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES users(id)
                ON DELETE CASCADE
        )
    """)

    # Indexes for faster chat retrieval
    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_chat_user
        ON chat_conversations(user_id)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_chat_messages
        ON chat_messages(conversation_id)
    """)

    conn.commit()
    conn.close()


# --------------------------------
# 3. PASSWORD HASHING
# --------------------------------

def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        bytes.fromhex(salt),
        200000
    ).hex()


# --------------------------------
# 4. STUDENT REGISTRATION
# --------------------------------

def register_user(username, password):
    username = username.strip()

    if not username or not password:
        return False, "Please enter all details."

    if len(password) < 6:
        return False, "Password must contain at least 6 characters."

    salt = secrets.token_hex(16)
    password_hash = hash_password(password, salt)

    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            INSERT INTO users (username, password_hash, salt)
            VALUES (?, ?, ?)
        """, (username, password_hash, salt))

        conn.commit()
        return True, "Registration successful!"

    except sqlite3.IntegrityError:
        return False, "Username already exists."

    finally:
        conn.close()


# --------------------------------
# 5. STUDENT LOGIN
# --------------------------------

def verify_user(username, password):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, username, password_hash, salt
        FROM users
        WHERE username = ?
    """, (username.strip(),))

    user = cursor.fetchone()
    conn.close()

    if user is None:
        return None

    stored_hash = user[2]
    salt = user[3]
    entered_hash = hash_password(password, salt)

    if hmac.compare_digest(stored_hash, entered_hash):
        return {
            "id": user[0],
            "username": user[1]
        }

    return None


# --------------------------------
# 6. QUESTION HISTORY
# --------------------------------

def normalize_question(question_text):
    """Normalize text to prevent simple case and spacing duplicates."""
    return re.sub(r"\s+", " ", question_text.strip().lower())


def get_recent_questions(user_id, topic, difficulty, limit=20):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT question_text
        FROM question_history
        WHERE user_id = ? AND topic = ? AND difficulty = ?
        ORDER BY id DESC
        LIMIT ?
    """, (user_id, topic, difficulty, limit))

    rows = cursor.fetchall()
    conn.close()

    return [row[0] for row in rows]


def save_generated_question(user_id, topic, difficulty, question_text):
    normalized = normalize_question(question_text)

    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            INSERT INTO question_history
            (user_id, topic, difficulty, question_text,
             normalized_question, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            user_id,
            topic,
            difficulty,
            question_text.strip(),
            normalized,
            datetime.now().strftime("%d-%m-%Y %I:%M %p")
        ))

        conn.commit()
        return True

    except sqlite3.IntegrityError:
        return False

    finally:
        conn.close()


# --------------------------------
# 7. SAVE STUDENT TEST RESULT
# --------------------------------

def save_test_for_user(user_id, topic, difficulty, score, total):
    accuracy = (score / total) * 100 if total else 0

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO test_history
        (user_id, topic, difficulty, score,
         total_questions, accuracy, completed_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (
        user_id,
        topic,
        difficulty,
        score,
        total,
        accuracy,
        datetime.now().strftime("%d-%m-%Y %I:%M %p")
    ))

    conn.commit()
    conn.close()


# --------------------------------
# 8. GET INDIVIDUAL STUDENT HISTORY
# --------------------------------

def get_history_for_user(user_id):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT topic, difficulty, score,
               total_questions, accuracy, completed_at
        FROM test_history
        WHERE user_id = ?
        ORDER BY id DESC
    """, (user_id,))

    records = cursor.fetchall()
    conn.close()

    return records


# --------------------------------
# 9. CREATE A CHAT CONVERSATION
# --------------------------------

def create_chat_conversation(user_id, title):
    conn = get_connection()
    cursor = conn.cursor()

    now = datetime.now().strftime("%d-%m-%Y %I:%M %p")

    cursor.execute("""
        INSERT INTO chat_conversations
        (user_id, title, created_at, updated_at)
        VALUES (?, ?, ?, ?)
    """, (user_id, title, now, now))

    conversation_id = cursor.lastrowid

    conn.commit()
    conn.close()

    return conversation_id


# --------------------------------
# 10. GET STUDENT CONVERSATIONS
# --------------------------------

def get_chat_conversations(user_id):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, title, created_at, updated_at
        FROM chat_conversations
        WHERE user_id = ?
        ORDER BY id DESC
    """, (user_id,))

    conversations = cursor.fetchall()
    conn.close()

    return conversations


# --------------------------------
# 11. SAVE A CHAT MESSAGE
# --------------------------------

def save_chat_message(conversation_id, user_id, role, content):

    if role not in ("user", "assistant"):
        return False

    conn = get_connection()
    cursor = conn.cursor()

    try:
        # Verify that this conversation belongs to the student
        cursor.execute("""
            SELECT id
            FROM chat_conversations
            WHERE id = ? AND user_id = ?
        """, (conversation_id, user_id))

        if cursor.fetchone() is None:
            return False

        now = datetime.now().strftime("%d-%m-%Y %I:%M %p")

        cursor.execute("""
            INSERT INTO chat_messages
            (conversation_id, user_id, role, content, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (conversation_id, user_id, role, content, now))

        cursor.execute("""
            UPDATE chat_conversations
            SET updated_at = ?
            WHERE id = ? AND user_id = ?
        """, (now, conversation_id, user_id))

        conn.commit()
        return True

    finally:
        conn.close()


# --------------------------------
# 12. GET MESSAGES FROM A CONVERSATION
# --------------------------------

def get_chat_messages(conversation_id, user_id):
    conn = get_connection()
    cursor = conn.cursor()

    # Check conversation ownership
    cursor.execute("""
        SELECT id
        FROM chat_conversations
        WHERE id = ? AND user_id = ?
    """, (conversation_id, user_id))

    if cursor.fetchone() is None:
        conn.close()
        return []

    cursor.execute("""
        SELECT role, content, created_at
        FROM chat_messages
        WHERE conversation_id = ? AND user_id = ?
        ORDER BY id ASC
    """, (conversation_id, user_id))

    messages = cursor.fetchall()
    conn.close()

    return messages


# --------------------------------
# 13. DELETE A CHAT CONVERSATION
# --------------------------------

def delete_chat_conversation(conversation_id, user_id):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        DELETE FROM chat_conversations
        WHERE id = ? AND user_id = ?
    """, (conversation_id, user_id))

    deleted = cursor.rowcount > 0

    conn.commit()
    conn.close()

    return deleted


# --------------------------------
# 14. OLD FUNCTIONS (BACKWARD COMPATIBILITY)
# --------------------------------

def save_test(topic, difficulty, score, total):
    accuracy = (score / total) * 100 if total else 0

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO test_history
        (topic, difficulty, score, total_questions,
         accuracy, completed_at)
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        topic,
        difficulty,
        score,
        total,
        accuracy,
        datetime.now().strftime("%d-%m-%Y %I:%M %p")
    ))

    conn.commit()
    conn.close()


def get_history():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT topic, difficulty, score,
               total_questions, accuracy, completed_at
        FROM test_history
        ORDER BY id DESC
    """)

    records = cursor.fetchall()
    conn.close()

    return records
