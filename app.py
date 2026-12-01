import database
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
    layout="centered"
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
    "chat_messages": []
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
    max_unique_attempts = 3

    for generation_attempt in range(max_unique_attempts):

        previous_questions = database.get_recent_questions(
            user_id,
            topic,
            difficulty,
            limit=20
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
    """
    Generate an aptitude tutor response while keeping recent chat context.
    The conversation is stored in Streamlit session state.
    """

    models = [
        "gemini-3.5-flash-lite",
        "gemini-3.5-flash",
        "gemini-3.6-flash"
    ]

    recent_messages = chat_messages[-12:]

    conversation_text = ""
    for message in recent_messages:
        speaker = "Student" if message["role"] == "user" else "AptitudeAI Tutor"
        conversation_text += f"{speaker}: {message['content']}\\n"

    prompt = f"""
You are AptitudeAI, a friendly and patient personal aptitude tutor for engineering
students preparing for placement aptitude tests.

Your responsibilities:
- Answer questions about Quantitative Aptitude, Logical Reasoning,
  Verbal Ability, and Data Interpretation.
- Explain solutions in simple language, step by step.
- Show the formula before substituting values when a formula is useful.
- Explain why an answer is correct, not just give the final answer.
- Share a shortcut or time-saving trick when relevant.
- Use a small example when it helps the student understand.
- If the student asks a follow-up, use the previous conversation for context.
- If a question is unrelated to aptitude or learning, politely guide the student
  back to aptitude practice.
- Never invent a formula or pretend an uncertain answer is certain.
- Keep the response clear, supportive, and well structured.

Recent conversation:
{conversation_text}

Student's latest question:
{user_message}

Now answer the student's latest question as their personal aptitude tutor.
"""

    last_error = None

    for model in models:
        try:
            print(f"Trying chatbot model: {model}")

            response = client.models.generate_content(
                model=model,
                contents=prompt
            )

            answer = (response.text or "").strip()

            if answer:
                return answer

            raise ValueError("The AI tutor returned an empty response.")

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

# --------------------------------
# 6. STUDENT LOGIN & REGISTRATION
# --------------------------------

if st.session_state.current_user is None:

    st.title("🧠 AptitudeAI")
    st.subheader("Student Login / Registration")
    st.write("Sign in to practise aptitude questions and track your personal progress.")

    login_tab, register_tab = st.tabs(["🔐 Student Login", "📝 New Student Registration"])

    with login_tab:
        with st.form("student_login_form"):
            login_username = st.text_input("Username", key="login_username")
            login_password = st.text_input(
                "Password",
                type="password",
                key="login_password"
            )
            login_submit = st.form_submit_button(
                "Login",
                use_container_width=True
            )

        if login_submit:
            if not login_username.strip() or not login_password:
                st.warning("Please enter both username and password.")
            else:
                user = database.verify_user(login_username, login_password)

                if user:
                    st.session_state.current_user = user
                    st.session_state.chat_messages = []
                    restart_test()
                    st.success("Login successful!")
                    st.rerun()
                else:
                    st.error("Invalid username or password.")

    with register_tab:
        with st.form("student_registration_form"):
            register_username = st.text_input(
                "Choose a username",
                key="register_username"
            )
            register_password = st.text_input(
                "Create a password",
                type="password",
                key="register_password"
            )
            confirm_password = st.text_input(
                "Confirm password",
                type="password",
                key="confirm_password"
            )
            register_submit = st.form_submit_button(
                "Create Account",
                use_container_width=True
            )

        if register_submit:
            if not register_username.strip() or not register_password:
                st.warning("Please fill in all registration fields.")
            elif register_password != confirm_password:
                st.error("Passwords do not match.")
            else:
                success, message = database.register_user(
                    register_username,
                    register_password
                )

                if success:
                    st.success(message + " You can now log in.")
                else:
                    st.error(message)

    st.info("Your test history and performance dashboard will be private to your account.")
    st.stop()


# Logged-in student controls
st.sidebar.title("👤 Student Account")
st.sidebar.write(f"Welcome, **{st.session_state.current_user['username']}**!")

if st.sidebar.button("🚪 Logout", key="student_logout_button"):
    restart_test()
    st.session_state.chat_messages = []
    st.session_state.current_user = None
    st.rerun()


# --------------------------------
# 6. COUNTDOWN TIMER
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
# 7. APPLICATION HEADER
# --------------------------------

st.title("🧠 AptitudeAI")

st.subheader(
    "Smart AI-Powered Aptitude Practice Chatbot"
)

st.write(
    "Practice Smart, Think Fast, Succeed with AI!"
)

st.divider()

# --------------------------------
# AI DOUBT-SOLVING CHATBOT UI
# --------------------------------

st.header("🤖 AI Doubt-Solving Tutor")
st.write(
    "Have an aptitude doubt? Ask AptitudeAI for a simple explanation, "
    "step-by-step solution, formula, or shortcut."
)

chat_col1, chat_col2 = st.columns([5, 1])

with chat_col1:
    st.caption("Your conversation stays available while you remain logged in.")

with chat_col2:
    if st.button("🗑️ Clear Chat", key="clear_chat_button"):
        st.session_state.chat_messages = []
        st.rerun()

# Display earlier messages
for chat_message in st.session_state.chat_messages:
    with st.chat_message(chat_message["role"]):
        st.markdown(chat_message["content"])

# Accept a new student question
student_message = st.chat_input(
    "Ask an aptitude doubt... e.g. Explain percentages step by step"
)

if student_message:
    st.session_state.chat_messages.append({
        "role": "user",
        "content": student_message
    })

    with st.chat_message("user"):
        st.markdown(student_message)

    with st.chat_message("assistant"):
        with st.spinner("AptitudeAI is thinking..."):
            try:
                tutor_answer = generate_tutor_response(
                    student_message,
                    st.session_state.chat_messages[:-1]
                )

                st.markdown(tutor_answer)

                st.session_state.chat_messages.append({
                    "role": "assistant",
                    "content": tutor_answer
                })

            except Exception as e:
                error_message = (
                    "Sorry, I couldn't generate a response right now. "
                    "Please try again in a moment."
                )
                st.error(error_message)
                print(f"Chatbot error: {e}")

st.divider()

st.header("Let's Start Practicing!")


# --------------------------------
# STUDENT DASHBOARD (CURRENT STUDENT ONLY)
# --------------------------------

st.sidebar.title("🧠 AptitudeAI")

st.sidebar.write("Student Dashboard")

dashboard_history = database.get_history_for_user(st.session_state.current_user["id"])

st.sidebar.divider()

if dashboard_history:

    total_tests = len(dashboard_history)

    average_accuracy = sum(
        record[4] for record in dashboard_history
    ) / total_tests

    best_test = max(
        dashboard_history,
        key=lambda record: (
            record[2] / record[3] if record[3] else 0
        )
    )

    topic_scores = {}

    for record in dashboard_history:

        name = record[0]
        accuracy = record[4]

        topic_scores.setdefault(name, []).append(accuracy)

    best_topic = max(
        topic_scores,
        key=lambda name: sum(topic_scores[name]) /
        len(topic_scores[name])
    )

    st.sidebar.metric("📚 Total Tests", total_tests)

    st.sidebar.metric(
        "🎯 Average Accuracy",
        f"{average_accuracy:.1f}%"
    )

    st.sidebar.metric(
        "🏆 Best Test Score",
        f"{best_test[2]}/{best_test[3]}"
    )

    st.sidebar.write(f"**Best Topic:** {best_topic}")

else:

    st.sidebar.info(
        "Complete your first test to see your dashboard statistics."
    )

st.sidebar.divider()

st.sidebar.caption(
    "Practice Smart, Think Fast, Succeed with AI!"
)


# --------------------------------
# 8. TOPIC AND DIFFICULTY SELECTION
# --------------------------------

topic = st.selectbox(
    "Choose your topic",
    [
        "Quantitative Aptitude",
        "Logical Reasoning",
        "Verbal Ability",
        "Data Interpretation"
    ],
    disabled=st.session_state.question_id > 0
)

difficulty = st.selectbox(
    "Choose difficulty level",
    ["Easy", "Medium", "Hard"],
    disabled=st.session_state.question_id > 0
)

selected_total = st.selectbox(
    "Choose number of questions",
    [5, 10, 15, 20],
    key="selected_total_questions",
    disabled=st.session_state.question_id > 0
)

TOTAL_QUESTIONS = int(selected_total)
TEST_DURATION = TOTAL_QUESTIONS * SECONDS_PER_QUESTION

st.caption(
    f"Your test will contain {TOTAL_QUESTIONS} questions "
    f"with {TOTAL_QUESTIONS * 2} minutes on the timer."
)

st.divider()

# --------------------------------
# 9. DISPLAY TIMER
# --------------------------------

if (
    st.session_state.deadline is not None
    and not st.session_state.test_finished
):
    show_timer()

# --------------------------------
# 10. TEST PROGRESS AND SCORE
# --------------------------------

attempted = st.session_state.attempted

st.write(
    f"**Questions completed: {attempted}/{TOTAL_QUESTIONS}**"
)

st.progress(attempted / TOTAL_QUESTIONS)

st.metric(
    "Your Score",
    f"{st.session_state.score}/{TOTAL_QUESTIONS}"
)

# --------------------------------
# 11. GENERATE FIRST QUESTION
# --------------------------------

if (
    st.session_state.question is None
    and not st.session_state.test_finished
):

    if st.button(
        "🚀 Start / Generate Question",
        disabled=st.session_state.attempted >= TOTAL_QUESTIONS
    ):

        try:

            with st.spinner(
                "Gemini is preparing your question..."
            ):

                new_question = generate_question(
                    topic,
                    difficulty,
                    st.session_state.current_user["id"]
                )

                st.session_state.question = new_question

                # Start timer after first question is generated
                if st.session_state.deadline is None:

                    st.session_state.deadline = (
                        time.time() + TEST_DURATION
                    )

                st.session_state.question_id += 1

            st.rerun()

        except Exception as e:

            st.error(
                f"Unable to generate question: {e}"
            )

# --------------------------------
# 12. DISPLAY QUESTION
# --------------------------------

if st.session_state.question:

    q = st.session_state.question

    st.divider()

    st.subheader(
        f"📝 Question {st.session_state.question_id} "
        f"of {TOTAL_QUESTIONS}"
    )

    st.write(q["question"])

    # --------------------------------
    # 13. ANSWER SELECTION
    # --------------------------------

    if (
        not st.session_state.submitted
        and not st.session_state.test_finished
    ):

        with st.form(
            key=f"answer_form_{st.session_state.question_id}"
        ):

            selected_answer = st.radio(
                "Choose your answer:",
                ["A", "B", "C", "D"],
                format_func=lambda x:
                    f"{x}) {q['options'][x]}",
                index=None
            )

            submit = st.form_submit_button(
                "Submit Answer"
            )

        if submit:

            # Check timer before accepting the answer
            if time.time() >= st.session_state.deadline:

                st.session_state.test_finished = True
                st.session_state.time_up = True
                st.session_state.question = None

                st.rerun()

            elif selected_answer is None:

                st.warning(
                    "Please select an option first."
                )

            else:

                st.session_state.user_answer = selected_answer
                st.session_state.attempted += 1
                st.session_state.submitted = True

                if selected_answer == q["correct_option"]:

                    st.session_state.score += 1

                if (
                    st.session_state.attempted
                    == TOTAL_QUESTIONS
                ):

                    st.session_state.test_finished = True

                st.rerun()

    # --------------------------------
    # 14. DISPLAY ANSWER AND EXPLANATION
    # --------------------------------

    if st.session_state.submitted:

        if (
            st.session_state.user_answer
            == q["correct_option"]
        ):

            st.success(
                "🎉 Correct Answer! Well done!"
            )

        else:

            correct = q["correct_option"]

            st.error(
                f"Incorrect! Correct answer: "
                f"{correct}) {q['options'][correct]}"
            )

        st.info(
            f"Explanation: {q['explanation']}"
        )

        st.write(
            f"**Current score: "
            f"{st.session_state.score}/"
            f"{TOTAL_QUESTIONS}**"
        )

        # --------------------------------
        # 15. NEXT QUESTION
        # --------------------------------

        if not st.session_state.test_finished:

            if st.button("➡️ Next Question"):

                try:

                    with st.spinner(
                        "Generating next question..."
                    ):

                        new_question = generate_question(
                            topic,
                            difficulty,
                            st.session_state.current_user["id"]
                        )

                        st.session_state.question = new_question
                        st.session_state.submitted = False
                        st.session_state.user_answer = None
                        st.session_state.question_id += 1

                    st.rerun()

                except Exception as e:

                    st.error(
                        f"Unable to generate question: {e}"
                    )


# --------------------------------
# 16. PERFORMANCE ANALYTICS
# --------------------------------

if st.session_state.test_finished:
        # Save the result only once
    if not st.session_state.result_saved:

        database.save_test_for_user(
            st.session_state.current_user["id"],
            topic,
            difficulty,
            st.session_state.score,
            TOTAL_QUESTIONS
        )

        st.session_state.result_saved = True

    st.divider()

    st.header("🏆 Test Completed!")

    if st.session_state.time_up:
        st.warning("⏰ Time is up! Your test has ended.")

    score = st.session_state.score
    attempted = st.session_state.attempted

    incorrect = attempted - score

    accuracy = (
        (score / attempted) * 100
        if attempted > 0 else 0
    )

    completion = (
        attempted / TOTAL_QUESTIONS
    ) * 100

    # Overall results
    st.subheader("📊 Performance Dashboard")

    col1, col2 = st.columns(2)

    with col1:
        st.metric(
            "Final Score",
            f"{score}/{TOTAL_QUESTIONS}"
        )

    with col2:
        st.metric(
            "Accuracy",
            f"{accuracy:.0f}%"
        )

    col3, col4 = st.columns(2)

    with col3:
        st.metric(
            "Correct Answers",
            score
        )

    with col4:
        st.metric(
            "Incorrect Answers",
            incorrect
        )

    st.write("**Test Completion**")
    st.progress(completion / 100)

    st.write(
        f"Completed {attempted} out of "
        f"{TOTAL_QUESTIONS} questions."
    )

    st.divider()

    # Performance feedback
    st.subheader("🎯 Performance Analysis")

    if accuracy >= 80:
        st.success(
            "Excellent! You have performed very well. "
            "Try practising at a higher difficulty level."
        )

    elif accuracy >= 60:
        st.info(
            "Good performance! Continue practising "
            "to improve your accuracy."
        )

    else:
        st.warning(
            "You need more practice. Revise the concepts "
            "and try solving more questions."
        )

    # Improvement suggestions
    st.subheader("💡 Improvement Suggestions")

    st.write(f"**Selected Topic:** {topic}")
    st.write(f"**Difficulty Level:** {difficulty}")

    if incorrect > 0:
        st.write(
            f"- Review the concepts behind your "
            f"{incorrect} incorrect answer(s)."
        )

    if accuracy >= 80:
        st.write(
            "- Try the next difficulty level."
        )
    else:
        st.write(
            "- Practise more questions in "
            f"{topic}."
        )

    st.write(
        "- Practise regularly to improve "
        "your speed and accuracy."
    )

    st.divider()

    st.write(
        "Thank you for practising with AptitudeAI! ❤️"
    )

  


    # --------------------------------
    # 17. RESTART BUTTON
    # --------------------------------

    if st.button("🔄 Restart Test", key="restart_test_button"):

        restart_test()

        st.rerun()
        
# --------------------------------
# 18.TEST HISTORY
# --------------------------------

st.divider()

st.header("📚 Your Previous Test History")

history = database.get_history_for_user(st.session_state.current_user["id"])

if history:

    st.write(f"Total tests completed: {len(history)}")

    for record in history:

        topic_name, level, score, total, accuracy, date = record

        with st.expander(
            f"{topic_name} | {score}/{total} | {accuracy:.0f}%"
        ):

            st.write(f"**Topic:** {topic_name}")
            st.write(f"**Difficulty:** {level}")
            st.write(f"**Score:** {score}/{total}")
            st.write(f"**Accuracy:** {accuracy:.0f}%")
            st.write(f"**Completed:** {date}")

else:

    st.info(
        "No previous tests found. Complete your first test to see your history!"
    )


# --------------------------------
# 19. PERFORMANCE PROGRESS CHART
# --------------------------------

st.divider()

st.header("📈 Performance Progress")

history = database.get_history_for_user(st.session_state.current_user["id"])

if history:

    accuracies = [
        record[4]
        for record in reversed(history)
    ]

    average_accuracy = sum(accuracies) / len(accuracies)

    col1, col2 = st.columns(2)

    with col1:
        st.metric(
            "Total Tests",
            len(history)
        )

    with col2:
        st.metric(
            "Average Accuracy",
            f"{average_accuracy:.1f}%"
        )

    st.subheader("Accuracy Improvement")

    chart_data = {
        "Accuracy (%)": accuracies
    }

    st.line_chart(chart_data)

    st.caption(
        "Each point represents the accuracy from one completed test. "
        "This makes tests with different question counts comparable."
    )

else:

    st.info(
        "Complete some tests to see your performance graph."
    )
    
    
# --------------------------------
# 20. PERSONALIZED RECOMMENDATIONS
# --------------------------------

st.divider()

st.header("🎯 Personalized Practice Recommendations")

history = database.get_history_for_user(st.session_state.current_user["id"])

if history:

    topic_scores = {}

    for record in history:

        topic_name = record[0]
        accuracy = record[4]

        if topic_name not in topic_scores:
            topic_scores[topic_name] = []

        topic_scores[topic_name].append(accuracy)

    # Calculate average accuracy for each topic

    topic_averages = {
        topic: sum(scores) / len(scores)
        for topic, scores in topic_scores.items()
    }

    st.subheader("📊 Topic-wise Performance")

    st.bar_chart(topic_averages)

    # Find weakest topic

    weakest_topic = min(
        topic_averages,
        key=topic_averages.get
    )

    weakest_score = topic_averages[weakest_topic]

    strongest_topic = max(
        topic_averages,
        key=topic_averages.get
    )

    st.subheader("💡 Your Learning Insights")

    st.write(
        f"**Strongest Topic:** {strongest_topic} "
        f"({topic_averages[strongest_topic]:.1f}%)"
    )

    st.write(
        f"**Topic to Improve:** {weakest_topic} "
        f"({weakest_score:.1f}%)"
    )

    if weakest_score < 50:

        st.warning(
            f"You need more practice in {weakest_topic}. "
            "Start with Easy-level questions."
        )

    elif weakest_score < 80:

        st.info(
            f"Your performance in {weakest_topic} "
            "is improving. Continue with Medium-level questions."
        )

    else:

        st.success(
            f"Excellent performance in {weakest_topic}! "
            "Try Hard-level questions."
        )

    st.subheader("🚀 Recommended Next Practice")

    st.write(
        f"Your next practice topic should be "
        f"**{weakest_topic}**."
    )

    st.write(
        "Practise regularly to improve your overall placement aptitude score."
    )

else:

    st.info(
        "Complete some tests to receive personalized recommendations."
    )