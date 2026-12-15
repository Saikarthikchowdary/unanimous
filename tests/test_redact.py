from assistant.redact import MASK, redact, redact_text, register_secret, shorten
from tests.conftest import FAKE_KEY


def test_values_under_sensitive_names_are_masked():
    data = {"api_key": "abc123", "Authorization": "xyz", "title": "Flight to Delhi"}
    assert redact(data) == {"api_key": MASK, "Authorization": MASK, "title": "Flight to Delhi"}


def test_harmless_names_that_contain_key_letters_are_kept():
    assert redact({"keyword": "budget", "monkey": "banana"}) == {"keyword": "budget", "monkey": "banana"}


def test_key_shaped_text_is_masked_anywhere():
    text = f"calling with {FAKE_KEY} and header Bearer abc.def-123"
    cleaned = redact_text(text)
    assert FAKE_KEY not in cleaned
    assert "abc.def-123" not in cleaned


def test_registered_secret_is_masked_even_without_a_pattern():
    register_secret("my-local-token-9f8e7d")
    assert redact_text("token is my-local-token-9f8e7d ok") == f"token is {MASK} ok"


def test_nested_structures_are_cleaned():
    data = {"outer": [{"password": "p"}, f"text {FAKE_KEY}"]}
    assert redact(data) == {"outer": [{"password": MASK}, f"text {MASK}"]}


def test_long_text_is_shortened_with_a_count():
    assert shorten("x" * 310, limit=300).endswith("...(+10 chars)")
    assert shorten("short") == "short"
