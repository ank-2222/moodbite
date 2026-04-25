import os
import json
from google import genai
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv(), override=True)

_client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")

_MOODS = {"stressed", "relaxed", "happy", "tired"}


def detect_mood(chat_history: list[dict]) -> str:
    """Infer mood from chat history. Returns one of: stressed/relaxed/happy/tired."""
    formatted = "\n".join(
        f"{m['role'].upper()}: {m['content']}" for m in chat_history
    )
    prompt = f"""Analyze the conversation below and return exactly one word — the user's current mood.
Choose only from: stressed, relaxed, happy, tired.
Return nothing else, no punctuation, no explanation.

Conversation:
{formatted}"""

    response = _client.models.generate_content(model=_MODEL, contents=prompt)
    mood = response.text.strip().lower()
    return mood if mood in _MOODS else "relaxed"


def decide_food(
    mood: str,
    health_mode_enabled: bool = True,
    health_mode: str = "Balanced",
    budget: str | None = None,
    cuisine: str | None = None,
    is_veg: bool = False,
) -> dict:
    """Recommend a dish based on mood and filters. Returns {dish, reason}."""
    veg_note = (
        "IMPORTANT: Only suggest 100% vegetarian dishes. No meat, fish, seafood, or eggs."
        if is_veg else ""
    )

    if not health_mode_enabled:
        health_note = ""
    elif health_mode == "Strict":
        health_note = "Prioritize strictly healthy, low-calorie, nutritious options only."
    elif health_mode == "Treat Yourself":
        health_note = "Comfort food is welcome. Don't worry about calories or health."
    else:
        health_note = "Suggest reasonably healthy options — some indulgence is fine."

    budget_note = f"Keep the total under ₹{budget}." if budget else ""
    cuisine_note = f"Prefer {cuisine} cuisine." if cuisine else ""

    prompt = f"""You are a food recommendation assistant. The user's mood is: {mood}.
{veg_note} {health_note} {budget_note} {cuisine_note}
Recommend a single dish that suits the mood. Do NOT name a specific restaurant — that will be found separately.

Respond ONLY with a valid JSON object in this exact shape (no markdown, no extra text):
{{
  "dish": "<dish name>",
  "reason": "<one sentence why this dish suits the mood>"
}}"""

    response = _client.models.generate_content(model=_MODEL, contents=prompt)
    raw = response.text.strip()

    if raw.startswith("```"):
        raw = raw.split("```")[1]
        if raw.startswith("json"):
            raw = raw[4:]

    return json.loads(raw.strip())


def chat_reply(history: list[dict], message: str) -> str:
    """Return a short conversational reply. Never suggests food."""
    ctx = ""
    if history:
        ctx = "\n".join(f"{m['role'].upper()}: {m['content']}" for m in history)
        ctx = f"\nRecent conversation:\n{ctx}\n"
    prompt = f"""You are MoodBite, a warm empathetic AI companion. Chat naturally with the user.
Keep replies concise (1-3 sentences). Be genuine and supportive.
Do NOT mention food, restaurants, or make food recommendations.{ctx}
USER: {message}

Your reply:"""
    response = _client.models.generate_content(model=_MODEL, contents=prompt)
    return response.text.strip()


def build_order_prompt(decision: dict) -> str:
    dish = decision.get("dish", "item")
    return f"Find and order 1 {dish} on Zomato — pick the best available restaurant"
