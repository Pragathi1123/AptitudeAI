import database
import textwrap
import streamlit as st
import os
import json
import time
from dotenv import load_dotenv
from google import genai
from google.genai import types

# --------------------------------
# 1. GEMINI API CONFIGURATION
# --------------------------------

load_dotenv()

api_key = os.getenv("GEMINI_API_KEY")

if not api_key:
    try:
        api_key = st.secrets["GEMINI_API_KEY"]
    except Exception:
        api_key = None

if not api_key:
    st.error("Gemini API key not found. Check your .env file.")
    st.stop()

client = genai.Client(
    api_key=api_key,
    http_options=types.HttpOptions(timeout=60000)
)

# --------------------------------
# 2. PAGE CONFIGURATION
# --------------------------------

st.set_page_config(
    page_title="AptitudeAI",
    page_icon="🧠",
    layout="wide"
)

DEFAULT_TOTAL_QUESTIONS = 5
SECONDS_PER_QUESTION = 120  # Two minutes per question
database.create_table()

# --------------------------------
# 3. SESSION STATE INITIALIZATION
# --------------------------------

defaults = {
    "score": 0,
    "attempted": 0,
    "question": None,
    "submitted": False,
    "question_id": 0,
    "user_answer": None,
    "test_finished": False,
    "deadline": None,
    "time_up": False,
    "result_saved": False,
    "current_user": None,
    "selected_total_questions": DEFAULT_TOTAL_QUESTIONS,
    "chat_messages": [],
    "active_conversation_id": None,
    "nav_page": "AI Doubt Solver",
    "test_topic": "Quantitative Aptitude",
    "test_difficulty": "Easy",
    "test_review_answers": [],
    "saved_test_id": None,
    "selected_review_test_id": None,
}

for key, value in defaults.items():
    if key not in st.session_state:
        st.session_state[key] = value

# --------------------------------
# 4. GENERATE QUESTION USING GEMINI
# --------------------------------


def generate_question(topic, difficulty, user_id):
    """
    Generate a question that has not already been shown to this student
    for the selected topic and difficulty.
    """

    models = [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3.6-flash"
    ]

    last_error = None
    # One initial generation plus one retry if Gemini returns a duplicate.
    max_unique_attempts = 2

    for generation_attempt in range(max_unique_attempts):

        # A shorter history keeps the prompt small while still discouraging repeats.
        # The database performs the final duplicate check before accepting a question.
        previous_questions = database.get_recent_questions(
            user_id,
            topic,
            difficulty,
            limit=8
        )

        previous_questions_text = (
            json.dumps(previous_questions, ensure_ascii=False)
            if previous_questions
            else "No previous questions."
        )

        prompt = f"""
        Generate exactly one original {difficulty} level multiple-choice
        aptitude question from the topic: {topic}.

        The following questions have ALREADY been shown to this student.
        Do not repeat them, rewrite them with only different numbers,
        or create a question with the same underlying problem structure:
        {previous_questions_text}

        Create a meaningfully different question. Vary the concept,
        wording, context, values, and problem-solving approach.
        If possible, select a subtopic that is different from the recent questions.

        Return ONLY valid JSON in this format:

        {{
            "question": "Question text",
            "options": {{
                "A": "Option A",
                "B": "Option B",
                "C": "Option C",
                "D": "Option D"
            }},
            "correct_option": "A",
            "explanation": "Short step-by-step explanation"
        }}

        Rules:
        - Generate exactly four options.
        - Only one option must be correct.
        - Correct option must be A, B, C or D.
        - Ensure the answer and explanation are mathematically accurate.
        - Do not include markdown or text outside the JSON.
        """

        duplicate_found = False
        response_received = False

        for model in models:
            try:
                print(
                    f"Trying model: {model} "
                    f"(unique question attempt {generation_attempt + 1})"
                )

                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        response_mime_type="application/json"
                    )
                )

                data = json.loads(response.text)

                required_keys = [
                    "question",
                    "options",
                    "correct_option",
                    "explanation"
                ]

                if not all(key in data for key in required_keys):
                    raise ValueError("Incomplete question received.")

                if not isinstance(data["options"], dict) or set(data["options"].keys()) != {"A", "B", "C", "D"}:
                    raise ValueError("Invalid answer options.")

                if data["correct_option"] not in ["A", "B", "C", "D"]:
                    raise ValueError("Invalid correct answer.")

                if not isinstance(data["question"], str) or not data["question"].strip():
                    raise ValueError("Question text is empty.")

                response_received = True

                # Save immediately so the question is remembered even if
                # the student restarts or closes the test.
                saved = database.save_generated_question(
                    user_id,
                    topic,
                    difficulty,
                    data["question"]
                )

                if saved:
                    return data

                print("Gemini returned a previously used question. Retrying...")
                duplicate_found = True
                break

            except Exception as e:
                last_error = e
                error_text = str(e).upper()

                if any(code in error_text for code in [
                    "503",
                    "UNAVAILABLE",
                    "429",
                    "RESOURCE_EXHAUSTED",
                    "504",
                    "DEADLINE_EXCEEDED"
                ]):
                    print(f"{model} is temporarily unavailable.")
                    time.sleep(2)
                    continue

                raise

        if not response_received and not duplicate_found:
            raise Exception(
                "All Gemini models are temporarily unavailable. "
                f"Please try again. Details: {last_error}"
            )

    raise Exception(
        "Gemini generated questions that were already used. "
        "Please try again, or choose another topic or difficulty."
    )


