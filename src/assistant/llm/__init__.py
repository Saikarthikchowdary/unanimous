"""M5: the LLM gateway. Every model call in the app goes through assistant.llm.gateway.Gateway.

Importing this package first switches LangChain's own tracing off (LangSmith). The ground rule is
"only LLM API calls leave the machine": LangChain can send every prompt to an online tracing
service when LANGSMITH_TRACING / LANGCHAIN_TRACING_V2 is set on the computer, so we force it off
here, before any LangChain module is imported. tests/test_llm_network.py checks that nothing else
connects anywhere.
"""

import os

TRACING_SWITCHES = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING", "LANGCHAIN_TRACING_V2")


def tracing_off() -> None:
    for name in TRACING_SWITCHES:
        os.environ[name] = "false"
    os.environ.pop("LANGSMITH_ENDPOINT", None)
    os.environ.pop("LANGCHAIN_ENDPOINT", None)


tracing_off()
