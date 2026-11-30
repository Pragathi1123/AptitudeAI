import os
from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()

client = genai.Client(
    api_key=os.getenv("GEMINI_API_KEY"),
    http_options=types.HttpOptions(timeout=60000)
)

try:
    print("Connecting to Gemini...")

    response = client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents="Generate one simple quantitative aptitude MCQ with four options and its correct answer."
    )

    print("\nSUCCESS! Gemini is connected!")
    print(response.text)

except Exception as e:
    print("\nError:", e)
