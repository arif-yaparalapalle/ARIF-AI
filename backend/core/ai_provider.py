import os
import json
import time
import urllib.request
import urllib.error
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types


PROJECT_ROOT = Path(__file__).resolve().parents[2]
load_dotenv(PROJECT_ROOT / ".env")


def generate_with_ollama(messages):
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


def generate_with_gemini(messages):
    api_key = os.getenv("GEMINI_API_KEY", "").strip()

    if not api_key:
        raise RuntimeError("Gemini API key is missing.")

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
        raise RuntimeError("No valid conversation messages.")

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


def generate_with_openrouter(messages):
    api_key = os.getenv("OPENROUTER_API_KEY", "").strip()

    if not api_key:
        raise RuntimeError("OpenRouter API key is missing.")

    model = os.getenv("OPENROUTER_MODEL", "openrouter/free")

    valid_messages = []

    for message in messages:
        role = message.get("role", "")
        content = str(message.get("content", ""))

        if role in ("system", "user", "assistant", "developer"):
            if content:
                valid_messages.append({
                    "role": role,
                    "content": content
                })

    if not valid_messages:
        raise RuntimeError("No valid messages for OpenRouter.")

    payload = {
        "model": model,
        "messages": valid_messages,
        "max_tokens": 1536
    }

    request = urllib.request.Request(
        url="https://openrouter.ai/api/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "https://arif-ai-qhni.onrender.com",
            "X-Title": "A.R.I.F. AI"
        },
        method="POST"
    )

    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            result = json.loads(response.read().decode("utf-8"))

        answer = result["choices"][0]["message"]["content"]

        if not answer:
            raise RuntimeError("OpenRouter returned an empty response.")

        return answer

    except urllib.error.HTTPError as error:
        error_body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"OpenRouter HTTP {error.code}: {error_body[:500]}"
        ) from error


def generate_ai_response(messages):
    """
    Gemini is the primary provider.
    OpenRouter is the cloud backup.
    Ollama is available when explicitly configured.
    """

    provider = os.getenv("AI_PROVIDER", "auto").lower().strip()

    # Explicit local Ollama mode
    if provider == "ollama":
        return generate_with_ollama(messages)

    # Explicit OpenRouter testing mode
    if provider == "openrouter":
        return generate_with_openrouter(messages)

    gemini_error = None

    # Gemini primary with one retry for temporary failures
    if os.getenv("GEMINI_API_KEY", "").strip():

        for attempt in range(2):
            try:
                return generate_with_gemini(messages)

            except Exception as error:
                gemini_error = error
                error_text = str(error).lower()

                retryable = any(
                    keyword in error_text
                    for keyword in (
                        "429",
                        "500",
                        "502",
                        "503",
                        "504",
                        "unavailable",
                        "resource_exhausted",
                        "timeout",
                        "timed out"
                    )
                )

                if attempt == 0 and retryable:
                    time.sleep(2)
                    continue

                break

    # Automatic cloud backup
    if os.getenv("OPENROUTER_API_KEY", "").strip():
        try:
            return generate_with_openrouter(messages)

        except Exception as openrouter_error:
            raise RuntimeError(
                "Both AI providers failed. "
                f"Gemini error: {gemini_error}. "
                f"OpenRouter error: {openrouter_error}"
            ) from openrouter_error

    if gemini_error:
        raise RuntimeError(
            f"Gemini failed and OpenRouter is not configured: {gemini_error}"
        ) from gemini_error

    raise RuntimeError(
        "No AI provider configured. Add Gemini or OpenRouter API key."
    )