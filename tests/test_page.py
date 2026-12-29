"""The page itself, clicked through without a browser."""
import pytest
from streamlit.testing.v1 import AppTest

from support_platform.core.config import ROOT


@pytest.fixture
def page(monkeypatch):
    monkeypatch.setenv("MODEL", "fake")
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not app.exception
    return app


def texts(app):
    return [m.markdown[0].value for m in app.chat_message]


def test_ask_and_start_again(page):
    page.chat_input[0].set_value("How long does the warranty last?").run()
    assert len(texts(page)) == 2 and "month" in texts(page)[1]
    page.button[0].click().run()
    assert len(texts(page)) == 1 and "Hello!" in texts(page)[0] and not page.exception


def test_a_broken_model_shows_a_message_and_not_a_crash(page, monkeypatch):
    monkeypatch.setattr(type(page.session_state.chat), "say", lambda *a: 1 / 0)
    page.chat_input[0].set_value("Hello").run()
    assert "did not answer" in page.error[0].value and not page.exception


def test_the_page_shows_what_the_agent_did(page):
    page.chat_input[0].set_value("I am Mia Jackson, zip code 46227. Show me my orders").run()
    assert "#W7807323" in texts(page)[1]
    assert "find_customer(name='Mia Jackson'" in page.expander[-1].code[0].value
