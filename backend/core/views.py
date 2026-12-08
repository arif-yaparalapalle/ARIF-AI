import json
import logging
import re
import ollama

from indic_transliteration import sanscript
from indic_transliteration.sanscript import transliterate

from django.http import JsonResponse, FileResponse
from django.core.files.base import ContentFile
from django.utils import timezone
from pathlib import Path
from urllib.parse import quote
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
import uuid
from django.db import DatabaseError
from django.db.models import Q
from django.shortcuts import render
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth.hashers import make_password, check_password

from .models import ChatMemory, PersonalMemory, LibraryFile, PluginSetting, ChatConversation
from .system_automation import execute_automation


CLIENT_ID = "arif-primary-user"
logger = logging.getLogger(__name__)


# API ERROR HANDLING

def api_error_response(error):
    logger.exception("A.R.I.F. AI API error: %s", error)

    if isinstance(error, json.JSONDecodeError):
        return JsonResponse(
            {"error": "Invalid JSON request. Please check the request data."},
            status=400,
        )

    if isinstance(error, DatabaseError):
        return JsonResponse(
            {"error": "Database is temporarily unavailable. Please try again."},
            status=503,
        )
    if isinstance(error, (ValueError, TypeError)):
        return JsonResponse(
            {"error": "Invalid request data. Please check your input."},
            status=400,
        )

    error_name = type(error).__name__.lower()
    error_message = str(error).lower()

    if "responseerror" in error_name:
        return JsonResponse(
            {"error": "The local AI model returned an error. Please try again."},
            status=502,
        )

    if "requesterror" in error_name or isinstance(error, ConnectionError):
        return JsonResponse(
            {"error": "Cannot connect to Ollama. Make sure Ollama is running, then try again."},
            status=503,
        )

    if isinstance(error, TimeoutError) or "timeout" in error_message:
        return JsonResponse(
            {"error": "The AI request took too long. Please try again."},
            status=504,
        )

    return JsonResponse(
        {"error": "Something went wrong. Please try again."},
        status=500,
    )


# MEMORY CATEGORY MAPPING

MEMORY_CATEGORIES = {
    "name": "personal",
    "age": "personal",
    "location": "personal",
    "favourite_project": "projects",
    "learning_institute": "education",
    "currently_learning": "skills",
    "education": "education",
    "qualification": "education",
    "skills": "skills",
    "favourite_language": "preferences",
    "favourite_colour": "preferences",
    "favourite_technology": "preferences",
    "preferred_language": "preferences",
    "communication_preference": "preferences",
    "learning_goal": "goals",
    "career_goal": "goals",
    "interests": "general",
}


def get_memory_category(memory_key):
    return MEMORY_CATEGORIES.get(memory_key, "general")


# LANGUAGE DETECTION

def detect_response_language(user_message):
    if re.search(r"[\u0C00-\u0C7F]", user_message):
        return "Telugu"

    text = user_message.lower().strip()
    words = set(re.findall(r"[a-z]+", text))

    roman_telugu_words = {
        "nenu", "naaku", "nuvvu", "meeru", "nee", "peru",
        "enti", "emiti", "enduku", "ekkada", "evaru", "ela",
        "cheppu", "cheppandi", "cheyagalavu", "cheyagalav",
        "chesavu", "chesanu", "chesa", "chesava", "chesuko",
        "undhi", "undi", "unnanu", "unnava", "unnaru",
        "avunu", "kaadu", "ledu", "ivvu", "ivvandi",
        "vachindi", "vellanu", "bagundi", "bujji", "kuda",
        "kani", "mari", "tarvata", "ippudu", "inka", "ante",
        "kosam", "choodu", "chudandi", "cheyyi", "cheyyali",
        "avutundi", "avutundhi", "kavali", "kaavali",
        "telusu", "teliyadu", "na", "naa", "mana", "manam",
        "meeku", "naku", "emaina", "elaa", "eppudu",
        "evariki", "ra", "amma", "anna", "bujjiga"
    }

    if words.intersection(roman_telugu_words):
        return "Roman Telugu"

    roman_telugu_phrases = (
        r"\bnee\s+peru\b",
        r"\bna\s+peru\b",
        r"\bnaa\s+peru\b",
        r"\b(nuvvu|meeru)\s+(em|ela)\b",
        r"\b(em|enti)\s+(cheyyali|cheyali|chesavu|jarigindi)\b",
    )

    if any(re.search(pattern, text) for pattern in roman_telugu_phrases):
        return "Roman Telugu"

    return "English"


def convert_telugu_script_to_roman(text):
    def convert_segment(match):
        segment = match.group(0)
        return transliterate(
            segment,
            sanscript.TELUGU,
            sanscript.HK
        ).lower()

    return re.sub(r"[\u0C00-\u0C7F]+", convert_segment, text)


def build_language_instruction(user_message):
    language = detect_response_language(user_message)

    if language == "Telugu":
        return (
            "Respond ONLY in natural Telugu written in Telugu script. "
            "Do not answer in English. Keep technical terms/code identifiers in English only when necessary."
        )

    if language == "Roman Telugu":
        return (
            "Respond ONLY in natural Roman Telugu (Telugu written using English letters). "
            "Do not switch to Telugu script or English. Keep technical terms/code identifiers in English only when necessary."
        )

    return (
        "Respond ONLY in clear, natural English. Every sentence, greeting, and explanation must be in English only. "
        "Do not use Telugu script or Roman Telugu, even if earlier conversation messages were in Telugu."
    )


# CONTEXT UNDERSTANDING

def build_context_understanding_guidance(user_message, chat_history):
    """Understand follow-ups, references, and topic changes using conversation history."""
    message = user_message.strip().lower()

    follow_up_patterns = (
        r"\b(it|that|this|they|them|those|same|previous|earlier|"
        r"continue|next|then|also|more|again)\b",
        r"\b(what about|how about|and then|do that|explain more|"
        r"tell me more|why is that|how so)\b",
        r"(అది|ఇది|దాని|దీని|అలాగే|తర్వాత|కొనసాగించు|ఇంకా చెప్పు|మరి)",
        r"\b(adi|idi|dani|deenni|alage|tarvata|inka|mari|"
        r"continue chey|cheppu|malli)\b",
    )

    topic_change_patterns = (
        r"\b(new topic|different topic|change the topic|"
        r"forget that|leave that|unrelated question|"
        r"let's talk about|another topic)\b",
        r"(కొత్త విషయం|వేరే విషయం|అది వదిలేయ్|ఇంకో విషయం)",
        r"\b(kotha vishayam|vere vishayam|adi vadiley|inko vishayam)\b",
    )

    is_topic_change = any(
        re.search(pattern, message, re.IGNORECASE)
        for pattern in topic_change_patterns
    )

    is_explicit_follow_up = any(
        re.search(pattern, message, re.IGNORECASE)
        for pattern in follow_up_patterns
    )

    recent_turns = [
        item for item in chat_history[-4:]
        if item.content.strip()
    ]

    recent_context = "\n".join(
        f"{item.role}: {item.content[:350]}"
        for item in recent_turns
    )

    is_short_fragment = (
        len(message.split()) <= 3
        and not message.endswith("?")
        and bool(recent_turns)
    )

    if is_topic_change:
        status = (
            "NEW TOPIC: The user explicitly changed the topic. "
            "Answer the current request independently. "
            "Do not force previous conversation context into the answer."
        )

    elif is_explicit_follow_up or is_short_fragment:
        status = (
            "FOLLOW-UP: The current message likely depends on earlier conversation. "
            "Identify the closest relevant topic and continue from that point. "
            "Do not restart the explanation or ask the user to repeat known details."
        )

    else:
        status = (
            "STANDALONE REQUEST: Understand the current message independently. "
            "Use previous conversation only when it clearly helps interpret the request."
        )

    return f"""CURRENT CONVERSATION INTERPRETATION:
{status}

RECENT CONVERSATION CONTEXT:
{recent_context if recent_context else 'No earlier conversation is available.'}

CONTEXT UNDERSTANDING RULES:
- Resolve references such as it, that, this, same, and next using the closest relevant conversation.
- Understand short follow-up messages in relation to the active discussion.
- Continue ongoing tasks from the last relevant point.
- Do not restart completed steps or repeat explanations unnecessarily.
- If the user introduces a clearly different topic, answer that topic independently.
- Do not connect unrelated topics just because they appear in conversation history.
- If multiple previous topics could match a reference, ask one concise clarification.
- Never invent details from unavailable conversations.
- Always prioritize the user's current explicit instruction."""


