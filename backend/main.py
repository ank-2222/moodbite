import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import re
import logging
import traceback
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from dotenv import load_dotenv, find_dotenv

load_dotenv(find_dotenv(), override=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("moodbite")

from gemini import detect_mood, decide_food, build_order_prompt, chat_reply
from claude_bridge import trigger_claude_order, get_session, reply_to_session

app = FastAPI(title="MoodBite API", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8501"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    log.error("Unhandled error on %s\n%s", request.url, traceback.format_exc())
    return JSONResponse(status_code=500, content={"detail": str(exc)})


def _parse_price(price_str: str | None) -> float | None:
    if not price_str:
        return None
    match = re.search(r"[\d]+(?:\.\d+)?", price_str.replace(",", ""))
    return float(match.group()) if match else None


def _check_price_threshold(estimated_price: str | None) -> None:
    ceiling = os.getenv("MAX_ORDER_PRICE")
    if not ceiling:
        return
    price = _parse_price(estimated_price)
    if price is not None and price > float(ceiling):
        raise HTTPException(
            status_code=402,
            detail=f"Estimated price ₹{price:.0f} exceeds your limit of ₹{ceiling}. Order blocked.",
        )


class ChatRequest(BaseModel):
    chat_history: list[dict]
    budget: str | None = None
    health_mode: str = "Balanced"
    health_mode_enabled: bool = True
    is_veg: bool = False
    location: str | None = None
    cuisine: str | None = None


class MessageRequest(BaseModel):
    message: str
    history: list[dict] = []


class OrderRequest(BaseModel):
    dish: str
    reason: str
    restaurant: str | None = None
    estimated_price: str | None = None


@app.get("/health")
def health():
    dry_run = os.getenv("DRY_RUN", "false").strip().lower() == "true"
    auto_order = os.getenv("AUTO_ORDER", "false").strip().lower() == "true"
    return {
        "status": "ok",
        "dry_run": dry_run,
        "auto_order": auto_order,
        "max_order_price": os.getenv("MAX_ORDER_PRICE"),
        "mood_trigger_messages": int(os.getenv("MOOD_TRIGGER_MESSAGES", "5")),
        "max_history_messages": int(os.getenv("MAX_HISTORY_MESSAGES", "10")),
        "max_context_messages": int(os.getenv("MAX_CONTEXT_MESSAGES", "3")),
        "api_key_set": bool(os.getenv("GEMINI_API_KEY")),
    }


@app.post("/message")
async def message_endpoint(req: MessageRequest):
    log.info("POST /message history_len=%d", len(req.history))
    try:
        reply = chat_reply(req.history, req.message)
        log.info("Chat reply: %s", reply[:80])
        return {"reply": reply}
    except Exception as e:
        log.error("Error in /message:\n%s", traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/chat")
async def chat(req: ChatRequest):
    log.info(
        "POST /chat history_len=%d budget=%s veg=%s health=%s/%s",
        len(req.chat_history), req.budget, req.is_veg, req.health_mode_enabled, req.health_mode,
    )
    try:
        mood = detect_mood(req.chat_history)
        log.info("Detected mood: %s", mood)

        decision = decide_food(
            mood=mood,
            health_mode_enabled=req.health_mode_enabled,
            health_mode=req.health_mode,
            budget=req.budget,
            cuisine=req.cuisine,
            is_veg=req.is_veg,
        )
        log.info("Food decision: %s", decision)
        return {"mood": mood, **decision}

    except Exception as e:
        log.error("Error in /chat:\n%s", traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/order")
async def order(req: OrderRequest):
    log.info("POST /order dish=%r price=%s", req.dish, req.estimated_price)
    _check_price_threshold(req.estimated_price)

    try:
        prompt = build_order_prompt({"dish": req.dish, "reason": req.reason})
        session_id = trigger_claude_order(prompt)
        dry_run = os.getenv("DRY_RUN", "false").strip().lower() == "true"
        log.info("Order session started (dry_run=%s) id=%s", dry_run, session_id)
        return {
            "status": "started",
            "dry_run": dry_run,
            "session_id": session_id,
        }

    except HTTPException:
        raise
    except Exception as e:
        log.error("Error in /order:\n%s", traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/order-session/{session_id}")
def order_session(session_id: str):
    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"status": session.status, "lines": session.lines}


class ReplyRequest(BaseModel):
    text: str


@app.post("/order-session/{session_id}/reply")
def order_session_reply(session_id: str, req: ReplyRequest):
    session = get_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.status == "error":
        raise HTTPException(status_code=400, detail="Session ended with an error")
    try:
        reply_to_session(session_id, req.text)
        log.info("Replied to session %s: %r", session_id, req.text)
        return {"ok": True}
    except Exception as e:
        log.error("Error replying to session %s:\n%s", session_id, traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))