# --------------------------------
# 5. AI DOUBT-SOLVING CHATBOT
# --------------------------------

def generate_tutor_response(user_message, chat_messages):
    """Stream an aptitude tutor response using recent conversation context."""

    models = [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3.6-flash"
    ]

    # Keep only the six most recent messages to reduce prompt size.
    recent_messages = chat_messages[-6:]

    conversation_text = ""
    for message in recent_messages:
        speaker = "Student" if message["role"] == "user" else "AptitudeAI Tutor"
        conversation_text += f"{speaker}: {message['content']}\n"

    prompt = f"""
You are AptitudeAI, a friendly and patient personal aptitude tutor for engineering
students preparing for placement aptitude tests.

Your responsibilities:
- Answer questions about Quantitative Aptitude, Logical Reasoning,
  Verbal Ability, and Data Interpretation.
- Explain solutions in simple language, step by step.
- Show the formula before substituting values when useful.
- Explain why an answer is correct, not just give the final answer.
- Share a shortcut or time-saving trick when relevant.
- Use a small example when it helps the student understand.
- If the student asks a follow-up, use the previous conversation for context.
- If a question is unrelated to aptitude or learning, politely guide the student
  back to aptitude practice.
- Never invent a formula or pretend an uncertain answer is certain.
- Keep the response clear, supportive, and well structured.
- Keep answers concise unless the student asks for more detail.

Recent conversation:
{conversation_text}

Student's latest question:
{user_message}

Now answer the student's latest question as their personal aptitude tutor.
"""

    last_error = None

    for model in models:
        received_content = False
        try:
            print(f"Trying streaming chatbot model: {model}")

            response_stream = client.models.generate_content_stream(
                model=model,
                contents=prompt
            )

            for chunk in response_stream:
                if chunk.text:
                    received_content = True
                    yield chunk.text

            if received_content:
                return

            raise ValueError("The AI tutor returned an empty response.")

        except Exception as e:
            last_error = e

            # Do not switch models after partial text has already been shown.
            if received_content:
                raise

            error_text = str(e).upper()
            if any(code in error_text for code in [
                "503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED",
                "504", "DEADLINE_EXCEEDED"
            ]):
                print(f"{model} is temporarily unavailable for chatbot.")
                time.sleep(2)
                continue

            raise

    raise Exception(
        "All Gemini models are temporarily unavailable. "
        f"Please try again. Details: {last_error}"
    )


# --------------------------------
# 5. RESTART TEST
# --------------------------------

def restart_test():

    st.session_state.score = 0
    st.session_state.attempted = 0
    st.session_state.question = None
    st.session_state.submitted = False
    st.session_state.question_id = 0
    st.session_state.user_answer = None
    st.session_state.test_finished = False
    st.session_state.deadline = None
    st.session_state.time_up = False
    st.session_state.result_saved = False
    st.session_state.test_review_answers = []
    st.session_state.saved_test_id = None


# --------------------------------
# 6. STUDENT LOGIN & REGISTRATION
# --------------------------------