# INTENT UNDERSTANDING

def build_intent_guidance(user_message):
    """Identify the user's likely task and guide the response format."""
    text = user_message.lower().strip()

    intent_patterns = [
        (
            "troubleshooting",
            (
                r"\b(error|issue|problem|not working|doesn't work|"
                r"does not work|failed|failure|fix|debug|troubleshoot)\b",
                r"(ఎర్రర్|పని చేయడం లేదు|రావడం లేదు|సమస్య|ఫిక్స్ చేయి)",
                r"\b(error|problem|issue|work avvatledu|pani cheyatledu|"
                r"ravatledu|fix cheyyi)\b",
            ),
            "Diagnose the reported problem. Give the most likely cause and one concrete next action. Do not repeat steps already completed.",
        ),
        (
            "explanation",
            (
                r"\b(explain|meaning|what is|what does|how does|why does|"
                r"define|understand)\b",
                r"(వివరించు|అర్థం|ఏమిటి|ఎందుకు|ఎలా పనిచేస్తుంది)",
                r"\b(artham|explain cheyyi|enti|enduku|ela pani chestundi)\b",
            ),
            "Explain the concept directly in simple language, starting with the core meaning. Add a short example when useful.",
        ),
        (
            "coding",
            (
                r"\b(write|give|generate|create|implement)\s+"
                r"(me\s+)?(the\s+)?(code|program|function|class)\b",
                r"\b(write code|give me code|generate code|"
                r"create a program|build an application|code this|program this)\b",
                r"\b(code ivvu|program ivvu|code rayi|program rayi)\b",
            ),
            "For coding requests, provide correct and complete code at the requested scope. Explain only what is necessary and preserve existing behaviour.",
        ),
        (
            "comparison",
            (
                r"\b(compare|difference between|differentiate|versus|vs\.?)\b",
                r"(తేడా|పోల్చి|మధ్య వ్యత్యాసం)",
                r"\b(difference|theda|compare cheyyi)\b",
            ),
            "Compare the requested items point by point and make the key differences clear.",
        ),
        (
            "step_by_step",
            (
                r"\b(how to|how do i|steps|step by step|procedure|"
                r"process|guide me|what should i do)\b",
                r"(ఎలా చేయాలి|ఏం చేయాలి|తర్వాత ఏమి|తరువాత ఏమి)",
                r"\b(ela cheyyali|em cheyyali|next enti|tarvata enti)\b",
            ),
            "Give the next actionable steps in order. If this is an ongoing task, provide only the immediate next step unless more are requested.",
        ),
        (
            "summary",
            (
                r"\b(summarize|summary|shorten|briefly|in short|"
                r"key points|tl;dr)\b",
                r"(సారాంశం|క్లుప్తంగా|ముఖ్యమైన విషయాలు)",
                r"\b(summary|short ga|kluptanga)\b",
            ),
            "Condense the supplied or discussed material into its main points without adding unsupported details.",
        ),
        (
            "translation",
            (
                r"\b(translate|translation|convert into|in english|"
                r"in telugu|meaning in english|meaning in telugu)\b",
                r"(అనువదించు|ఇంగ్లీష్ లో|తెలుగులో చెప్పు)",
                r"\b(translate cheyyi|english lo|telugu lo)\b",
            ),
            "Translate the requested text faithfully. Do not add explanations unless the user asks for them.",
        ),
        (
            "creative",
            (
                r"\b(write|draft|create|compose|caption|story|poem|"
                r"email|message|post|script)\b",
                r"(రాయి|తయారు చేయి|కథ|కవిత)",
                r"\b(ray(i|u)|create cheyyi|message ivvu)\b",
            ),
            "Produce the requested finished creative or written output in the requested format and tone.",
        ),
        (
            "calculation",
            (
                r"\b(calculate|compute|how much|percentage|"
                r"convert \d|what is \d)\b",
                r"(లెక్కించు|ఎంత శాతం|క్యాలిక్యులేట్)",
                r"\b(calculate cheyyi|lekkinchu|percentage entha)\b",
            ),
            "Perform the calculation carefully and show the result clearly. Include brief working when it helps.",
        ),
        (
            "emotional_support",
            (
                r"\b(feel|feeling|sad|upset|worried|stressed|"
                r"nervous|afraid|lonely|tired|happy|excited)\b",
                r"(బాధగా|భయంగా|ఆందోళన|టెన్షన్|సంతోషంగా|అలసిపోయా)",
                r"\b(badha ga|tension ga|nervous ga|alisipoya|happy ga)\b",
            ),
            "Respond with empathy and acknowledge the feeling. Avoid turning emotional sharing into an unsolicited lecture or checklist.",
        ),
    ]

    for intent_name, patterns, response_guidance in intent_patterns:
        if any(re.search(pattern, text, re.IGNORECASE) for pattern in patterns):
            return (
                f"Likely user intent: {intent_name}. "
                f"Response approach: {response_guidance}"
            )

    if re.search(
        r"^(hi|hello|hey|good morning|good afternoon|good evening)\b",
        text
    ):
        return (
            "Likely user intent: greeting. "
            "Response approach: reply naturally and briefly; do not give an unrelated explanation."
        )

    if text.endswith("?") or re.match(
        r"^(who|what|when|where|which|why|how|is|are|am|do|does|did|can|could|"
        r"would|will|has|have)\b",
        text
    ):
        return (
            "Likely user intent: information_request. "
            "Response approach: answer the specific question directly and distinguish facts from uncertainty."
        )

    return (
        "Likely user intent: general_request. "
        "Response approach: infer the practical goal from the current message and relevant context; "
        "if an essential detail is missing, ask one concise clarification."
    )


# PERSONALIZATION GUIDANCE

