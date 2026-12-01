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
    return sqlite3.connect("aptitudeai.db")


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

    # Store questions already generated for each student.
    # This history is intentionally kept when a test is restarted.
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
# 6. QUESTION HISTORY / DUPLICATE PREVENTION
# --------------------------------

def normalize_question(question_text):
    """Normalize question text so simple case/spacing changes don't bypass checks."""
    return re.sub(r"\\s+", " ", question_text.strip().lower())


def get_recent_questions(user_id, topic, difficulty, limit=20):
    """Return recent questions for this student and selected test settings."""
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
    """
    Save a generated question.
    Returns False if the same normalized question already exists for this student,
    topic and difficulty.
    """
    normalized = normalize_question(question_text)

    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            INSERT INTO question_history
            (user_id, topic, difficulty, question_text, normalized_question, created_at)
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
# 9. OLD FUNCTIONS (BACKWARD COMPATIBILITY)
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