if st.session_state.current_user is None:

    # --------------------------------
    # LOGIN PAGE CUSTOM STYLING
    # --------------------------------

    st.markdown("""
    <style>

        /* Main login page background */
        .stApp {
        background:
            radial-gradient(circle at 10% 20%, #172554 0%, transparent 35%),
            radial-gradient(circle at 90% 80%, #0e3a65 0%, transparent 35%),
            #080f20;
        }

        /* Main branding section */
        .login-brand {
        padding: 65px 25px 35px 25px;
        }

        .login-logo {
        font-size: 48px;
        margin-bottom: 15px;
        }

       .login-brand h1 {
        color: #f8fafc;
        font-size: 48px;
        font-weight: 800;
        letter-spacing: -1.5px;
        margin-bottom: 12px;
        }

        .login-brand h1 span {
        color: #38bdf8;
        }

        .login-tagline {
        color: #94a3b8;
        font-size: 17px;
        line-height: 1.7;
        max-width: 480px;
        }

        /* Feature cards */
        .login-feature {
        background: rgba(30, 41, 59, 0.55);
        border: 1px solid rgba(96, 165, 250, 0.18);
        border-radius: 14px;
        padding: 15px 18px;
        margin-top: 15px;
        color: #e2e8f0;
        font-size: 14px;
        }

       .login-feature span {
        color: #38bdf8;
        font-size: 19px;
        margin-right: 10px;
        }

        /* Login heading */
        .auth-heading {
        text-align: center;
        margin-bottom: 22px;
        }

       .auth-heading h2 {
        color: #f8fafc;
        font-size: 28px;
        font-weight: 750;
        margin-bottom: 8px;
        }

    .auth-heading p {
        color: #94a3b8;
        font-size: 14px;
    }

    /* Login card */
    div[data-testid="stVerticalBlockBorderWrapper"] {
        background: rgba(15, 23, 42, 0.78);
        border: 1px solid rgba(96, 165, 250, 0.20);
        border-radius: 20px;
        padding: 25px;
        box-shadow: 0 15px 50px rgba(0, 0, 0, 0.25);
    }

    /* Input fields */
    div[data-testid="stTextInput"] input {
        background: #111c32;
        color: #f8fafc;
        border: 1px solid #334155;
        border-radius: 10px;
        min-height: 45px;
    }

    div[data-testid="stTextInput"] input:focus {
        border-color: #38bdf8;
        box-shadow: 0 0 0 1px #38bdf8;
    }

    /* Buttons */
    div[data-testid="stFormSubmitButton"] button {
        background: linear-gradient(90deg, #2563eb, #0891b2);
        color: white;
        border: none;
        border-radius: 10px;
        min-height: 45px;
        font-weight: 650;
        transition: 0.2s ease;
    }

    div[data-testid="stFormSubmitButton"] button:hover {
        background: linear-gradient(90deg, #1d4ed8, #0e7490);
        border: none;
        transform: translateY(-2px);
    }

    /* Tabs */
    button[data-baseweb="tab"] {
        color: #94a3b8;
        font-weight: 600;
    }

    button[data-baseweb="tab"][aria-selected="true"] {
        color: #38bdf8;
    }

    /* Labels */
    div[data-testid="stTextInput"] label {
        color: #cbd5e1;
    }

    /* Footer */
    .login-footer {
        text-align: center;
        color: #64748b;
        font-size: 12px;
        padding-top: 22px;
    }

    </style>
    """, unsafe_allow_html=True)

    # --------------------------------
    # TWO-COLUMN LOGIN LAYOUT
    # --------------------------------

    left_col, right_col = st.columns([1.1, 1], gap="large")

  

# --------------------------------
# LEFT SIDE - BRANDING
# --------------------------------

    with left_col:

       st.markdown("""
<div class="login-brand">
    <div class="login-logo">🧠</div>
    <h1>Aptitude<span>AI</span></h1>
    <p class="login-tagline">
        Your journey to smarter preparation starts here.
        Practise smarter, improve faster and achieve your goals
        with your personal AI-powered aptitude assistant.
    </p>
    <div class="login-feature">
        <span>🎯</span>
        AI-generated aptitude questions
    </div>
    <div class="login-feature">
        <span>📊</span>
        Track your performance and progress
    </div>
    <div class="login-feature">
        <span>🤖</span>
        Personal AI doubt-solving assistant
    </div>
    <div class="login-feature">
        <span>📚</span>
        Review your previous test attempts
    </div>
</div>
""", unsafe_allow_html=True)

    # --------------------------------
    # RIGHT SIDE - AUTHENTICATION
    # --------------------------------

    with right_col:

        st.markdown("""
        <div class="auth-heading">
            <h2>Welcome Back!</h2>
            <p>Sign in or create your account to continue.</p>
        </div>
        """, unsafe_allow_html=True)

        login_tab, register_tab = st.tabs([
            "🔐 Student Login",
            "📝 Create Account"
        ])

        # --------------------------------
        # STUDENT LOGIN
        # --------------------------------

        with login_tab:

            st.markdown("#### Sign in to your account")

            with st.form("student_login_form"):

                login_username = st.text_input(
                    "Username",
                    placeholder="Enter your username",
                    key="login_username"
                )

                login_password = st.text_input(
                    "Password",
                    type="password",
                    placeholder="Enter your password",
                    key="login_password"
                )

                login_submit = st.form_submit_button(
                    "Sign In →",
                    use_container_width=True
                )

            if login_submit:

                if not login_username.strip() or not login_password:

                    st.warning(
                        "Please enter both username and password."
                    )

                else:

                    user = database.verify_user(
                        login_username,
                        login_password
                    )

                    if user:

                        st.session_state.current_user = user
                        st.session_state.nav_page = "AI Doubt Solver"
                        st.session_state.chat_messages = []
                        st.session_state.active_conversation_id = None

                        restart_test()

                        st.success("Login successful!")
                        st.rerun()

                    else:

                        st.error("Invalid username or password.")

        # --------------------------------
        # NEW STUDENT REGISTRATION
        # --------------------------------

        with register_tab:

            st.markdown("#### Create your AptitudeAI account")

            with st.form("student_registration_form"):

                register_username = st.text_input(
                    "Choose a username",
                    placeholder="Enter a username",
                    key="register_username"
                )

                register_password = st.text_input(
                    "Create a password",
                    type="password",
                    placeholder="At least 6 characters",
                    key="register_password"
                )

                confirm_password = st.text_input(
                    "Confirm password",
                    type="password",
                    placeholder="Re-enter your password",
                    key="confirm_password"
                )

                register_submit = st.form_submit_button(
                    "Create Account →",
                    use_container_width=True
                )

            if register_submit:

                if not register_username.strip() or not register_password:

                    st.warning(
                        "Please fill in all registration fields."
                    )

                elif register_password != confirm_password:

                    st.error("Passwords do not match.")

                else:

                    success, message = database.register_user(
                        register_username,
                        register_password
                    )

                    if success:

                        st.success(
                            message + " You can now log in."
                        )

                    else:

                        st.error(message)

        st.markdown("""
        <div class="login-footer">
            🔒 Your account and test history remain private.
            <br><br>
            Powered by AptitudeAI
        </div>
        """, unsafe_allow_html=True)

    st.stop()