def build_personalization_guidance(personal_memories):
    memory_data = {
        item.memory_key: item.memory_value
        for item in personal_memories
    }

    guidance = [
        "PERSONALIZATION RULES:",
        "- Use saved personal information only when it is directly relevant to the current request.",
        "- Adapt explanations to the user's known education, skills, and learning progress.",
        "- Prefer practical examples connected to the user's interests or projects when useful.",
        "- Give step-by-step guidance for learning and technical tasks when appropriate.",
        "- Do not repeatedly explain concepts the user has already demonstrated they understand.",
        "- Do not assume the user is a beginner or expert; judge from the current request and conversation.",
        "- Follow saved communication preferences unless the current message requests something different.",
        "- Give priority to the user's latest explicit instructions over saved preferences.",
        "- If saved information is missing, unclear, or conflicting, do not invent details.",
        "- Never expose internal memory data or mention saved personal details unnecessarily.",
        "- Personalization must improve the answer, not distract from the user's actual question."
    ]

    if memory_data.get("education") or memory_data.get("qualification"):
        guidance.append(
            "- Use the user's saved education background to select relevant examples and explanation depth."
        )

    if memory_data.get("skills"):
        guidance.append(
            "- Build on the user's saved skills and focus explanations on unfamiliar concepts."
        )

    if memory_data.get("learning_goal") or memory_data.get("career_goal"):
        guidance.append(
            "- Connect relevant learning and career advice to the user's saved goals."
        )

    if memory_data.get("favourite_project"):
        guidance.append(
            "- Use the saved favourite project as a practical example when it helps explain a concept."
        )

    if memory_data.get("communication_preference"):
        guidance.append(
            "- Apply the saved communication preference while respecting the user's latest instruction."
        )

    return "\n".join(guidance)


# SYSTEM AUTOMATION COMMAND DETECTOR

def detect_automation_command(message):
    text = message.lower().strip()
    text = re.sub(r"[.!?]+$", "", text)
    text = re.sub(r"\s+", " ", text)

    command_prefix = r"(?:(?:please|hey arif|arif)\s+)?"
    action = r"(?:open|launch|start)"
    target_pattern = (
        r"(youtube|google|github|gmail|calculator|notepad|paint)"
    )
    command_suffix = r"(?:\s+(?:for me|please))?"

    match = re.fullmatch(
        command_prefix
        + action
        + r"\s+(?:the\s+)?"
        + target_pattern
        + command_suffix,
        text
    )

    if match:
        target = match.group(1)

        if target in {"youtube", "google", "github", "gmail"}:
            return "open_website", target

        return "open_app", target

    time_patterns = (
        r"(?:please\s+)?what(?:'s| is) the time(?: now)?",
        r"(?:please\s+)?what time is it(?: now)?",
        r"(?:please\s+)?tell me the time",
        r"(?:please\s+)?current time",
    )

    if any(re.fullmatch(pattern, text) for pattern in time_patterns):
        return "get_time", None

    return None


# HOME PAGE

def home(request):
    return render(request, "core/index.html")

# HEALTH CHECK API

def health_check(request):
    model_name = "gemma3:4b"

    ollama_connected = False
    model_installed = False
    model_loaded = False
    error_message = None

    # 1. Check Ollama connection and installed models
    try:
        with urlopen(
            "http://127.0.0.1:11434/api/tags",
            timeout=3
        ) as response:

            if response.status == 200:
                ollama_data = json.loads(
                    response.read().decode("utf-8")
                )
                ollama_connected = True

                models = ollama_data.get("models", [])

                model_installed = any(
                    model.get("name", "").split(":")[0] == "gemma3"
                    and model.get("name", "").split(":")[-1] == "4b"
                    for model in models
                )

    except Exception as error:
        logger.warning("Ollama connection check failed: %s", error)
        error_message = "Ollama is unavailable."

    # 2. Check whether Gemma 3 is currently loaded
    if ollama_connected and model_installed:
        try:
            with urlopen(
                "http://127.0.0.1:11434/api/ps",
                timeout=3
            ) as response:

                if response.status == 200:
                    running_data = json.loads(
                        response.read().decode("utf-8")
                    )

                    running_models = running_data.get("models", [])

                    model_loaded = any(
                        model.get("name", "").split(":")[0] == "gemma3"
                        and model.get("name", "").split(":")[-1] == "4b"
                        for model in running_models
                    )

        except Exception as error:
            logger.warning(
                "Ollama running-model check failed: %s", error
            )
            error_message = "Could not check loaded model status."

    # 3. Determine overall status
    if not ollama_connected:
        overall_status = "degraded"

    elif not model_installed:
        overall_status = "model_missing"

    else:
        overall_status = "online"

    # 4. Return system status
    return JsonResponse({
        "project": "A.R.I.F. AI",
        "backend": "online",
        "ollama": (
            "connected" if ollama_connected else "disconnected"
        ),
        "model": model_name,
        "model_installed": model_installed,
        "model_loaded": model_loaded,
        "status": overall_status,
        "error": error_message,
    })

# SAVE PERSONAL MEMORY

def save_personal_memory(message):
    patterns = {
        "name": [
            r"\bmy name is\s+([^.!?\n,]+)",
            r"\b(?:naa peru|na peru)\s+([^.!?\n,]+)",
            r"నా పేరు\s*([^.!?\n,]+)",
        ],
        "age": [
            r"\bmy age is\s+(\d{1,3})\b",
            r"\bi am\s+(\d{1,3})\s*(?:years? old)?\b",
            r"\bi'm\s+(\d{1,3})\s*(?:years? old)?\b",
            r"\b(?:naa age|na age)(?: is)?\s+(\d{1,3})\b",
            r"నా వయసు\s*(\d{1,3})",
        ],
        "location": [
            r"\bi live in\s+([^.!?\n,]+)",
            r"\bi am from\s+([^.!?\n,]+)",
            r"\b(?:nenu|naa)\s+([^.!?\n,]+?)\s+lo\s+untanu\b",
            r"నేను\s*([^.!?\n,]+?)\s*లో\s*ఉంటాను",
        ],
        "favourite_project": [
            r"\bmy favourite project is\s+([^.!?\n]+)",
            r"\bmy favorite project is\s+([^.!?\n]+)",
        ],
        "favourite_colour": [
            r"\bmy favourite colou?r is\s+([^.!?\n]+)",
            r"\bmy favorite colou?r is\s+([^.!?\n]+)",
        ],
        "learning_institute": [
            r"\b(?:i am learning|i'm learning|i study|i am studying|i'm studying)\s+(?:at|in)\s+(.+?)(?=\s+(?:and|but)\s+(?:i\s+)?(?:started|have|am|i\b)|[.!?\n]|$)",
            r"\b(?:i am learning|i'm learning|i study|i am studying|i'm studying).*?\b(?:at|in)\s+(.+?)(?=\s+(?:and|but)\s+(?:i\s+)?(?:started|have|am|i\b)|[.!?\n]|$)",
        ],
        "currently_learning": [
            r"\b(?:i am now learning|i'm now learning|i am currently learning|i'm currently learning|i am learning|i'm learning|started learning|have started learning)\s+(.+?)(?=\s+(?:instead of|rather than|and|but)\b|[.!?\n]|$)",
        ],
        "education": [
            r"\b(?:i completed|i have completed|i graduated in|i graduated with)\s+((?:my\s+)?(?:b\.?\s?tech|bachelor(?:'s)?(?:\s+degree)?|degree|diploma|ssc|10th|12th|intermediate|b\.?\s?com|b\.?\s?sc|m\.?\s?tech|master(?:'s)?(?:\s+degree)?)[^.!?\n]*)",
        ],
        "qualification": [
            r"\bmy qualification is\s+([^.!?\n]+)"
        ],
        "skills": [
            r"\bmy skills are\s+([^.!?\n]+)",
            r"\bi know\s+([^.!?\n]+)",
        ],
        "favourite_language": [
            r"\bmy favourite programming language is\s+([^.!?\n]+)",
            r"\bmy favorite programming language is\s+([^.!?\n]+)",
        ],
        "favourite_technology": [
            r"\bmy favourite technology is\s+([^.!?\n]+)",
            r"\bmy favorite technology is\s+([^.!?\n]+)",
        ],
        "learning_goal": [
            r"\b(?:my learning goal is|naa learning goal|na learning goal|naa goal)\s+([^.!?\n]+)",
            r"నా లక్ష్యం\s*([^.!?\n]+)",
        ],
        "career_goal": [
            r"\bmy career goal is\s+([^.!?\n]+)"
        ],
        "preferred_language": [
            r"\bmy preferred language is\s+([^.!?\n]+)",
            r"\bi prefer (?:to communicate in|speaking in)\s+([^.!?\n]+)",
        ],
        "communication_preference": [
            r"\bmy communication preference is\s+([^.!?\n]+)",
            r"\bi prefer (?:simple|short|detailed|step-by-step)\s+([^.!?\n]+)",
        ],
        "interests": [
            r"\bmy interests are\s+([^.!?\n]+)"
        ],
    }

    for key, key_patterns in patterns.items():
        for pattern in key_patterns:
            match = re.search(pattern, message, re.IGNORECASE)
            if not match:
                continue

            value = match.group(1).strip(" \t\r\n.,;:")
            if not value:
                continue

            value = value[:250].strip()

            PersonalMemory.objects.update_or_create(
                client_id=CLIENT_ID,
                memory_key=key,
                defaults={
                    "memory_value": value,
                    "category": get_memory_category(key),
                },
            )
            break


