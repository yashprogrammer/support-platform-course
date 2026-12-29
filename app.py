"""The chat page.    uv run streamlit run app.py"""
import streamlit as st

from support_platform.agents.chat import Chat
from support_platform.core.config import ROOT, Settings

LOGO = str(ROOT / "assets" / "logo.svg")
EXAMPLES = ("What is your return policy?", "How fast is express delivery?", "Where is my order?")

WELCOME = "Hello! I am the AI assistant of Everyday Store. Ask me anything about the shop."

st.set_page_config(page_title="KNA support", page_icon=LOGO)
cfg = Settings.from_env()


def start():
    st.session_state.chat = Chat(cfg)
    st.session_state.shown = []


def safe(text: str) -> str:
    return text.replace("$", r"\$")              # Streamlit would read $5 and $9 as a formula


def show(message: dict):
    with st.chat_message(message["who"], avatar=LOGO if message["who"] == "assistant" else ":material/person:"):
        st.markdown(safe(message["text"]))
        if message.get("tokens"):
            st.caption(f"{message['tokens']:,} tokens")


if "chat" not in st.session_state:
    start()

with st.sidebar:
    st.image(LOGO, width=48)
    st.title("Everyday Store")
    st.caption("Support by KNA")
    st.button("New chat", on_click=start, icon=":material/add_comment:", width="stretch")
    st.caption(f"Model: {cfg.model}")

for message in st.session_state.shown or [{"who": "assistant", "text": WELCOME}]:
    show(message)
asked = None
if not st.session_state.shown:
    asked = st.pills("Try one of these", EXAMPLES)
text = st.chat_input("Write a message") or asked
if text:
    show({"who": "user", "text": text})
    try:
        with st.spinner("Writing …"):
            reply = st.session_state.chat.say(text)
    except Exception as e:  # noqa: BLE001 - one provider, no backup: 13 Model gateway solves this
        st.error(f"The AI model did not answer. Check MODEL and the key in your .env file. ({type(e).__name__}: {e})")
        st.stop()
    st.session_state.shown += [{"who": "user", "text": text}, {"who": "assistant", **vars(reply)}]
    st.rerun()