# --------------------------------
# COUNTDOWN TIMER
# --------------------------------

@st.fragment(run_every="1s")
def show_timer():

    if st.session_state.deadline is None:
        return

    remaining = max(
        0,
        int(st.session_state.deadline - time.time())
    )

    minutes, seconds = divmod(remaining, 60)

    st.metric(
        "⏱️ Time Remaining",
        f"{minutes:02d}:{seconds:02d}"
    )

    if remaining == 0:

        st.session_state.test_finished = True
        st.session_state.time_up = True
        st.session_state.question = None

        st.rerun(scope="app")


# --------------------------------
# LOGGED-IN STUDENT NAVIGATION
# --------------------------------

user_id = st.session_state.current_user["id"]
username = st.session_state.current_user["username"]

# One shared design system for every page in AptitudeAI.
# Keep these colors consistent across navigation, tests, chat and analytics.
st.markdown("""
<style>
    :root {
        --app-bg: #0b1120;
        --sidebar-bg: #111a2b;
        --panel-bg: #172338;
        --panel-bg-soft: #1c2a40;
        --accent: #7895ff;
        --accent-hover: #91a8ff;
        --accent-secondary: #9b8afb;
        --text-main: #f1f5f9;
        --text-muted: #9aa9bf;
        --border: rgba(148, 163, 184, 0.20);
    }

    .stApp, [data-testid="stAppViewContainer"] {
        background: var(--app-bg);
        color: var(--text-main);
    }
    [data-testid="stHeader"] {
        background: rgba(11, 17, 32, 0.92);
    }
    [data-testid="stSidebar"] {
        background: var(--sidebar-bg);
        border-right: 1px solid var(--border);
    }
    [data-testid="stSidebar"] * {
        color: var(--text-main);
    }
    .main-title {
        font-size: 2.1rem;
        font-weight: 750;
        letter-spacing: -0.04em;
        color: var(--text-main);
        margin-bottom: 0.2rem;
    }
    .muted-text, [data-testid="stCaptionContainer"] {
        color: var(--text-muted);
        font-size: 0.98rem;
    }
    .welcome-panel {
        background: linear-gradient(135deg, #172a49 0%, #202342 100%);
        border: 1px solid var(--border);
        border-radius: 18px;
        padding: 1.5rem;
        margin: 1.2rem 0;
        color: var(--text-main);
    }
    .feature-card, [data-testid="stExpander"] {
        background: var(--panel-bg);
        border: 1px solid var(--border);
        border-radius: 14px;
        color: var(--text-main);
    }
    [data-testid="stMetric"] {
        background: var(--panel-bg);
        border: 1px solid var(--border);
        padding: 14px 16px;
        border-radius: 14px;
    }
    div.stButton > button, div[data-testid="stFormSubmitButton"] > button {
        border-radius: 11px;
        border: 1px solid var(--border);
        font-weight: 650;
        transition: all 0.18s ease;
    }
    div.stButton > button[kind="primary"],
    div[data-testid="stFormSubmitButton"] > button[kind="primary"] {
        background: var(--accent);
        border-color: var(--accent);
        color: #0b1120;
    }
    div.stButton > button[kind="primary"]:hover,
    div[data-testid="stFormSubmitButton"] > button[kind="primary"]:hover {
        background: var(--accent-hover);
        border-color: var(--accent-hover);
        color: #0b1120;
    }
    [data-testid="stChatInput"] textarea,
    [data-testid="stTextInput"] input,
    [data-testid="stTextArea"] textarea,
    [data-testid="stNumberInput"] input {
        background: var(--panel-bg);
        color: var(--text-main);
        border-color: var(--border);
        border-radius: 11px;
    }
    [data-testid="stSelectbox"] > div > div {
        background: var(--panel-bg);
        border-color: var(--border);
        border-radius: 11px;
    }
    [data-testid="stChatInput"] {
        border-radius: 16px;
    }
    [data-testid="stProgressBar"] > div > div > div {
        background: var(--accent);
    }
    [data-testid="stRadio"] label, [data-testid="stCheckbox"] label {
        color: var(--text-main);
    }
    [data-testid="stAlert"] {
        border-radius: 12px;
        border: 1px solid var(--border);
    }
    hr {
        border-color: var(--border);
    }
</style>
""", unsafe_allow_html=True)

