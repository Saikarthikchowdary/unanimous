"""A company AI gateway in the OpenAI format ([llm_gateway] in config.toml).

A pretend gateway runs on 127.0.0.1, so these tests need no internet and no real key."""

import json
import threading
import tomllib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from langchain_core.messages import HumanMessage

from assistant.settings import Settings

KEY = "gw-test-key-0123456789"
OPUS = "@anthropic/claude-opus-5-5"
HAIKU = "@anthropic/claude-haiku-5-5"


@pytest.fixture
def fake_gateway():
    seen = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append({"path": self.path, "auth": self.headers.get("Authorization"), "body": body})
            usage = {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100}
            if body.get("stream"):
                chunks = [
                    {"choices": [{"index": 0, "delta": {"role": "assistant", "content": "Hello from "}}]},
                    {"choices": [{"index": 0, "delta": {"content": "the gateway"}, "finish_reason": "stop"}]},
                    {"choices": [], "usage": usage},
                ]
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                for chunk in chunks:
                    chunk.update(id="c1", object="chat.completion.chunk", created=0, model=body["model"])
                    self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.write(b"data: [DONE]\n\n")
                return
            reply = {"id": "c1", "object": "chat.completion", "created": 0, "model": body["model"],
                     "choices": [{"index": 0, "finish_reason": "stop",
                                  "message": {"role": "assistant", "content": "Hello from the gateway"}}],
                     "usage": usage}
            data = json.dumps(reply).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}/v1", seen
    server.shutdown()
    server.server_close()


def gateway_settings(base_url="https://ai-gateway.example.com/v1"):
    return {"llm_gateway": {"base_url": base_url, "key_env": "LLM_GATEWAY_API_KEY", "models": [OPUS, HAIKU]},
            "llm_summary_model": HAIKU, "llm_fallback_order": [HAIKU]}


def test_example_config_gateway_block_parses_when_uncommented():
    text = (Path(__file__).parents[1] / "config.example.toml").read_text(encoding="utf-8")
    block = text[text.index("# [llm_gateway]"):]
    uncommented = "\n".join(line.removeprefix("# ") for line in block.splitlines())
    Settings(**tomllib.loads(uncommented))


def test_gateway_models_join_the_catalog_and_become_the_default(make_api, monkeypatch):
    monkeypatch.setenv("LLM_GATEWAY_API_KEY", KEY)
    api = make_api(**gateway_settings())
    catalog = api.services.catalog
    assert catalog.llm.provider("gateway")["kind"] == "openai_compatible"
    opus = catalog.llm.model(OPUS)
    assert (opus["tier"], opus["input_price"], opus["output_price"]) == (4, "4", "20")   # copied from Opus 5.5
    assert catalog.default_model() == OPUS            # no ANTHROPIC_API_KEY, so the gateway's copy
    status = api.client.get("/api/v2/status").json()["llm"]
    assert status == {"key_present": True, "key_env": "LLM_GATEWAY_API_KEY", "default_model": OPUS}
    assert api.client.get(f"/api/v2/llm/models/{OPUS}").status_code == 200
    assert KEY not in json.dumps(api.client.get("/api/v2/llm/providers").json())
    catalog.sync_gateway()                            # running again adds nothing
    assert [m["id"] for m in catalog.llm.models("gateway")] == [OPUS, HAIKU]


def test_without_the_gateway_key_the_default_stays(make_api):
    api = make_api(**gateway_settings())
    assert api.services.catalog.default_model() == "claude-opus-5-5"
    assert api.services.catalog.problem(OPUS)[0] == "no_key"


def test_a_call_goes_to_the_gateway_address_with_its_key(make_api, monkeypatch, fake_gateway):
    base_url, seen = fake_gateway
    monkeypatch.setenv("LLM_GATEWAY_API_KEY", KEY)
    api = make_api(**gateway_settings(base_url))
    result = api.services.gateway.invoke([HumanMessage("Say hello")])
    assert result.message.content == "Hello from the gateway"
    assert (result.model, result.provider) == (OPUS, "gateway")
    assert seen[0]["path"] == "/v1/chat/completions"
    assert seen[0]["auth"] == f"Bearer {KEY}" and seen[0]["body"]["model"] == OPUS
    assert float(result.cost_usd) > 0                 # 1000 in + 100 out at Opus 5.5 prices
    pieces = []
    streamed = api.services.gateway.invoke([HumanMessage("Again")], on_chunk=pieces.append)
    assert streamed.message.content == "Hello from the gateway" and pieces


def test_bad_gateway_settings_are_refused():
    with pytest.raises(ValueError):
        Settings(llm_gateway={"base_url": "not a url", "models": [OPUS]})
    with pytest.raises(ValueError):
        Settings(llm_gateway={"base_url": "https://x.example/v1", "key_env": "sk-pasted-key", "models": [OPUS]})