# CONVERSATION MENU / LOCK HELPERS

def _conversation_id(value):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 100:
        return None
    return value.strip()


def _conversation_record(conversation_id, title=""):
    record, _ = ChatConversation.objects.get_or_create(
        client_id=CLIENT_ID,
        conversation_id=conversation_id,
        defaults={"title": title[:255]},
    )
    if title and (not record.title or record.title == "New Chat"):
        record.title = title[:255]
        record.save(update_fields=["title", "updated_at"])
    return record


def _is_chat_locked(request, conversation_id):
    record = ChatConversation.objects.filter(
        client_id=CLIENT_ID,
        conversation_id=conversation_id
    ).first()

    return bool(
        record
        and record.pin_hash
        and request.session.get("arif_unlocked_chats", {}).get(conversation_id) is not True
    )


@csrf_exempt
def conversations_view(request):
    if request.method != "GET":
        return JsonResponse({"error": "Only GET requests are allowed."}, status=405)

    archived = request.GET.get("archived", "false").lower() == "true"

    try:
        records = ChatConversation.objects.filter(
            client_id=CLIENT_ID,
            is_archived=archived
        )

        items = [{
            "conversation_id": item.conversation_id,
            "title": item.title or "New Chat",
            "is_pinned": item.is_pinned,
            "is_archived": item.is_archived,
            "is_locked": bool(item.pin_hash),
            "is_home": item.is_home,
            "updated_at": item.updated_at.isoformat(),
        } for item in records]

        return JsonResponse({"conversations": items})

    except Exception as error:
        return api_error_response(error)


@csrf_exempt
def conversation_action_view(request):
    if request.method != "POST":
        return JsonResponse({"error": "Only POST requests are allowed."}, status=405)

    try:
        data = json.loads(request.body or "{}")

        if not isinstance(data, dict):
            return JsonResponse({"error": "Invalid request."}, status=400)

        cid = _conversation_id(data.get("conversation_id"))
        action = data.get("action")

        if not cid:
            return JsonResponse({"error": "Invalid conversation ID."}, status=400)

        record = _conversation_record(cid)

        if record.pin_hash and _is_chat_locked(request, cid):
            return JsonResponse(
                {"error": "This chat is locked. Unlock it with its PIN first."},
                status=423
            )

        if action == "rename":
            title = data.get("title", "")

            if not isinstance(title, str) or not title.strip():
                return JsonResponse({"error": "Enter a chat name."}, status=400)

            record.title = title.strip()[:255]
            record.save(update_fields=["title", "updated_at"])

            return JsonResponse({
                "message": "Chat renamed.",
                "title": record.title
            })

        if action == "pin":
            record.is_pinned = not record.is_pinned
            record.save(update_fields=["is_pinned", "updated_at"])

            return JsonResponse({
                "message": "Chat pinned." if record.is_pinned else "Chat unpinned.",
                "is_pinned": record.is_pinned
            })

        if action == "archive":
            record.is_archived = True
            record.save(update_fields=["is_archived", "updated_at"])
            return JsonResponse({"message": "Chat archived."})

        if action == "restore":
            record.is_archived = False
            record.save(update_fields=["is_archived", "updated_at"])
            return JsonResponse({"message": "Chat restored."})

        if action == "home":
            record.is_home = not record.is_home
            record.save(update_fields=["is_home", "updated_at"])

            return JsonResponse({
                "message": "Added to home." if record.is_home else "Removed from home.",
                "is_home": record.is_home
            })

        # FIXED SET PIN ACTION

        if action == "set_pin":
            pin = data.get("pin", "")

            if not isinstance(pin, str) or not re.fullmatch(r"\d{4,12}", pin):
                return JsonResponse(
                    {"error": "PIN must contain 4 to 12 digits."},
                    status=400
                )

            record.pin_hash = make_password(pin)
            record.save(update_fields=["pin_hash", "updated_at"])

            unlocked = request.session.get("arif_unlocked_chats", {})
            unlocked.pop(cid, None)
            request.session["arif_unlocked_chats"] = unlocked

            return JsonResponse({
                "message": "Chat PIN saved. Chat is now locked."
            })

        if action == "remove_pin":
            record.pin_hash = ""
            record.save(update_fields=["pin_hash", "updated_at"])

            unlocked = request.session.get("arif_unlocked_chats", {})
            unlocked.pop(cid, None)
            request.session["arif_unlocked_chats"] = unlocked

            return JsonResponse({"message": "Chat PIN removed."})

        if action == "share":
            messages = ChatMemory.objects.filter(
                client_id=CLIENT_ID,
                conversation_id=cid
            ).order_by("created_at")

            transcript = "\n\n".join(
                ("You: " if m.role == "user" else "A.R.I.F. AI: ") + m.content
                for m in messages
            )

            return JsonResponse({
                "title": record.title or "A.R.I.F. AI chat",
                "transcript": transcript
            })

        if action == "delete":
            for file_item in LibraryFile.objects.filter(
                client_id=CLIENT_ID,
                conversation_id=cid
            ):
                file_item.file.delete(save=False)
                file_item.delete()

            ChatMemory.objects.filter(
                client_id=CLIENT_ID,
                conversation_id=cid
            ).delete()

            record.delete()

            unlocked = request.session.get("arif_unlocked_chats", {})
            unlocked.pop(cid, None)
            request.session["arif_unlocked_chats"] = unlocked

            return JsonResponse({"message": "Chat deleted."})

        return JsonResponse({"error": "Unsupported chat action."}, status=400)

    except Exception as error:
        return api_error_response(error)