# Sidebar brand and navigation.
st.sidebar.markdown("# 🧠 AptitudeAI")
st.sidebar.caption("Your personal aptitude learning assistant")
st.sidebar.markdown(f"Welcome, **{username}**")
st.sidebar.divider()

navigation_items = [
    "AI Doubt Solver",
    "Take Aptitude Test",
    "Previous Tests",
    "Performance Analytics",
    "Chat History"
]

if "nav_page" not in st.session_state:
    st.session_state.nav_page = "AI Doubt Solver"

page = st.sidebar.radio(
    "NAVIGATION",
    navigation_items,
    key="nav_page",
    label_visibility="visible"
)

st.sidebar.divider()

# Small account summary in the sidebar.
history_for_sidebar = database.get_history_for_user(user_id)
if history_for_sidebar:
    average_for_sidebar = sum(row[4] for row in history_for_sidebar) / len(history_for_sidebar)
    st.sidebar.metric("Tests completed", len(history_for_sidebar))
    st.sidebar.metric("Average accuracy", f"{average_for_sidebar:.1f}%")
else:
    st.sidebar.caption("Complete a test to start tracking your progress.")

st.sidebar.divider()
if st.sidebar.button("🚪 Logout", use_container_width=True, key="student_logout_button"):
    restart_test()
    st.session_state.chat_messages = []
    st.session_state.active_conversation_id = None
    st.session_state.current_user = None
    st.rerun()

# --------------------------------
# CHAT HELPERS AND UI
# --------------------------------

def load_conversation(conversation_id):
    saved_messages = database.get_chat_messages(conversation_id, user_id)
    st.session_state.active_conversation_id = conversation_id
    st.session_state.chat_messages = [
        {"role": row[0], "content": row[1]} for row in saved_messages
    ]


def render_chat_history_sidebar():
    st.sidebar.markdown("### 💬 Recent chats")
    if st.sidebar.button("＋ New chat", use_container_width=True, key="new_chat_button"):
        st.session_state.active_conversation_id = None
        st.session_state.chat_messages = []
        st.rerun()

    conversations = database.get_chat_conversations(user_id)
    if not conversations:
        st.sidebar.caption("Your saved conversations will appear here.")
        return

    for conversation in conversations[:12]:
        conversation_id, title = conversation[0], conversation[1]
        left, right = st.sidebar.columns([5, 1])
        with left:
            if st.button(
                f"💬 {title}",
                key=f"open_chat_{conversation_id}",
                use_container_width=True
            ):
                load_conversation(conversation_id)
                st.rerun()
        with right:
            if st.button("🗑", key=f"delete_chat_{conversation_id}", help="Delete chat"):
                database.delete_chat_conversation(conversation_id, user_id)
                if st.session_state.active_conversation_id == conversation_id:
                    st.session_state.active_conversation_id = None
                    st.session_state.chat_messages = []
                st.rerun()


def render_chat_interface():
    st.markdown('<div class="main-title">🤖 What would you like to learn today?</div>', unsafe_allow_html=True)
    st.markdown('<p class="muted-text">Ask an aptitude question and get a simple, step-by-step explanation.</p>', unsafe_allow_html=True)

    if not st.session_state.chat_messages:
        st.markdown("""
        <div class="welcome-panel">
            <h3 style="margin-top:0;color:#f8fafc;">Welcome to AptitudeAI 👋</h3>
            <p style="color:#cbd5e1;margin-bottom:0;">I'm your personal aptitude tutor. Ask me about Quantitative Aptitude, Logical Reasoning, Verbal Ability or Data Interpretation.</p>
        </div>
        """, unsafe_allow_html=True)
        st.markdown("#### Try asking")
        suggestion_cols = st.columns(2)
        suggestions = [
            "Explain percentages with an example",
            "Teach me time and work shortcuts",
            "How do I solve profit and loss questions?",
            "Explain number series reasoning"
        ]
        for index, suggestion in enumerate(suggestions):
            with suggestion_cols[index % 2]:
                if st.button(suggestion, key=f"suggestion_{index}", use_container_width=True):
                    st.session_state.pending_chat_prompt = suggestion
                    st.rerun()

    for message in st.session_state.chat_messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])

    typed_message = st.chat_input("Message AptitudeAI...")
    student_message = typed_message or st.session_state.pop("pending_chat_prompt", None)

    if student_message:
        if st.session_state.active_conversation_id is None:
            title = student_message.strip()[:45]
            if len(student_message.strip()) > 45:
                title += "..."
            st.session_state.active_conversation_id = database.create_chat_conversation(user_id, title)

        conversation_id = st.session_state.active_conversation_id
        previous_context = list(st.session_state.chat_messages)
        st.session_state.chat_messages.append({"role": "user", "content": student_message})
        database.save_chat_message(conversation_id, user_id, "user", student_message)

        with st.chat_message("user"):
            st.markdown(student_message)
        with st.chat_message("assistant"):
            with st.spinner("AptitudeAI is thinking..."):
                try:
                    answer = st.write_stream(
                        generate_tutor_response(student_message, previous_context)
                    )
                    st.markdown(answer)
                    st.session_state.chat_messages.append({"role": "assistant", "content": answer})
                    database.save_chat_message(conversation_id, user_id, "assistant", answer)
                except Exception as error:
                    st.error("Sorry, I couldn't generate a response right now. Please try again.")
                    print(f"Chatbot error: {error}")

