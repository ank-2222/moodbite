import os
import streamlit as st
import httpx
from dotenv import load_dotenv, find_dotenv

# Re-evaluated on every Streamlit rerun so .env changes are picked up live
load_dotenv(find_dotenv(), override=True)

BACKEND = "http://localhost:8000"

st.set_page_config(page_title="MoodBite", page_icon="🍽️", layout="wide")

# Threshold/behaviour values read directly from env — always fresh
TRIGGER_AFTER = int(os.getenv("MOOD_TRIGGER_MESSAGES", "5"))
AUTO_ORDER = os.getenv("AUTO_ORDER", "false").strip().lower() == "true"
MAX_HISTORY = int(os.getenv("MAX_HISTORY_MESSAGES", "10"))
MAX_CONTEXT = int(os.getenv("MAX_CONTEXT_MESSAGES", "3"))

# Backend config fetched once per session — only used for display (dry_run, price ceiling)
if "config" not in st.session_state:
    try:
        st.session_state.config = httpx.get(f"{BACKEND}/health", timeout=3).json()
    except Exception:
        st.session_state.config = {}

config = st.session_state.config

# ── Session state ─────────────────────────────────────────────────────────────
if "messages" not in st.session_state:
    st.session_state.messages = []
if "user_msg_count" not in st.session_state:
    st.session_state.user_msg_count = 0
if "last_decision" not in st.session_state:
    st.session_state.last_decision = None
if "order_session_id" not in st.session_state:
    st.session_state.order_session_id = None
if "order_lines" not in st.session_state:
    st.session_state.order_lines = []
if "order_status" not in st.session_state:
    st.session_state.order_status = None

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.header("Your Preferences")

    budget = st.slider("Budget (₹)", min_value=50, max_value=1000, value=300, step=50)
    is_veg = st.toggle("Vegetarian only", value=False)

    health_mode_enabled = st.toggle("Health Mode", value=True)
    health_mode = (
        st.selectbox("Health Level", ["Strict", "Balanced", "Treat Yourself"], index=1)
        if health_mode_enabled
        else "Balanced"
    )

    location = st.text_input("Location", placeholder="e.g. Koramangala, Bangalore")
    cuisine = st.text_input("Cuisine (optional)", placeholder="e.g. South Indian, Chinese")

    st.divider()

    msgs_since = st.session_state.user_msg_count % TRIGGER_AFTER
    remaining = TRIGGER_AFTER - msgs_since if msgs_since > 0 else TRIGGER_AFTER
    st.caption(f"Mood check in {remaining} user message(s)")
    st.progress(msgs_since / TRIGGER_AFTER)

    dry_run = config.get("dry_run", True)
    st.caption("🟡 DRY RUN — no real orders" if dry_run else "🟢 LIVE — real orders enabled")
    if config.get("max_order_price"):
        st.caption(f"Price ceiling: ₹{config['max_order_price']}")
    st.caption(f"Auto-order: {'on' if AUTO_ORDER else 'off'} · Trigger: every {TRIGGER_AFTER} user msgs")
    st.caption(f"History: last {MAX_HISTORY} msgs · Context: {MAX_CONTEXT} msgs")


# ── Helpers ───────────────────────────────────────────────────────────────────
def _call_message(user_msg: str) -> str:
    history = st.session_state.messages[-(MAX_CONTEXT + 1):-1]
    try:
        resp = httpx.post(
            f"{BACKEND}/message",
            json={"message": user_msg, "history": history},
            timeout=30,
        )
        resp.raise_for_status()
        return resp.json().get("reply", "...")
    except Exception as e:
        return f"(couldn't reply: {e})"


def _post_order(d: dict) -> str:
    """Fire /order, store session_id for the right panel, return status message."""
    try:
        resp = httpx.post(
            f"{BACKEND}/order",
            json={"dish": d["dish"], "reason": d["reason"]},
            timeout=30,
        )
        if resp.status_code == 402:
            return f"**Blocked:** {resp.json()['detail']}"
        resp.raise_for_status()
        data = resp.json()
        st.session_state.order_session_id = data["session_id"]
        st.session_state.order_lines = []
        st.session_state.order_status = "running"
        mode = "dry run — adding to cart" if data.get("dry_run") else "placing full order"
        return f"Order session started ({mode}) — watch the panel on the right."
    except httpx.HTTPStatusError as e:
        return f"Order failed ({e.response.status_code}): {e.response.text}"
    except Exception as e:
        return f"Order failed: {e}"