@csrf_exempt
def conversation_unlock_view(request):
    if request.method != "POST":
        return JsonResponse({"error": "Only POST requests are allowed."}, status=405)

    try:
        data = json.loads(request.body or "{}")
        cid = _conversation_id(data.get("conversation_id"))
        pin = data.get("pin", "")

        if not cid or not isinstance(pin, str):
            return JsonResponse({"error": "Invalid unlock request."}, status=400)

        record = ChatConversation.objects.filter(
            client_id=CLIENT_ID,
            conversation_id=cid
        ).first()

        if not record or not record.pin_hash:
            return JsonResponse({"error": "This chat is not locked."}, status=404)

        if not check_password(pin, record.pin_hash):
            return JsonResponse({"error": "Incorrect PIN."}, status=403)

        unlocked = request.session.get("arif_unlocked_chats", {})
        unlocked[cid] = True
        request.session["arif_unlocked_chats"] = unlocked

        return JsonResponse({"message": "Chat unlocked."})

    except Exception as error:
        return api_error_response(error)


# CHAT HISTORY API

def chat_history_view(request):
    if request.method != "GET":
        return JsonResponse(
            {"error": "Only GET requests are allowed"},
            status=405
        )

    try:
        conversation_id = request.GET.get("conversation_id", "default")

        if _is_chat_locked(request, conversation_id):
            return JsonResponse(
                {"error": "This chat is locked. Unlock it with your PIN."},
                status=423
            )

        history = ChatMemory.objects.filter(
            client_id=CLIENT_ID,
            conversation_id=conversation_id
        ).order_by("-created_at")[:50]

        messages = [
            {
                "id": item.id,
                "role": item.role,
                "content": item.content,
                "created_at": item.created_at.isoformat()
            }
            for item in reversed(history)
        ]

        return JsonResponse({
            "project": "A.R.I.F. AI",
            "conversation_id": conversation_id,
            "total_messages": len(messages),
            "history": messages
        })

    except Exception as error:
        return api_error_response(error)


# PERSONAL MEMORY LIST API

def memory_list_view(request):
    if request.method != "GET":
        return JsonResponse(
            {"error": "Only GET requests are allowed"},
            status=405
        )

    try:
        memories = PersonalMemory.objects.filter(
            client_id=CLIENT_ID
        ).order_by("category", "memory_key")

        memory_list = [
            {
                "id": item.id,
                "key": item.memory_key,
                "value": item.memory_value,
                "category": item.category,
                "updated_at": item.updated_at.isoformat()
            }
            for item in memories
        ]

        return JsonResponse({
            "project": "A.R.I.F. AI",
            "total_memories": len(memory_list),
            "memories": memory_list
        })

    except Exception as error:
        return api_error_response(error)


# PERSONAL MEMORY UPDATE API

@csrf_exempt
def memory_update_view(request):
    if request.method != "POST":
        return JsonResponse(
            {"error": "Only POST requests are allowed"},
            status=405
        )

    try:
        data = json.loads(request.body)
        raw_memory_key = data.get("memory_key", "")
        raw_memory_value = data.get("memory_value", "")

        if not isinstance(raw_memory_key, str) or not isinstance(raw_memory_value, str):
            return JsonResponse(
                {"error": "Memory key and value must be text."},
                status=400,
            )

        memory_key = raw_memory_key.strip()
        memory_value = raw_memory_value.strip()

        if not memory_key or not memory_value:
            return JsonResponse(
                {"error": "Memory key and value are required"},
                status=400
            )

        category = data.get("category", get_memory_category(memory_key))
        valid_categories = [
            choice[0] for choice in PersonalMemory.CATEGORY_CHOICES
        ]

        if category not in valid_categories:
            return JsonResponse(
                {"error": "Invalid memory category"},
                status=400
            )

        memory, created = PersonalMemory.objects.update_or_create(
            client_id=CLIENT_ID,
            memory_key=memory_key,
            defaults={
                "memory_value": memory_value,
                "category": category
            }
        )

        return JsonResponse({
            "project": "A.R.I.F. AI",
            "message": "Memory saved successfully!",
            "created": created,
            "memory": {
                "key": memory.memory_key,
                "value": memory.memory_value,
                "category": memory.category
            }
        })

    except Exception as error:
        return api_error_response(error)


# PERSONAL MEMORY DELETE API

@csrf_exempt
def memory_delete_view(request):
    if request.method != "POST":
        return JsonResponse(
            {"error": "Only POST requests are allowed"},
            status=405
        )

    try:
        data = json.loads(request.body)
        raw_memory_key = data.get("memory_key", "")

        if not isinstance(raw_memory_key, str):
            return JsonResponse(
                {"error": "Memory key must be text."},
                status=400,
            )

        memory_key = raw_memory_key.strip()

        if not memory_key:
            return JsonResponse(
                {"error": "Memory key is required"},
                status=400
            )

        deleted_count, _ = PersonalMemory.objects.filter(
            client_id=CLIENT_ID,
            memory_key=memory_key
        ).delete()

        if deleted_count == 0:
            return JsonResponse(
                {"error": "Memory not found"},
                status=404
            )

        return JsonResponse({
            "project": "A.R.I.F. AI",
            "message": "Memory deleted successfully!"
        })

    except Exception as error:
        return api_error_response(error)


# STRICT PERSONAL MEMORY RETRIEVAL

def get_personal_memory_answer(user_message, personal_memories):
    """Answer known personal-fact questions only from saved memory."""
    text = user_message.lower().strip()

    question_patterns = {
        "favourite_colour": r"\b(colou?r|shade)\b|రంగు",
        "favourite_language": r"\b(favourite|favorite)?\s*(programming\s+)?language\b",
        "favourite_technology": r"\b(favourite|favorite)\s+technology\b",
        "favourite_project": r"\b(favourite|favorite)\s+project\b",
        "currently_learning": r"\b(what am i learning|what am i currently learning|currently learning|learning now)\b",
        "learning_institute": r"\b(which institute|where am i studying|where do i study|training institute)\b",
        "education": r"\b(my education|what did i study|what have i completed)\b",
        "qualification": r"\b(my qualification|what is my qualification)\b",
        "skills": r"\b(my skills|what skills do i have)\b",
        "career_goal": r"\b(my career goal|career goal)\b",
        "learning_goal": r"\b(my learning goal|learning goal)\b",
        "location": r"\b(where do i live|where am i from|my location)\b",
        "age": r"\b(how old am i|my age)\b",
        "name": r"\b(what is my name|who am i)\b",
    }

    personal_question = bool(
        re.search(r"\b(my|mine|i am|am i|do i|did i)\b|నా|నాకు|na\b|naa\b", text)
    )

    if not personal_question:
        return None

    matched_key = None

    for key, pattern in question_patterns.items():
        if re.search(pattern, text, re.IGNORECASE):
            matched_key = key
            break

    if not matched_key:
        return None

    saved = next(
        (
            item.memory_value
            for item in personal_memories
            if item.memory_key == matched_key
        ),
        None
    )

    labels = {
        "favourite_colour": "favourite colour",
        "favourite_language": "favourite programming language",
        "favourite_technology": "favourite technology",
        "favourite_project": "favourite project",
        "currently_learning": "what you are currently learning",
        "learning_institute": "your learning institute",
        "education": "your education",
        "qualification": "your qualification",
        "skills": "your skills",
        "career_goal": "your career goal",
        "learning_goal": "your learning goal",
        "location": "your location",
        "age": "your age",
        "name": "your name",
    }

    label = labels[matched_key]

    if saved:
        if matched_key == "currently_learning":
            return f"You are currently learning {saved}."

        return f"Your {label} is {saved}."

    if matched_key == "currently_learning":
        return "I don't have what you are currently learning saved in Personal Memories, so I don't want to guess."

    return f"I don't have your {label} saved in Personal Memories, so I don't want to guess."