# --------------------------------
# TEST CONFIGURATION AND TEST PAGE
# --------------------------------


def render_test_page():
    st.markdown('<div class="main-title">📝 Aptitude Practice</div>', unsafe_allow_html=True)
    st.markdown('<p class="muted-text">Configure your test in the sidebar, then begin when you are ready.</p>', unsafe_allow_html=True)

    # Keep test settings in the sidebar as requested.
    st.sidebar.markdown("### ⚙️ Test settings")
    st.sidebar.selectbox(
        "Choose topic",
        ["Quantitative Aptitude", "Logical Reasoning", "Verbal Ability", "Data Interpretation"],
        key="test_topic",
        disabled=st.session_state.question_id > 0 and not st.session_state.test_finished
    )
    st.sidebar.selectbox(
        "Difficulty level",
        ["Easy", "Medium", "Hard"],
        key="test_difficulty",
        disabled=st.session_state.question_id > 0 and not st.session_state.test_finished
    )
    st.sidebar.selectbox(
        "Number of questions",
        [5, 10, 15, 20],
        key="selected_total_questions",
        disabled=st.session_state.question_id > 0 and not st.session_state.test_finished
    )

    topic = st.session_state.test_topic
    difficulty = st.session_state.test_difficulty
    total_questions = int(st.session_state.selected_total_questions)
    test_duration = total_questions * SECONDS_PER_QUESTION

    # If a test has not started, show a welcome panel and start button.
    if st.session_state.question_id == 0 and not st.session_state.test_finished:
        st.markdown("""
        <div class="welcome-panel">
            <h2 style="color:#f8fafc;margin-top:0;">Ready to challenge yourself?</h2>
            <p style="color:#cbd5e1;">Your test is personalized using your selected topic, question count and difficulty.</p>
        </div>
        """, unsafe_allow_html=True)

        c1, c2, c3 = st.columns(3)
        c1.metric("Questions", total_questions)
        c2.metric("Difficulty", difficulty)
        c3.metric("Time limit", f"{total_questions * 2} min")

    if st.session_state.deadline is not None and not st.session_state.test_finished:
        show_timer()

    attempted = st.session_state.attempted
    st.write(f"**Progress: {attempted}/{total_questions} questions completed**")
    st.progress(min(attempted / total_questions, 1.0))

    if st.session_state.question is None and not st.session_state.test_finished:

        button_label = "🚀 Start Test" if st.session_state.question_id == 0 else "Generate Question"

        if st.button(
            button_label,
            type="primary",
            use_container_width=True,
            disabled=attempted >= total_questions
        ):
            try:
                with st.spinner("AptitudeAI is preparing your question..."):
                    question = generate_question(topic, difficulty, user_id)
                    st.session_state.question = question

                    if st.session_state.deadline is None:
                        st.session_state.deadline = time.time() + test_duration

                    st.session_state.question_id += 1

                st.rerun()

            except Exception as error:
                st.error(f"Unable to generate question: {error}")

    if st.session_state.question:

        q = st.session_state.question

        st.divider()
        st.subheader(f"Question {st.session_state.question_id} of {total_questions}")
        st.markdown(f"### {q['question']}")

        if not st.session_state.submitted and not st.session_state.test_finished:

            with st.form(key=f"answer_form_{st.session_state.question_id}"):

                selected_answer = st.radio(
                    "Choose your answer:",
                    ["A", "B", "C", "D"],
                    format_func=lambda option: f"{option}) {q['options'][option]}",
                    index=None
                )

                submit = st.form_submit_button(
                    "Submit Answer",
                    type="primary",
                    use_container_width=True
                )

            if submit:

                if st.session_state.deadline is not None and time.time() >= st.session_state.deadline:

                    st.session_state.test_finished = True
                    st.session_state.time_up = True
                    st.session_state.question = None
                    st.rerun()

                elif selected_answer is None:

                    st.warning("Please select an option first.")

                else:

                    st.session_state.user_answer = selected_answer
                    st.session_state.attempted += 1
                    st.session_state.submitted = True

                    # Save question and selected answer for future review
                    st.session_state.test_review_answers.append({
                        "question_number": st.session_state.question_id,
                        "question_text": q["question"],
                        "options": q["options"],
                        "selected_answer": selected_answer,
                        "correct_answer": q["correct_option"],
                        "explanation": q["explanation"],
                        "is_correct": selected_answer == q["correct_option"]
                    })

                    if selected_answer == q["correct_option"]:
                        st.session_state.score += 1

                    if st.session_state.attempted == total_questions:
                        st.session_state.test_finished = True

                    st.rerun()

        if st.session_state.submitted:

            if st.session_state.user_answer == q["correct_option"]:
                st.success("🎉 Correct answer! Well done!")

            else:
                correct = q["correct_option"]
                st.error(f"Incorrect. Correct answer: {correct}) {q['options'][correct]}")

            st.info(f"**Explanation:** {q['explanation']}")
            st.write(f"Current score: **{st.session_state.score}/{total_questions}**")

            if not st.session_state.test_finished:

                if st.button("➡️ Next Question", type="primary"):

                    try:
                        with st.spinner("Generating your next question..."):

                            st.session_state.question = generate_question(
                                topic,
                                difficulty,
                                user_id
                            )

                            st.session_state.submitted = False
                            st.session_state.user_answer = None
                            st.session_state.question_id += 1

                        st.rerun()

                    except Exception as error:
                        st.error(f"Unable to generate question: {error}")

    # --------------------------------
    # TEST COMPLETION AND DATABASE SAVE
    # --------------------------------

    if st.session_state.test_finished:

        if not st.session_state.result_saved:

            # Save test summary and all answered questions
            test_id = database.save_test_for_user(
                user_id,
                topic,
                difficulty,
                st.session_state.score,
                total_questions,
                st.session_state.test_review_answers
            )

            st.session_state.saved_test_id = test_id
            st.session_state.result_saved = True

        attempted = st.session_state.attempted
        score = st.session_state.score
        incorrect = attempted - score
        accuracy = (score / attempted * 100) if attempted else 0
        completion = attempted / total_questions * 100

        st.divider()
        st.header("🏆 Test Completed!")

        if st.session_state.time_up:
            st.warning("⏰ Time is up! Your test has ended.")

        a, b, c, d = st.columns(4)

        a.metric("Final score", f"{score}/{total_questions}")
        b.metric("Accuracy", f"{accuracy:.0f}%")
        c.metric("Correct", score)
        d.metric("Incorrect", incorrect)

        st.write("Test completion")
        st.progress(completion / 100)

        if accuracy >= 80:
            st.success("Excellent performance! Try a higher difficulty next time.")

        elif accuracy >= 60:
            st.info("Good work! Keep practising to improve your accuracy.")

        else:
            st.warning("Revise the concepts and practise more questions in this topic.")

        if st.button("🔄 Start Another Test", type="primary"):
            restart_test()
            st.rerun()



