"""The chat page.    uv run streamlit run app.py"""
import streamlit as st

from support_platform.agents.chat import Chat
from support_platform.core.config import ROOT, Settings
from support_platform.knowledge.search import build_search
from support_platform.shop.store import Store

LOGO = str(ROOT / "assets" / "logo.svg")
CUSTOMERS = """
- **Mia Jackson, 46227**  \n  4 pending orders
- **Chen Silva, 46281**  \n  4 delivered orders
- **Fatima Anderson, 78786**  \n  1 pending, 2 delivered"""

WELCOME = "Hello! I am the AI assistant of Everyday Store. I can help with orders, returns and questions about the shop."

st.set_page_config(page_title="KNA support", page_icon=LOGO)
cfg = Settings.from_env()


@st.cache_resource
def search():
    return build_search(cfg)


@st.cache_resource
def store():
    """One shop for everybody who opens this page. It is new after a restart."""
    return Store()


def start():
    st.session_state.chat = Chat(cfg, store(), search())
    st.session_state.shown = []


def safe(text: str) -> str:
    return text.replace("$", r"\$")              # Streamlit would read $5 and $9 as a formula


def show(message: dict):
    with st.chat_message(message["who"], avatar=LOGO if message["who"] == "assistant" else ":material/person:"):
        st.markdown(safe(message["text"]))
        if message.get("sources"):
            with st.expander("Sources", icon=":material/article:"):
                for a in message["sources"]:
                    st.markdown(safe(f"**{a['title']}**\n\n{a['text']}"))
        if message.get("steps"):
            with st.expander(f"What the agents did ({len(message['steps'])})", icon=":material/build:"):
                for s in message["steps"]:
                    st.code(f"{s['tool']}({', '.join(f'{k}={v!r}' for k, v in s['args'].items())})\n→ {s['result'][:300]}", wrap_lines=True)
        if message.get("tokens"):
            st.caption(f"{message['tokens']:,} tokens")


if "chat" not in st.session_state:
    start()

with st.sidebar:
    st.image(LOGO, width=48)
    st.title("Everyday Store")
    st.caption("Support by KNA")
    st.button("New chat", on_click=start, icon=":material/add_comment:", width="stretch")
    st.subheader("Customers to try")
    st.markdown(CUSTOMERS)
    st.caption(f"Model: {cfg.model}")

for message in st.session_state.shown or [{"who": "assistant", "text": WELCOME}]:
    show(message)
text = st.chat_input("Write a message")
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