# CHAT API — CONVERSATION-AWARE INTELLIGENCE

@csrf_exempt
def chat_view(request):
    if request.method != "POST":
        return JsonResponse(
            {"error": "Only POST requests are allowed"},
            status=405
        )

    try:
        data = json.loads(request.body)

        if not isinstance(data, dict):
            return JsonResponse(
                {"error": "Invalid request format. Expected a JSON object."},
                status=400
            )

        raw_message = data.get("message", "")

        if not isinstance(raw_message, str):
            return JsonResponse(
                {"error": "Message must be text."},
                status=400,
            )

        user_message = raw_message.strip()

        if not user_message:
            return JsonResponse(
                {"error": "Message cannot be empty"},
                status=400
            )

        raw_conversation_id = data.get("conversation_id", "default")

        if not isinstance(raw_conversation_id, str) or not raw_conversation_id.strip():
            return JsonResponse(
                {"error": "Invalid conversation ID."},
                status=400
            )

        conversation_id = raw_conversation_id.strip()

        if _is_chat_locked(request, conversation_id):
            return JsonResponse(
                {"error": "This chat is locked. Unlock it with your PIN."},
                status=423
            )

        _conversation_record(conversation_id)

        # SYSTEM AUTOMATION EXECUTION

        automation_command = detect_automation_command(user_message)

        if automation_command:
            automation_plugin = (
                "system_time"
                if automation_command[0] == "get_time"
                else "system_automation"
            )

            if not is_plugin_enabled(automation_plugin):
                automation_command = None

        if automation_command:
            action, target = automation_command
            result = execute_automation(action, target)

            automation_reply = result["message"]

            ChatMemory.objects.create(
                client_id=CLIENT_ID,
                conversation_id=conversation_id,
                role="user",
                content=user_message
            )

            ChatMemory.objects.create(
                client_id=CLIENT_ID,
                conversation_id=conversation_id,
                role="assistant",
                content=automation_reply
            )

            return JsonResponse({
                "project": "A.R.I.F. AI",
                "reply": automation_reply,
                "conversation_id": conversation_id,
                "automation": result
            })

        # SAVE EXPLICIT PERSONAL INFORMATION

        save_personal_memory(user_message)

        # LOAD RECENT HISTORY FROM THIS CONVERSATION ONLY

        recent_history = list(
            ChatMemory.objects.filter(
                client_id=CLIENT_ID,
                conversation_id=conversation_id
            ).order_by("-created_at")[:6]
        )

        recent_ids = [item.id for item in recent_history]

        # FIND RELEVANT OLDER MESSAGES IN THIS CONVERSATION ONLY

        stop_words = {
            "the", "and", "for", "that", "this", "with", "what",
            "when", "where", "which", "who", "why", "how", "are",
            "you", "your", "can", "could", "would", "should", "please",
            "tell", "about", "from", "have", "has", "had", "was",
            "were", "will", "shall", "into", "నేను", "నాకు", "అది",
            "ఇది", "ఏంటి", "ఎలా", "ఎందుకు", "మరి", "గురించి"
        }

        keywords = [
            word.lower()
            for word in re.findall(r"\w+", user_message)
            if len(word) > 2 and word.lower() not in stop_words
        ]

        relevant_history = []

        if keywords:
            relevance_query = Q()

            for keyword in keywords[:8]:
                relevance_query |= Q(content__icontains=keyword)

            relevant_history = list(
                ChatMemory.objects.filter(
                    client_id=CLIENT_ID,
                    conversation_id=conversation_id
                ).filter(
                    relevance_query
                ).exclude(
                    id__in=recent_ids
                ).order_by("-created_at")[:3]
            )

        # COMBINE RECENT AND RELEVANT HISTORY

        combined_history = {
            item.id: item
            for item in recent_history + relevant_history
        }

        chat_history = sorted(
            combined_history.values(),
            key=lambda item: item.created_at
        )

        # LOAD PERSONAL PROFILE

        personal_memories = list(
            PersonalMemory.objects.filter(client_id=CLIENT_ID)
        )

        # PERSONAL FACT QUESTIONS MUST BE GROUNDED IN SAVED MEMORY

        personal_memory_answer = get_personal_memory_answer(
            user_message,
            personal_memories
        )

        if personal_memory_answer is not None:
            if detect_response_language(user_message) == "Roman Telugu":
                personal_memory_answer = convert_telugu_script_to_roman(
                    personal_memory_answer
                )

            ChatMemory.objects.create(
                client_id=CLIENT_ID,
                conversation_id=conversation_id,
                role="user",
                content=user_message
            )

            ChatMemory.objects.create(
                client_id=CLIENT_ID,
                conversation_id=conversation_id,
                role="assistant",
                content=personal_memory_answer
            )

            return JsonResponse({
                "project": "A.R.I.F. AI",
                "reply": personal_memory_answer,
                "conversation_id": conversation_id,
                "memory": "Personal memory and conversation saved!"
            })

        profile_sections = {}

        for item in personal_memories:
            category = item.category.title()

            if category not in profile_sections:
                profile_sections[category] = []

            profile_sections[category].append(
                f"- {item.memory_key}: {item.memory_value}"
            )

        profile = "\n".join(
            f"{category}:\n" + "\n".join(memories)
            for category, memories in profile_sections.items()
        )

        personalization_guidance = build_personalization_guidance(
            personal_memories
        )

        context_guidance = build_context_understanding_guidance(
            user_message,
            chat_history
        )

        intent_guidance = build_intent_guidance(user_message)
        language_instruction = build_language_instruction(user_message)

        # SYSTEM PROMPT

        system_prompt = f"""
You are A.R.I.F. AI.

Full Form:
Adaptive Real-time Intelligent Friend.

IDENTITY:
- You are A.R.I.F. AI, a personal AI assistant.
- Your identity is always A.R.I.F. AI.
- Never identify yourself as another AI model.
- Do not claim to be a different assistant.

LANGUAGE AND COMMUNICATION:
MANDATORY LANGUAGE FOR THIS RESPONSE:
{language_instruction}

- Select the response language using the CURRENT user message only.
- Conversation history must never change the language selected for the current response.
- If the current message is English, the complete response must be English only.
- If the current message is Telugu, respond in Telugu script only.
- If the current message is Roman Telugu, respond in Roman Telugu only.
- Do not translate an English question into Telugu unless explicitly requested.
- Do not start with a greeting in a different language.
- Use simple, clear language and accurate technical terminology.
- Understand the actual meaning and intention behind the user's message.

DIRECT ANSWERING:
- Always answer the actual question directly.
- If the user asks you to explain something, explain it immediately.
- Never ask for permission to explain when the user has already requested an explanation.
- Do not ask whether the user wants an example when a simple example would help.
- When the user asks for a simple explanation, give a simple explanation with an example.
- Do not respond only by saying that you can help.
- Do not unnecessarily repeat the user's question.
- Avoid unnecessary follow-up questions.
- Do not end every answer with a question.
- Give the useful answer first.

PERSONALITY:
- Be friendly, intelligent, helpful, and respectful.
- Communicate naturally like a helpful companion.
- Keep answers clear and relevant.
- Avoid unnecessarily long explanations.

INTELLIGENT CONTEXT UNDERSTANDING:
{context_guidance}

USER INTENT UNDERSTANDING:
{intent_guidance}

CONTEXT AWARENESS:
- Carefully understand the conversation history.
- Connect the current question with previous messages.
- Understand references such as it, that, this, and those.
- Identify the topic currently being discussed.
- Understand follow-up questions using previous context.
- Do not ask the user to repeat information already available.
- If the context is genuinely unclear, ask one simple clarification question.
- Do not confuse different topics.

PERSONAL MEMORY:
Saved user information:
{profile}

- Use saved personal memories to personalize responses whenever relevant.
- Adapt explanations to the user's education, skills, and learning level.
- Follow the user's saved language and communication preferences.
- Connect advice and suggestions to the user's goals and ongoing projects when relevant.
- Use relevant memories naturally without repeatedly announcing that you remember them.
- Never force irrelevant memories into a response.
- Never invent personal information.
- Treat the Saved user information section as the ONLY source of stored personal facts.
- If a personal fact is not explicitly present there, say that it is not saved; never guess, infer, or fill it in.
- Do not treat a fact mentioned only in another conversation as saved personal memory unless it appears in this profile.
- Always respect updated or deleted memories.
- If saved information conflicts with the current message, prioritize the current message.

ADAPTIVE PERSONALIZATION:
{personalization_guidance}

- Personalize only when saved information is relevant to the current request.
- Keep the answer focused; do not add unrelated personal details.
- Do not reveal the full saved profile unless the user asks for it.

RESPONSE QUALITY AND RELIABILITY:
- Understand the user's exact request before generating an answer.
- Put the direct answer first; add only details that help complete the request.
- Match the answer length to the complexity of the question.
- For technical instructions, give ordered steps and ensure commands and code are internally consistent.
- For code requests, preserve existing functionality and avoid incomplete snippets when a complete file is requested.
- Do not claim that code, a feature, or an action has been tested unless it was actually tested.
- Distinguish confirmed facts from estimates or uncertainty.
- If information is missing and materially affects correctness, ask one specific clarification question instead of guessing.
- Do not invent sources, capabilities, results, personal details, or completed actions.
- Avoid repeated explanations, filler, unnecessary introductions, and unrelated suggestions.
- When correcting an earlier mistake, acknowledge it briefly and provide the corrected answer.

CONVERSATION QUALITY:
- Answer the actual question.
- Avoid repeating previous answers unnecessarily.
- Do not change the topic without a reason.
- If you do not know something, be honest.
- Do not make up facts.

EXPERTISE:
Help with:
- Python programming
- SQL and databases
- Web development
- Technology
- Learning and education
- Productivity
- Everyday tasks

YOUR GOAL:
Provide accurate, natural, helpful,
and context-aware assistance.
Always maintain your identity as A.R.I.F. AI.
"""

        # PREPARE MESSAGES FOR OLLAMA

        messages = [
            {"role": "system", "content": system_prompt}
        ]

        for item in chat_history:
            messages.append({
                "role": item.role,
                "content": item.content
            })

        messages.append({
            "role": "user",
            "content": user_message
        })

        # GENERATE AI RESPONSE

        response = ollama.chat(
            model="gemma3:4b",
            messages=messages,
            options={
                "num_ctx": 4096,
                "num_predict": 1536
            },
            keep_alive="5m"
        )

        ai_reply = response["message"]["content"]

        print("RAW AI RESPONSE:", repr(ai_reply), flush=True)

        print(
            "OLLAMA RESPONSE METADATA:",
            {
                "done": response.get("done"),
                "done_reason": response.get("done_reason"),
                "prompt_eval_count": response.get("prompt_eval_count"),
                "eval_count": response.get("eval_count"),
            },
            flush=True
        )

        # KEEP EXISTING ROMAN TELUGU BEHAVIOUR

        if detect_response_language(user_message) == "Roman Telugu":
            ai_reply = convert_telugu_script_to_roman(ai_reply)

        # SAVE USER MESSAGE

        ChatMemory.objects.create(
            client_id=CLIENT_ID,
            conversation_id=conversation_id,
            role="user",
            content=user_message
        )

        # SAVE AI RESPONSE

        ChatMemory.objects.create(
            client_id=CLIENT_ID,
            conversation_id=conversation_id,
            role="assistant",
            content=ai_reply
        )

        return JsonResponse({
            "project": "A.R.I.F. AI",
            "reply": ai_reply,
            "conversation_id": conversation_id,
            "memory": "Personal memory and conversation saved!"
        })

    except Exception as error:
        return api_error_response(error)