# --------------------------------
# PREVIOUS TESTS PAGE
# --------------------------------

def render_previous_tests():

    st.markdown(
        '<div class="main-title">📚 Previous Tests</div>',
        unsafe_allow_html=True
    )

    st.markdown(
        '<p class="muted-text">Review your previous aptitude test attempts.</p>',
        unsafe_allow_html=True
    )

    # Get previous tests along with their unique IDs
    history = database.get_test_history_with_ids(user_id)

    if not history:
        st.info(
            "No previous tests yet. Complete your first aptitude test to see it here."
        )
        return

    st.metric("Total tests completed", len(history))

    # Display previous test attempts
    for record in history:

        test_id, topic_name, level, score, total, accuracy, completed_at = record

        with st.expander(
            f"{topic_name}  •  {score}/{total}  •  {accuracy:.0f}%"
        ):

            c1, c2, c3 = st.columns(3)

            c1.metric("Score", f"{score}/{total}")
            c2.metric("Accuracy", f"{accuracy:.1f}%")
            c3.metric("Difficulty", level)

            st.caption(f"Completed: {completed_at}")

            # Review button
            if st.button(
                "📖 Review Test",
                key=f"review_test_{test_id}"
            ):

                st.session_state.selected_review_test_id = test_id
                st.rerun()

    # --------------------------------
    # QUESTION-BY-QUESTION TEST REVIEW
    # --------------------------------

    selected_test_id = st.session_state.selected_review_test_id

    if selected_test_id is not None:

        st.divider()

        st.markdown("## 📝 Test Review")

        # Back button
        if st.button("⬅ Back to Previous Tests"):

            st.session_state.selected_review_test_id = None
            st.rerun()

        # Fetch questions belonging to the selected test
        questions = database.get_test_questions(
            selected_test_id,
            user_id
        )

        if not questions:

            st.info(
                "Question-by-question review is not available "
                "for tests completed before this feature was added."
            )

            return

        st.write(
            f"Total answered questions: {len(questions)}"
        )

        # Display every question and its answers
        for question in questions:

            (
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
            ) = question

            st.markdown(
                f"### Question {question_number}"
            )

            st.write(question_text)

            options = {
                "A": option_a,
                "B": option_b,
                "C": option_c,
                "D": option_d
            }

            # Display all four options
            for option_key, option_text in options.items():

                # Student selected the correct answer
                if (
                    option_key == selected_answer
                    and option_key == correct_answer
                ):

                    st.success(
                        f"**{option_key}. {option_text}** "
                        "— Your answer ✓ | Correct answer ✓"
                    )

                # Student selected the wrong answer
                elif option_key == selected_answer:

                    st.error(
                        f"**{option_key}. {option_text}** "
                        "— Your answer ✗"
                    )

                # Display the actual correct answer
                elif option_key == correct_answer:

                    st.success(
                        f"**{option_key}. {option_text}** "
                        "— Correct answer ✓"
                    )

                else:

                    st.write(
                        f"{option_key}. {option_text}"
                    )

            # Display result
            if is_correct:
                st.success("Result: Correct")
            else:
                st.error("Result: Incorrect")

            # Display explanation
            st.info(
                f"**Explanation:** {explanation}"
            )

            st.divider()

