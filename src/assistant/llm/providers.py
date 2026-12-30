"""Turn a catalog entry (provider + model) into a LangChain chat model, ready to call.

Kinds of provider:
  anthropic  built in (langchain-anthropic is installed)
  langchain  any other provider LangChain supports, through init_chat_model: add its package
             (e.g. `pip install langchain-openai`), its key to .env, and a provider row with
             package="langchain_openai", key_env="OPENAI_API_KEY". Nothing in the code changes.
  openai_compatible
             a company AI gateway that speaks the OpenAI format ([llm_gateway] in config.toml):
             langchain-openai pointed at the gateway's address, with the gateway's key from .env
  fake       scripted models for tests and demos (register_fake); they never leave the machine

The provider's own retries are switched off (max_retries=0): the gateway does all retrying itself,
so every try is counted, recorded and follows the user's settings.
"""

import importlib.util

from pydantic import SecretStr

from assistant.llm.errors import NoKey, ProviderUnavailable
from assistant.llm.keys import get_key

KINDS = ("anthropic", "langchain", "openai_compatible", "fake")
PACKAGE_OF = {"anthropic": "langchain_anthropic", "openai_compatible": "langchain_openai"}


class ProviderRegistry:
    def __init__(self):
        self._fakes = {}                          # provider name -> factory(model_id) -> chat model

    def register_fake(self, provider_name: str, factory) -> None:
        self._fakes[provider_name] = factory

    def problem(self, provider: dict) -> tuple[str | None, str | None]:
        """(kind of problem, explanation) - or (None, None) when this provider can be used now."""
        if not provider["enabled"]:
            return "disabled", f"provider {provider['name']!r} is switched off"
        if provider["kind"] == "fake" and provider["name"] not in self._fakes:
            return "not_installed", f"no scripted model registered for {provider['name']!r}"
        package = provider.get("package") or PACKAGE_OF.get(provider["kind"])
        package = None if provider["kind"] == "fake" else package
        if package and importlib.util.find_spec(package) is None:
            return "not_installed", f"package {package!r} is not installed (pip install {package.replace('_', '-')})"
        if provider.get("key_env") and get_key(provider["key_env"]) is None:
            return "no_key", f"{provider['key_env']} is not set: add it to your .env file"
        return None, None

    def build(self, provider: dict, model: dict, settings, streaming: bool = False):
        if provider["kind"] == "fake":
            factory = self._fakes.get(provider["name"])
            if factory is None:
                raise ProviderUnavailable(f"no scripted model registered for {provider['name']!r}")
            return factory(model["id"])
        key = get_key(provider.get("key_env")) if provider.get("key_env") else None
        if provider.get("key_env") and key is None:
            raise NoKey(f"{provider['key_env']} is not set: add it to your .env file")
        if provider["kind"] == "anthropic":
            from langchain_anthropic import ChatAnthropic

            options = {"model_name": model["id"], "api_key": SecretStr(key), "max_retries": 0,
                       "timeout": settings.llm_timeout_seconds, "max_tokens": settings.llm_max_output_tokens,
                       "stream_usage": True}
            if streaming:
                options["stream_chunk_timeout"] = settings.llm_timeout_seconds
            if settings.llm_effort:
                options["effort"] = settings.llm_effort
            return ChatAnthropic(**options)
        if provider["kind"] == "openai_compatible":
            from langchain_openai import ChatOpenAI

            gateway = settings.llm_gateway
            if gateway is None or gateway.name != provider["name"]:
                raise ProviderUnavailable(f"no [llm_gateway] address in config.toml for {provider['name']!r}")
            return ChatOpenAI(model=model["id"], base_url=gateway.base_url, api_key=SecretStr(key) if key else None,
                              max_retries=0, timeout=settings.llm_timeout_seconds,
                              max_tokens=settings.llm_max_output_tokens, stream_usage=True)
        if provider["kind"] == "langchain":
            if provider.get("package") and importlib.util.find_spec(provider["package"]) is None:
                raise ProviderUnavailable(f"package {provider['package']!r} is not installed")
            from langchain.chat_models import init_chat_model

            options = {"model_provider": provider["name"], "max_retries": 0, "timeout": settings.llm_timeout_seconds,
                       "max_tokens": settings.llm_max_output_tokens}
            if key:
                options["api_key"] = key
            return init_chat_model(model["id"], **options)
        raise ProviderUnavailable(f"unknown provider kind {provider['kind']!r}")