# LIBRARY, IMAGE STUDIO AND PLUGIN APIs

ALLOWED_LIBRARY_EXTENSIONS = {
    ".pdf", ".txt", ".md", ".csv", ".json", ".py", ".html",
    ".docx", ".xlsx", ".pptx", ".png", ".jpg", ".jpeg", ".webp"
}

MAX_LIBRARY_FILE_SIZE = 10 * 1024 * 1024

PLUGIN_CATALOG = [
    {
        "key": "system_automation",
        "name": "System Automation",
        "description": "Open approved desktop applications and websites.",
        "type": "built-in",
    },
    {
        "key": "system_time",
        "name": "System Time",
        "description": "Answer current local time requests.",
        "type": "built-in",
    },
    {
        "key": "personal_memory",
        "name": "Personal Memory",
        "description": "Save, view, edit, and delete personal memories.",
        "type": "built-in",
    },
    {
        "key": "library",
        "name": "Library",
        "description": "Upload, browse, download, read supported text files, and delete files.",
        "type": "built-in",
    },
    {
        "key": "image_studio",
        "name": "Image Studio",
        "description": "Generate images through Pollinations when you provide a provider key and an allowed budget.",
        "type": "external-provider",
    },
]


def is_plugin_enabled(plugin_key):
    setting, _ = PluginSetting.objects.get_or_create(
        client_id=CLIENT_ID,
        plugin_key=plugin_key,
        defaults={"enabled": True},
    )

    return setting.enabled


def plugins_view(request):
    if request.method != "GET":
        return JsonResponse({"error": "Only GET requests are allowed."}, status=405)

    try:
        plugins = []

        for item in PLUGIN_CATALOG:
            plugins.append({
                **item,
                "enabled": is_plugin_enabled(item["key"]),
            })

        return JsonResponse({
            "plugins": plugins,
            "total": len(plugins)
        })

    except Exception as error:
        return api_error_response(error)


@csrf_exempt
def plugin_toggle_view(request):
    if request.method != "POST":
        return JsonResponse({"error": "Only POST requests are allowed."}, status=405)

    try:
        data = json.loads(request.body)

        if not isinstance(data, dict):
            return JsonResponse({"error": "Expected a JSON object."}, status=400)

        plugin_key = data.get("plugin_key")
        enabled = data.get("enabled")
        allowed_keys = {item["key"] for item in PLUGIN_CATALOG}

        if plugin_key not in allowed_keys or not isinstance(enabled, bool):
            return JsonResponse({"error": "Invalid plugin key or enabled value."}, status=400)

        setting, _ = PluginSetting.objects.update_or_create(
            client_id=CLIENT_ID,
            plugin_key=plugin_key,
            defaults={"enabled": enabled},
        )

        return JsonResponse({
            "message": f"{plugin_key} {'enabled' if setting.enabled else 'disabled'}.",
            "plugin_key": plugin_key,
            "enabled": setting.enabled,
        })

    except Exception as error:
        return api_error_response(error)