# --------------------------------
# ANALYTICS PAGE
# --------------------------------

def render_analytics():
    st.markdown('<div class="main-title">📈 Performance Analytics</div>', unsafe_allow_html=True)
    st.markdown('<p class="muted-text">Understand your progress and find topics to improve.</p>', unsafe_allow_html=True)
    history = database.get_history_for_user(user_id)
    if not history:
        st.info("Complete a few tests to unlock your performance analytics and recommendations.")
        return

    accuracies = [record[4] for record in reversed(history)]
    average_accuracy = sum(accuracies) / len(accuracies)
    best_attempt = max(history, key=lambda row: row[4])
    a, b, c = st.columns(3)
    a.metric("Tests completed", len(history))
    b.metric("Average accuracy", f"{average_accuracy:.1f}%")
    c.metric("Best accuracy", f"{best_attempt[4]:.1f}%")

    st.subheader("Accuracy over time")
    st.line_chart({"Accuracy (%)": accuracies})

    topic_scores = {}
    for record in history:
        topic_scores.setdefault(record[0], []).append(record[4])
    topic_averages = {name: sum(scores) / len(scores) for name, scores in topic_scores.items()}

    st.subheader("Topic-wise performance")
    st.bar_chart(topic_averages)

    weakest_topic = min(topic_averages, key=topic_averages.get)
    strongest_topic = max(topic_averages, key=topic_averages.get)
    left, right = st.columns(2)
    left.markdown(f"<div class='feature-card'><b>🌟 Strongest topic</b><h3>{strongest_topic}</h3><p>{topic_averages[strongest_topic]:.1f}% average accuracy</p></div>", unsafe_allow_html=True)
    right.markdown(f"<div class='feature-card'><b>🎯 Topic to improve</b><h3>{weakest_topic}</h3><p>{topic_averages[weakest_topic]:.1f}% average accuracy</p></div>", unsafe_allow_html=True)

    weakest_score = topic_averages[weakest_topic]
    if weakest_score < 50:
        st.warning(f"Spend more time revising {weakest_topic}. Start with Easy-level practice.")
    elif weakest_score < 80:
        st.info(f"Keep practising {weakest_topic} to improve your accuracy.")
    else:
        st.success(f"Great work! You are performing strongly in {weakest_topic}.")

# --------------------------------
# CHAT HISTORY PAGE
# --------------------------------

def open_history_conversation(conversation_id):
    load_conversation(conversation_id)
    st.session_state.nav_page = "AI Doubt Solver"


def go_to_chat_home():
    st.session_state.nav_page = "AI Doubt Solver"


def render_chat_history_page():
    st.markdown('<div class="main-title">💬 Chat History</div>', unsafe_allow_html=True)
    st.markdown('<p class="muted-text">Open a previous doubt-solving conversation or delete one you no longer need.</p>', unsafe_allow_html=True)
    conversations = database.get_chat_conversations(user_id)
    if not conversations:
        st.info("No saved conversations yet. Start a conversation with the AI Doubt Solver.")
        st.button("Open AI Doubt Solver", type="primary", on_click=go_to_chat_home)
        return

    for conversation in conversations:
        conversation_id, title, created_at, updated_at = conversation
        col1, col2 = st.columns([5, 1])
        with col1:
            st.markdown(f"**{title}**")
            st.caption(f"Last updated: {updated_at}")
        with col2:
            st.button(
                "Open",
                key=f"history_open_{conversation_id}",
                use_container_width=True,
                on_click=open_history_conversation,
                args=(conversation_id,)
            )
        st.divider()

# --------------------------------
# RENDER SELECTED PAGE
# --------------------------------

if page == "AI Doubt Solver":
    render_chat_history_sidebar()
    render_chat_interface()
elif page == "Take Aptitude Test":
    render_test_page()
elif page == "Previous Tests":
    render_previous_tests()
elif page == "Performance Analytics":
    render_analytics()
elif page == "Chat History":
    render_chat_history_page()

st.sidebar.caption("Practice Smart • Think Fast • Succeed with AI")
