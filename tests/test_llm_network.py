"""Ground rule: only LLM API calls leave the machine. With scripted models, nothing may leave at all:
no tracing service (LangSmith), no telemetry, no model downloads. A socket guard fails the test on
any connection that is not to this computer."""

import re
import socket
import subprocess
import sys

import pytest

from assistant.llm.fake import ToolCall


@pytest.fixture
def no_network(monkeypatch):
    attempts = []
    real_connect = socket.socket.connect

    def guarded_connect(self, address):
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in ("127.0.0.1", "::1", "localhost"):
            attempts.append(address)
            raise OSError(f"test forbids network access to {address}")
        return real_connect(self, address)

    def guarded_getaddrinfo(host, *args, **kwargs):
        if host not in ("127.0.0.1", "::1", "localhost", None):
            attempts.append(host)
            raise OSError(f"test forbids looking up {host}")
        return real_getaddrinfo(host, *args, **kwargs)

    real_getaddrinfo = socket.getaddrinfo
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    yield attempts
    assert attempts == [], f"something tried to reach the network: {attempts}"


def test_a_whole_conversation_with_tools_makes_no_network_connection(llm, no_network, monkeypatch):
    monkeypatch.setenv("LANGSMITH_API_KEY", "lsv2-pretend-key")       # even with a LangSmith key around
    llm.script.add("fake-big", ToolCall("create_task", {"title": "Send the report", "due": "2026-03-10T17:00"}),
                   "Added.")
    answer = llm.client.post("/api/v2/assistants/tasks/chat", json={"message": "remind me to send the report"})
    assert answer.status_code == 200
    llm.client.get(f"/api/v2/conversations/{answer.json()['conversation_id']}")
    llm.client.get("/api/v2/llm/usage")


def test_langchain_tracing_is_forced_off_even_when_the_computer_switches_it_on():
    code = ("import os\n"
            "os.environ['LANGSMITH_TRACING'] = 'true'; os.environ['LANGCHAIN_TRACING_V2'] = 'true'\n"
            "import assistant.llm\n"
            "from langsmith import utils\n"
            "print(utils.tracing_is_enabled(), os.environ['LANGSMITH_TRACING'], os.environ['LANGCHAIN_TRACING_V2'])\n")
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["False", "false", "false"]


def test_only_provider_kinds_that_call_a_model_can_reach_the_internet():
    """The one place a network client is made is ProviderRegistry.build for 'anthropic' and 'langchain'
    providers - the LLM API calls the ground rules allow. Checked by reading the source."""
    from pathlib import Path

    import assistant

    root = Path(assistant.__file__).parent
    network_words = (r"\bhttpx\.", r"\brequests\.", r"urllib\.request", r"socket\.create_connection",
                     r"ChatAnthropic\(", r"init_chat_model\(")
    found = {}
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        hits = [w.replace("\\", "") for w in network_words if re.search(w, text)]
        if hits:
            found[path.relative_to(root).as_posix()] = hits
    assert found == {"llm/providers.py": ["ChatAnthropic(", "init_chat_model("]}
