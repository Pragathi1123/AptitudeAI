
import sqlite3
import hashlib
import secrets
import hmac
import re
from datetime import datetime


# --------------------------------
# DATABASE CONNECTION
# --------------------------------

def get_connection():
    conn = sqlite3.connect("aptitudeai.db")
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# --------------------------------
# CREATE DATABASE TABLES
# --------------------------------

def create_table():
    conn = get_connection()
    cursor = conn.cursor()

    # Users table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL
        )
    """)

    # Existing test history table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS test_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            topic TEXT NOT NULL,
            difficulty TEXT NOT NULL,
            score INTEGER NOT NULL,
            total_questions INTEGER NOT NULL,
            accuracy REAL NOT NULL,
            completed_at TEXT NOT NULL
        )
    """)

    # Backward-compatible migration:
    # Add user_id if the existing table does not have it.
    cursor.execute("PRAGMA table_info(test_history)")
    columns = [column[1] for column in cursor.fetchall()]

    if "user_id" not in columns:
        cursor.execute("""
            ALTER TABLE test_history
            ADD COLUMN user_id INTEGER
        """)

    # Existing generated-question history table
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

    # NEW: Store individual questions and answers for each test attempt
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS test_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            test_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            question_number INTEGER NOT NULL,
            question_text TEXT NOT NULL,
            option_a TEXT NOT NULL,
            option_b TEXT NOT NULL,
            option_c TEXT NOT NULL,
            option_d TEXT NOT NULL,
            selected_answer TEXT NOT NULL,
            correct_answer TEXT NOT NULL,
            explanation TEXT NOT NULL,
            is_correct INTEGER NOT NULL,

            FOREIGN KEY(test_id)
                REFERENCES test_history(id)
                ON DELETE CASCADE,

            FOREIGN KEY(user_id)
                REFERENCES users(id)
                ON DELETE CASCADE,

            UNIQUE(test_id, question_number)
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_test_questions_test_user
        ON test_questions(test_id, user_id)
    """)

    # Existing chatbot conversation table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS chat_conversations (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY(user_id)
                REFERENCES users(id)
                ON DELETE CASCADE
        )
    """)

    # Existing chatbot messages table
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS chat_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            conversation_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,

            FOREIGN KEY(conversation_id)
                REFERENCES chat_conversations(id)
                ON DELETE CASCADE,

            FOREIGN KEY(user_id)
                REFERENCES users(id)
                ON DELETE CASCADE
        )
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_chat_conversations_user
        ON chat_conversations(user_id)
    """)

    cursor.execute("""
        CREATE INDEX IF NOT EXISTS idx_chat_messages_conversation
        ON chat_messages(conversation_id)
    """)

    conn.commit()
    conn.close()


# --------------------------------
# PASSWORD HASHING
# --------------------------------

def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256",
        password.encode(),
        salt.encode(),
        200000
    ).hex()


# --------------------------------
# USER REGISTRATION
# --------------------------------

def register_user(username, password):
    username = username.strip()

    if not username or not password:
        return False, "Username and password cannot be empty."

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
        return True, "Registration successful."

    except sqlite3.IntegrityError:
        return False, "Username already exists."

    finally:
        conn.close()


# --------------------------------
# USER LOGIN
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

    user_id, stored_username, stored_hash, salt = user
    entered_hash = hash_password(password, salt)

    if hmac.compare_digest(entered_hash, stored_hash):
        return {
            "id": user_id,
            "username": stored_username
        }

    return None


# --------------------------------
# NORMALIZE QUESTIONS
# --------------------------------

def normalize_question(question_text):
    return re.sub(
        r"\s+",
        " ",
        question_text.strip().lower()
    )


# --------------------------------
# GET RECENTLY GENERATED QUESTIONS
# --------------------------------

def get_recent_questions(user_id, topic, difficulty, limit=20):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT question_text
        FROM question_history
        WHERE user_id = ?
        AND topic = ?
        AND difficulty = ?
        ORDER BY id DESC
        LIMIT ?
    """, (user_id, topic, difficulty, limit))

    questions = [row[0] for row in cursor.fetchall()]

    conn.close()
    return questions


# --------------------------------
# SAVE GENERATED QUESTION
# --------------------------------

def save_generated_question(user_id, topic, difficulty, question_text):
    normalized = normalize_question(question_text)

    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            INSERT INTO question_history (
                user_id,
                topic,
                difficulty,
                question_text,
                normalized_question,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            user_id,
            topic,
            difficulty,
            question_text,
            normalized,
            datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ))

        conn.commit()
        return True

    except sqlite3.IntegrityError:
        return False

    finally:
        conn.close()


# --------------------------------
# SAVE TEST AND ITS QUESTION DETAILS
# --------------------------------

