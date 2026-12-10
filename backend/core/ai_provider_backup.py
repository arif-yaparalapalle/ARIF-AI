import os
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types


# Load environment variables from the main project folder
PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


def generate_ai_response(messages):
    """
    Generate an AI response using Gemini.
    Automatically falls back to local Ollama when Gemini is unavailable
    by configuration (AI_PROVIDER=ollama).
    """

    provider = os.getenv("AI_PROVIDER", "auto").lower()
    api_key = os.getenv("GEMINI_API_KEY", "").strip()

    if provider == "ollama" or (provider == "auto" and not api_key):
        import ollama

        response = ollama.chat(
            model="gemma3:4b",
            messages=messages,
            options={
                "num_ctx": 4096,
                "num_predict": 1536
            },
            keep_alive="5m"
        )

        return response["message"]["content"]

    if not api_key:
        raise RuntimeError(
            "GEMINI_API_KEY is missing. Please configure the API key."
        )

    system_instructions = []
    conversation_contents = []

    for message in messages:
        role = message.get("role", "")
        content = str(message.get("content", ""))

        if not content:
            continue

        if role == "system":
            system_instructions.append(content)
            continue

        if role == "assistant":
            gemini_role = "model"
        elif role == "user":
            gemini_role = "user"
        else:
            continue

        if (
            conversation_contents
            and conversation_contents[-1].role == gemini_role
        ):
            previous_text = conversation_contents[-1].parts[0].text
            conversation_contents[-1].parts[0].text = (
                previous_text + "\n" + content
            )
        else:
            conversation_contents.append(
                types.Content(
                    role=gemini_role,
                    parts=[types.Part.from_text(text=content)]
                )
            )

    if not conversation_contents:
        raise RuntimeError("No valid conversation messages were provided.")

    client = genai.Client(api_key=api_key)

    try:
        response = client.models.generate_content(
            model=os.getenv("GEMINI_MODEL", "gemini-3.8-flash"),
            contents=conversation_contents,
            config=types.GenerateContentConfig(
                system_instruction="\n\n".join(system_instructions),
                max_output_tokens=1536
            )
        )

        if not response.text:
            raise RuntimeError("Gemini returned an empty response.")

        return response.text

    finally:
        client.close()