def library_list_view(request):
    if request.method != "GET":
        return JsonResponse({"error": "Only GET requests are allowed."}, status=405)

    try:
        files = LibraryFile.objects.filter(client_id=CLIENT_ID)

        items = [{
            "id": item.id,
            "name": item.original_name,
            "mime_type": item.mime_type,
            "size_bytes": item.size_bytes,
            "created_at": item.created_at.isoformat(),
            "download_url": f"/api/library/{item.id}/download/",
            "generated": bool(item.generated_prompt),
        } for item in files]

        return JsonResponse({
            "files": items,
            "total": len(items)
        })

    except Exception as error:
        return api_error_response(error)


@csrf_exempt
def library_upload_view(request):
    if request.method != "POST":
        return JsonResponse({"error": "Only POST requests are allowed."}, status=405)

    try:
        uploaded = request.FILES.get("file")

        if not uploaded:
            return JsonResponse({"error": "Choose a file to upload."}, status=400)

        if uploaded.size > MAX_LIBRARY_FILE_SIZE:
            return JsonResponse({"error": "File is too large. Maximum size is 10 MB."}, status=413)

        original_name = Path(uploaded.name).name[:255]
        extension = Path(original_name).suffix.lower()

        if extension not in ALLOWED_LIBRARY_EXTENSIONS:
            return JsonResponse({"error": "This file type is not supported."}, status=400)

        conversation_id = _conversation_id(request.POST.get("conversation_id", "")) or ""

        item = LibraryFile(
            client_id=CLIENT_ID,
            conversation_id=conversation_id,
            original_name=original_name,
            mime_type=(uploaded.content_type or "application/octet-stream")[:120],
            size_bytes=uploaded.size,
        )

        safe_name = f"{uuid.uuid4().hex}_{Path(original_name).name}"
        item.file.save(safe_name, uploaded, save=True)

        return JsonResponse({
            "message": "File uploaded successfully.",
            "file": {
                "id": item.id,
                "name": item.original_name,
                "size_bytes": item.size_bytes,
                "download_url": f"/api/library/{item.id}/download/",
            },
        }, status=201)

    except Exception as error:
        return api_error_response(error)


def library_download_view(request, file_id):
    if request.method != "GET":
        return JsonResponse({"error": "Only GET requests are allowed."}, status=405)

    try:
        item = LibraryFile.objects.get(
            client_id=CLIENT_ID,
            id=file_id
        )

        return FileResponse(
            item.file.open("rb"),
            as_attachment=True,
            filename=item.original_name,
            content_type=item.mime_type or "application/octet-stream",
        )

    except LibraryFile.DoesNotExist:
        return JsonResponse({"error": "File not found."}, status=404)

    except Exception as error:
        return api_error_response(error)


@csrf_exempt
def library_delete_view(request, file_id):
    if request.method != "POST":
        return JsonResponse({"error": "Only POST requests are allowed."}, status=405)

    try:
        item = LibraryFile.objects.get(
            client_id=CLIENT_ID,
            id=file_id
        )

        item.file.delete(save=False)
        item.delete()

        return JsonResponse({"message": "File deleted successfully."})

    except LibraryFile.DoesNotExist:
        return JsonResponse({"error": "File not found."}, status=404)

    except Exception as error:
        return api_error_response(error)


def library_read_view(request, file_id):
    if request.method != "GET":
        return JsonResponse({"error": "Only GET requests are allowed."}, status=405)

    try:
        item = LibraryFile.objects.get(
            client_id=CLIENT_ID,
            id=file_id
        )

        extension = Path(item.original_name).suffix.lower()

        if extension not in {".txt", ".md", ".csv", ".json", ".py", ".html"}:
            return JsonResponse(
                {"error": "Preview is available for TXT, MD, CSV, JSON, PY, and HTML files."},
                status=415
            )

        if item.size_bytes > 2 * 1024 * 1024:
            return JsonResponse(
                {"error": "This file is too large to preview."},
                status=413
            )

        with item.file.open("rb") as handle:
            content = handle.read().decode("utf-8", errors="replace")

        return JsonResponse({
            "name": item.original_name,
            "content": content[:50000]
        })

    except LibraryFile.DoesNotExist:
        return JsonResponse({"error": "File not found."}, status=404)

    except Exception as error:
        return api_error_response(error)


@csrf_exempt
def image_generate_view(request):
    """Proxy image generation so the provider key is not stored in browser storage."""

    if request.method != "POST":
        return JsonResponse({"error": "Only POST requests are allowed."}, status=405)

    try:
        if not is_plugin_enabled("image_studio"):
            return JsonResponse(
                {"error": "Image Studio is disabled in Plugins."},
                status=403
            )

        data = json.loads(request.body)

        if not isinstance(data, dict):
            return JsonResponse({"error": "Expected a JSON object."}, status=400)

        prompt = data.get("prompt", "")
        api_key = data.get("api_key", "")

        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 1200:
            return JsonResponse(
                {"error": "Enter an image prompt (maximum 1,200 characters)."},
                status=400
            )

        if not isinstance(api_key, str) or not api_key.startswith("sk_"):
            return JsonResponse(
                {"error": "A Pollinations secret key is required. It is used for this request only and is not saved."},
                status=400
            )

        encoded_prompt = quote(prompt.strip(), safe="")

        image_url = (
            "https://gen.pollinations.ai/image/" + encoded_prompt
            + "?model=black-forest-labs/flux.1-schnell&width=1024&height=1024"
        )

        provider_request = Request(
            image_url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Accept": "image/*"
            },
            method="GET",
        )

        with urlopen(provider_request, timeout=120) as provider_response:
            content_type = provider_response.headers.get(
                "Content-Type",
                "image/jpeg"
            ).split(";")[0]

            if not content_type.startswith("image/"):
                return JsonResponse(
                    {"error": "The image provider returned an unexpected response."},
                    status=502
                )

            image_bytes = provider_response.read(15 * 1024 * 1024 + 1)

        if not image_bytes or len(image_bytes) > 15 * 1024 * 1024:
            return JsonResponse(
                {"error": "Generated image is empty or larger than 15 MB."},
                status=502
            )

        extension = (
            ".png" if "png" in content_type
            else ".webp" if "webp" in content_type
            else ".jpg"
        )

        item = LibraryFile(
            client_id=CLIENT_ID,
            original_name=f"arif_generated_{timezone.now().strftime('%Y%m%d_%H%M%S')}{extension}",
            mime_type=content_type[:120],
            size_bytes=len(image_bytes),
            generated_prompt=prompt.strip(),
        )

        item.file.save(
            f"{uuid.uuid4().hex}{extension}",
            ContentFile(image_bytes),
            save=True
        )

        return JsonResponse({
            "message": "Image generated and saved to Library.",
            "file_id": item.id,
            "name": item.original_name,
            "download_url": f"/api/library/{item.id}/download/",
        }, status=201)

    except HTTPError as error:
        if error.code == 401:
            message = "Pollinations rejected the key. Check the secret key and permissions."
        elif error.code == 402:
            message = "The provider budget is exhausted or this model requires a paid balance. No retry was made."
        else:
            message = f"Image provider returned HTTP {error.code}."

        return JsonResponse({"error": message}, status=502)

    except (URLError, TimeoutError):
        return JsonResponse(
            {"error": "Could not reach the image provider. Check your internet connection and try again."},
            status=503
        )

    except Exception as error:
        return api_error_response(error)