def save_test_for_user(
    user_id,
    topic,
    difficulty,
    score,
    total,
    questions=None
):
    accuracy = (score / total) * 100 if total > 0 else 0

    completed_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute("""
            INSERT INTO test_history (
                user_id,
                topic,
                difficulty,
                score,
                total_questions,
                accuracy,
                completed_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            user_id,
            topic,
            difficulty,
            score,
            total,
            accuracy,
            completed_at
        ))

        # Get the ID of this particular test attempt
        test_id = cursor.lastrowid

        # Save each answered question for later review
        if questions:
            for index, question in enumerate(questions, start=1):

                options = question["options"]

                cursor.execute("""
                    INSERT INTO test_questions (
                        test_id,
                        user_id,
                        question_number,
                        question_text,
                        option_a,
                        option_b,
                        option_c,
                        option_d,
                        selected_answer,
                        correct_answer,
                        explanation,
                        is_correct
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """, (
                    test_id,
                    user_id,
                    question.get("question_number", index),
                    question["question_text"],
                    options["A"],
                    options["B"],
                    options["C"],
                    options["D"],
                    question["selected_answer"],
                    question["correct_answer"],
                    question["explanation"],
                    1 if question["is_correct"] else 0
                ))

        conn.commit()
        return test_id

    except Exception:
        conn.rollback()
        raise

    finally:
        conn.close()


# --------------------------------
# GET EXISTING TEST HISTORY
# (Original format preserved)
# --------------------------------

def get_history_for_user(user_id):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT
            topic,
            difficulty,
            score,
            total_questions,
            accuracy,
            completed_at
        FROM test_history
        WHERE user_id = ?
        ORDER BY id DESC
    """, (user_id,))

    history = cursor.fetchall()

    conn.close()
    return history


# --------------------------------
# NEW: GET TEST HISTORY WITH IDS
# --------------------------------

def get_test_history_with_ids(user_id):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT
            id,
            topic,
            difficulty,
            score,
            total_questions,
            accuracy,
            completed_at
        FROM test_history
        WHERE user_id = ?
        ORDER BY id DESC
    """, (user_id,))

    history = cursor.fetchall()

    conn.close()
    return history


# --------------------------------
# NEW: GET QUESTIONS FOR TEST REVIEW
# --------------------------------

def get_test_questions(test_id, user_id):
    conn = get_connection()
    cursor = conn.cursor()

    # Confirm that this test belongs to the logged-in user
    cursor.execute("""
        SELECT id
        FROM test_history
        WHERE id = ?
        AND user_id = ?
    """, (test_id, user_id))

    test = cursor.fetchone()

    if test is None:
        conn.close()
        return []

    cursor.execute("""
        SELECT
            question_number,
            question_text,
            option_a,
            option_b,
            option_c,
            option_d,
            selected_answer,
            correct_answer,
            explanation,
            is_correct
        FROM test_questions
        WHERE test_id = ?
        AND user_id = ?
        ORDER BY question_number ASC
    """, (test_id, user_id))

    questions = cursor.fetchall()

    conn.close()
    return questions


# --------------------------------
# CREATE CHAT CONVERSATION
# --------------------------------

def create_chat_conversation(user_id, title):
    conn = get_connection()
    cursor = conn.cursor()

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cursor.execute("""
        INSERT INTO chat_conversations (
            user_id,
            title,
            created_at,
            updated_at
        )
        VALUES (?, ?, ?, ?)
    """, (user_id, title, now, now))

    conversation_id = cursor.lastrowid

    conn.commit()
    conn.close()

    return conversation_id


# --------------------------------
# GET CHAT CONVERSATIONS
# --------------------------------

def get_chat_conversations(user_id):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT id, title, created_at, updated_at
        FROM chat_conversations
        WHERE user_id = ?
        ORDER BY updated_at DESC
    """, (user_id,))

    conversations = cursor.fetchall()

    conn.close()
    return conversations


# --------------------------------
# SAVE CHAT MESSAGE
# --------------------------------

def save_chat_message(conversation_id, user_id, role, content):
    if role not in ("user", "assistant"):
        return False

    conn = get_connection()
    cursor = conn.cursor()

    # Check that the conversation belongs to this user
    cursor.execute("""
        SELECT id
        FROM chat_conversations
        WHERE id = ?
        AND user_id = ?
    """, (conversation_id, user_id))

    conversation = cursor.fetchone()

    if conversation is None:
        conn.close()
        return False

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    cursor.execute("""
        INSERT INTO chat_messages (
            conversation_id,
            user_id,
            role,
            content,
            created_at
        )
        VALUES (?, ?, ?, ?, ?)
    """, (conversation_id, user_id, role, content, now))

    cursor.execute("""
        UPDATE chat_conversations
        SET updated_at = ?
        WHERE id = ?
        AND user_id = ?
    """, (now, conversation_id, user_id))

    conn.commit()
    conn.close()

    return True


# --------------------------------
# GET MESSAGES FROM A CONVERSATION
# --------------------------------

def get_chat_messages(conversation_id, user_id):
    conn = get_connection()
    cursor = conn.cursor()

    # Check conversation ownership
    cursor.execute("""
        SELECT id
        FROM chat_conversations
        WHERE id = ?
        AND user_id = ?
    """, (conversation_id, user_id))

    conversation = cursor.fetchone()

    if conversation is None:
        conn.close()
        return []

    cursor.execute("""
        SELECT role, content, created_at
        FROM chat_messages
        WHERE conversation_id = ?
        AND user_id = ?
        ORDER BY id ASC
    """, (conversation_id, user_id))

    messages = cursor.fetchall()

    conn.close()
    return messages


# --------------------------------
# DELETE CHAT CONVERSATION
# --------------------------------

def delete_chat_conversation(conversation_id, user_id):
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        DELETE FROM chat_conversations
        WHERE id = ?
        AND user_id = ?
    """, (conversation_id, user_id))

    deleted = cursor.rowcount > 0

    conn.commit()
    conn.close()

    return deleted


# --------------------------------
# BACKWARD COMPATIBILITY FUNCTIONS
# --------------------------------

def save_test(topic, difficulty, score, total):
    accuracy = (score / total) * 100 if total > 0 else 0

    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        INSERT INTO test_history (
            topic,
            difficulty,
            score,
            total_questions,
            accuracy,
            completed_at
        )
        VALUES (?, ?, ?, ?, ?, ?)
    """, (
        topic,
        difficulty,
        score,
        total,
        accuracy,
        datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    ))

    conn.commit()
    conn.close()


def get_history():
    conn = get_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT
            topic,
            difficulty,
            score,
            total_questions,
            accuracy,
            completed_at
        FROM test_history
        ORDER BY id DESC
    """)

    history = cursor.fetchall()

    conn.close()
    return history