def _trigger_recommendation() -> str:
    mood_history = st.session_state.messages[-TRIGGER_AFTER:]
    try:
        resp = httpx.post(
            f"{BACKEND}/chat",
            json={
                "chat_history": mood_history,
                "budget": str(budget),
                "health_mode": health_mode,
                "health_mode_enabled": health_mode_enabled,
                "is_veg": is_veg,
                "location": location or None,
                "cuisine": cuisine or None,
            },
            timeout=60,
        )
        resp.raise_for_status()
        d = resp.json()
        st.session_state.last_decision = d
        veg_tag = " (Veg)" if is_veg else ""
        return (
            f"**Mood detected:** {d['mood'].capitalize()}\n\n"
            f"**Recommendation:** {d['dish']}{veg_tag}\n\n"
            f"**Why:** {d['reason']}"
        )
    except Exception as e:
        st.session_state.last_decision = None
        return f"Couldn't read your mood: {e}"


@st.fragment(run_every=2)
def _order_panel() -> None:
    """Right panel — auto-refreshes every 2s via st.fragment."""
    if not st.session_state.order_session_id:
        return

    # Poll backend for latest lines
    try:
        resp = httpx.get(
            f"{BACKEND}/order-session/{st.session_state.order_session_id}", timeout=5
        )
        resp.raise_for_status()
        data = resp.json()
        st.session_state.order_lines = data["lines"]
        st.session_state.order_status = data["status"]
    except Exception:
        pass

    status = st.session_state.order_status
    lines = st.session_state.order_lines

    header_label = {
        "running": "Order in progress...",
        "done":    "Order complete",
        "error":   "Order error",
    }.get(status, "Order session")

    st.subheader(header_label)

    panel = st.container(height=460, border=True)
    with panel:
        if lines:
            for line in lines:
                st.markdown(line)
        else:
            st.caption("Waiting for Claude...")

    # Reply form — shown when running OR done (done = that turn ended, task may still need input)
    if status in ("running", "done"):
        with st.form("order_reply", clear_on_submit=True):
            reply_text = st.text_input("Reply to Claude", placeholder="e.g. UPI, or 1")
            if st.form_submit_button("Send", use_container_width=True):
                if reply_text.strip():
                    try:
                        httpx.post(
                            f"{BACKEND}/order-session/{st.session_state.order_session_id}/reply",
                            json={"text": reply_text.strip()},
                            timeout=5,
                        )
                    except Exception as e:
                        st.error(f"Send failed: {e}")
                st.rerun()

    if st.button("Close panel", use_container_width=True):
        st.session_state.order_session_id = None
        st.session_state.order_lines = []
        st.session_state.order_status = None
        st.rerun()


# ── Layout: left = chat, right = order panel ─────────────────────────────────
chat_col, order_col = st.columns([2, 1])


# ── Right panel ──────────────────────────────────────────────────────────────
with order_col:
    _order_panel()

# ── Left panel: chat ──────────────────────────────────────────────────────────
with chat_col:
    st.title("🍽️ MoodBite")
    st.caption("Chat freely — I'll pick up on your mood and suggest food.")

    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    # Confirm button
    if not AUTO_ORDER and st.session_state.last_decision:
        d = st.session_state.last_decision
        st.info(f"Ready to order **{d['dish']}** — Claude will find the best restaurant on Zomato.")
        if st.button("Confirm order"):
            with st.spinner("Starting order session..."):
                reply = _post_order(d)
            st.session_state.messages.append({"role": "assistant", "content": reply})
            st.session_state.last_decision = None
            st.rerun()

    user_input = st.chat_input("Tell me how you're feeling...")

    if user_input:
        st.session_state.messages.append({"role": "user", "content": user_input})
        st.session_state.user_msg_count += 1

        with st.chat_message("user"):
            st.markdown(user_input)

        if st.session_state.user_msg_count % TRIGGER_AFTER == 0:
            with st.chat_message("assistant"):
                with st.spinner("Picking up on your mood..."):
                    rec_reply = _trigger_recommendation()
                st.markdown(rec_reply)
            st.session_state.messages.append({"role": "assistant", "content": rec_reply})

            if AUTO_ORDER and st.session_state.last_decision:
                d = st.session_state.last_decision
                with st.chat_message("assistant"):
                    with st.spinner("Starting order session..."):
                        order_reply = _post_order(d)
                    st.markdown(order_reply)
                st.session_state.messages.append({"role": "assistant", "content": order_reply})
                st.session_state.last_decision = None
        else:
            with st.chat_message("assistant"):
                with st.spinner("Thinking..."):
                    reply = _call_message(user_input)
                st.markdown(reply)
            st.session_state.messages.append({"role": "assistant", "content": reply})

        if len(st.session_state.messages) > MAX_HISTORY:
            st.session_state.messages = st.session_state.messages[-MAX_HISTORY:]

        st.rerun()
