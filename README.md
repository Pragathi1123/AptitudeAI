# 🧠 AptitudeAI – Smart AI-Powered Aptitude Practice Chatbot

🚀 **Live Demo:** [Click here to use AptitudeAI](https://pragathi1123-aptitudeai-app-znyruk.streamlit.app/)

AptitudeAI is an AI-powered web application designed to help students improve their aptitude skills through interactive practice tests, personalized performance analysis, and AI-generated questions.

The application uses Google's Gemini API to generate aptitude questions and provides a student-friendly platform for practicing and improving problem-solving skills.

## 🚀 Features

- **Student Authentication:** Secure student registration and login.
- **AI Question Generation:** Generates aptitude questions using Google Gemini.
- **Multiple Topics:** Quantitative Aptitude, Logical Reasoning, Verbal Ability, and Data Interpretation.
- **Difficulty Levels:** Easy, Medium, and Hard.
- **Timed Practice Tests:** Complete a five-question test within a time limit.
- **Instant Evaluation:** Displays scores, correct answers, and explanations.
- **Performance Analytics:** Tracks accuracy and test performance.
- **Personalized Recommendations:** Provides suggestions based on previous performance.
- **Student Dashboard:** Displays individual test history.

## 🛠️ Technologies Used

| Technology | Purpose |
|---|---|
| Python | Backend programming |
| Streamlit | Web application interface |
| Google Gemini API | AI-powered question generation |
| SQLite | Database management |
| HTML/CSS | Web styling |
| Git & GitHub | Version control |

## 📁 Project Structure

```text
AptitudeAI/
│
├── app.py
├── database.py
├── test_gemini.py
├── requirements.txt
├── .gitignore
├── README.md
└── .env
```

## ⚙️ Installation and Setup

1. Clone the repository:

```bash
git clone https://github.com/Pragathi1123/AptitudeAI.git
```

2. Navigate to the project directory:

```bash
cd AptitudeAI
```

3. Create a virtual environment:

```bash
python -m venv venv
```

4. Activate the virtual environment:

```bash
venv\Scripts\activate
```

5. Install dependencies:

```bash
pip install -r requirements.txt
```

6. Create a `.env` file in the project directory and add your Gemini API key:

```text
GEMINI_API_KEY=your_api_key_here
```

7. Run the application:

```bash
streamlit run app.py
```

## 🔐 Security

- API credentials are stored in environment variables.
- The `.env` file is excluded from Git using `.gitignore`.
- Student passwords are securely hashed before storage.

## 🎯 Project Objective

The main objective of AptitudeAI is to make aptitude preparation more interactive, accessible, and personalized by combining artificial intelligence with performance tracking.

## 👩‍💻 Developer

**Pragathi Manjunath**

Computer Science and Engineering Student

GitHub: [Pragathi1123](https://github.com/Pragathi1123)

---

⭐ If you find this project interesting, consider giving the repository a star!
