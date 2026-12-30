"""The catalog of providers and models, the default model, and the checks before a model is used.

Checks before switching to a model (the default, an assistant's model, or one asked for in a request):
  STOP (ModelUnavailable): unknown model, model switched off, provider switched off, provider
        package not installed, provider key missing.
  WARN (ConfirmationRequired unless confirm=true): the new model is a higher tier (stronger) than
        the current one, or its input or output price is at least `llm_warn_price_ratio` times the
        current one's.
"""

import logging
import re
from decimal import Decimal, InvalidOperation

from assistant.llm.keys import get_key
from assistant.llm.providers import KINDS
from assistant.services.errors import ConfirmationRequired, InUse, InvalidInput, ModelUnavailable, NotFound
from assistant.storage import DataValidationError, NotFoundError

MODEL_ID = re.compile(r"^[A-Za-z0-9@._:/-]{1,100}$")
PROVIDER_NAME = re.compile(r"^[a-z0-9_-]{1,40}$")
ENV_NAME = re.compile(r"^[A-Z][A-Z0-9_]{1,99}$")
PRICE_FIELDS = ("input_price", "output_price", "cache_read_price", "cache_write_price")
MODEL_FIELDS = {"display_name", "tier", *PRICE_FIELDS, "long_context", "context_window", "enabled",
                "price_checked_on", "notes"}
ASSISTANT_KEY = "assistant_model:"
logger = logging.getLogger(__name__)


def _price(name: str, value) -> str:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise InvalidInput(f"{name}: not a number: {value!r}") from None
    if not number.is_finite() or number < 0:
        raise InvalidInput(f"{name}: must be 0 or more (US dollars per million tokens)")
    return format(number.normalize(), "f")


def _ratio(new: str, old: str) -> Decimal | None:
    new, old = Decimal(new), Decimal(old)
    if old == 0:
        return None if new == 0 else Decimal("Infinity")
    return new / old


class Catalog:
    def __init__(self, store, registry, settings_provider):
        self.llm = store.llm
        self.registry = registry
        self.settings = settings_provider

    def register_keys(self) -> None:
        """Read every provider's key once, so its exact value is masked everywhere from now on -
        before any text that might contain it is stored or sent."""
        for provider in self.llm.providers():
            if provider.get("key_env"):
                get_key(provider["key_env"])

    def sync_gateway(self) -> list[str]:
        """[llm_gateway] in config.toml: add the gateway and its models to the catalog (at start-up).
        A model whose name ends with a known model's id ("@anthropic/claude-opus-5-5") gets that
        model's tier and prices. If the default model cannot be used (e.g. no ANTHROPIC_API_KEY) and
        the gateway can, the default moves to the gateway's copy of it. Returns the models added."""
        gateway = self.settings().llm_gateway
        if gateway is None:
            return []
        values = {"kind": "openai_compatible", "package": "langchain_openai", "key_env": gateway.key_env}
        provider = self.llm.provider(gateway.name)
        if provider is None:
            self.llm.add_provider({"name": gateway.name, "enabled": True, **values})
        elif provider["kind"] != "openai_compatible":
            logger.warning("[llm_gateway] name %r is already used by another provider; choose another name",
                           gateway.name)
            return []
        elif any(provider.get(key) != value for key, value in values.items()):
            self.llm.update_provider(gateway.name, values)
        known = {m["id"]: m for m in self.llm.models() if m["provider"] != gateway.name}
        added = []
        for model_id in gateway.models:
            if self.llm.model(model_id) is not None:
                continue
            base = known.get(model_id.rsplit("/", 1)[-1])
            if base:
                model = {key: base[key] for key in ("tier", *PRICE_FIELDS, "long_context", "context_window",
                                                    "price_checked_on")}
                model.update(display_name=f"{base['display_name']} (via {gateway.name})",
                             notes=f"prices copied from {base['id']}; check them with your gateway's owner")
            else:
                model = {"tier": 3, "input_price": "0", "output_price": "0", "context_window": 200_000,
                         "display_name": model_id,
                         "notes": "price unknown: set it with PATCH /api/v2/llm/models so costs are counted"}
            self.add_model({"id": model_id, "provider": gateway.name, "enabled": True, **model})
            added.append(model_id)
        current = self.default_model()
        if self.problem(current)[0] is not None:
            same = [m for m in gateway.models if m.rsplit("/", 1)[-1] == current] + list(gateway.models)
            if self.problem(same[0])[0] is None:
                self.llm.set_state("default_model", same[0])
                logger.info("default model %s cannot be used; now %s (through %s)", current, same[0], gateway.name)
        return added

    # ---------------- reading ----------------

    def provider(self, name: str) -> dict:
        provider = self.llm.provider(name)
        if provider is None:
            raise NotFound(f"no provider {name!r}", kind="provider", id=name)
        return provider

    def model(self, model_id: str) -> dict:
        model = self.llm.model(model_id)
        if model is None:
            raise NotFound(f"no model {model_id!r} in the catalog", kind="model", id=model_id)
        return model

    def problem(self, model_id: str) -> tuple[str | None, str | None]:
        """Why this model cannot be used right now: (kind, explanation), or (None, None)."""
        model = self.llm.model(model_id)
        if model is None:
            return "unknown", f"{model_id!r} is not in the catalog"
        if not model["enabled"]:
            return "disabled", f"model {model_id!r} is switched off"
        provider = self.llm.provider(model["provider"])
        kind, text = self.registry.problem(provider)
        if kind == "disabled":
            return "provider_disabled", text
        return kind, text

    def describe_model(self, model: dict) -> dict:
        kind, text = self.problem(model["id"])
        return {**{k: v for k, v in model.items() if k not in ("created_at",)},
                "available": kind is None, "problem": text}

    def describe_provider(self, provider: dict) -> dict:
        kind, text = self.registry.problem(provider)
        key_present = kind != "no_key" if provider.get("key_env") else None
        return {"name": provider["name"], "kind": provider["kind"], "package": provider["package"],
                "key_env": provider["key_env"], "key_present": key_present, "enabled": provider["enabled"],
                "available": kind is None, "problem": text,
                "models": [self.describe_model(m) for m in self.llm.models(provider["name"])]}

    def providers(self) -> list[dict]:
        return [self.describe_provider(p) for p in self.llm.providers()]

    def models(self, provider: str | None = None) -> list[dict]:
        return [self.describe_model(m) for m in self.llm.models(provider)]

    # ---------------- which model? ----------------

    def default_model(self) -> str:
        return self.llm.get_state("default_model") or "claude-opus-5-5"

    def assistant_model(self, assistant: str) -> str | None:
        return self.llm.get_state(ASSISTANT_KEY + assistant)

    def assistant_models(self) -> dict:
        return self.llm.state_items(ASSISTANT_KEY)

    def model_for(self, assistant: str | None, requested: str | None = None) -> tuple[str, str]:
        """The first model to try, and why (shown in the request record: "which model and why")."""
        if requested:
            return requested, "asked for in this request"
        if assistant and self.assistant_model(assistant):
            return self.assistant_model(assistant), f"chosen for the {assistant} assistant"
        return self.default_model(), "the default model"

    def fallback_order(self, first: str) -> list[str]:
        return [m for m in dict.fromkeys(self.settings().llm_fallback_order) if m != first]

    # ---------------- checks ----------------

    def check_switch(self, current: str | None, new: str) -> dict:
        """Errors stop the change; warnings need confirm=true. Nothing is changed here."""
        errors, warnings = [], []
        kind, text = self.problem(new)
        if kind is not None:
            errors.append({"kind": kind, "message": text})
        new_model = self.llm.model(new)
        old_model = self.llm.model(current) if current else None
        if new_model and old_model and new != current:
            if new_model["tier"] > old_model["tier"]:
                warnings.append({"kind": "stronger", "message":
                                 f"{new} is a stronger model than {current} (tier {new_model['tier']} vs "
                                 f"{old_model['tier']}): it usually costs more and can be slower"})
            limit = Decimal(str(self.settings().llm_warn_price_ratio))
            for field, label in (("input_price", "input"), ("output_price", "output")):
                ratio = _ratio(new_model[field], old_model[field])
                if ratio is not None and ratio >= limit:
                    times = "far more" if ratio.is_infinite() else f"{ratio:.1f} times"
                    warnings.append({"kind": "more_expensive", "message":
                                     f"{new} costs {times} as much per {label} token as {current} "
                                     f"(${new_model[field]} vs ${old_model[field]} per million)"})
        return {"from": current, "to": new, "ok": not errors, "errors": errors, "warnings": warnings}

    def require_usable(self, current: str | None, new: str, confirm: bool) -> list[dict]:
        """Raise when the switch must stop, or needs confirming; return the warnings otherwise."""
        check = self.check_switch(current, new)
        if check["errors"]:
            raise ModelUnavailable(f"cannot use {new}: " + "; ".join(e["message"] for e in check["errors"]),
                                   check=check)
        if check["warnings"] and not confirm:
            raise ConfirmationRequired(
                "please confirm: " + "; ".join(w["message"] for w in check["warnings"])
                + ". Send the same request again with confirm=true to go ahead.", check=check)
        return check["warnings"]

    # ---------------- changing the choices ----------------

    def set_default(self, model_id: str, confirm: bool = False) -> dict:
        current = self.default_model()
        warnings = self.require_usable(current, model_id, confirm)
        self.llm.set_state("default_model", model_id)
        return {"default_model": model_id, "previous": current, "warnings": warnings}

    def set_assistant_model(self, assistant: str, model_id: str | None, confirm: bool = False) -> dict:
        current = self.assistant_model(assistant) or self.default_model()
        if model_id is None:
            self.llm.set_state(ASSISTANT_KEY + assistant, None)
            return {"assistant": assistant, "model": None, "uses": self.default_model(), "warnings": []}
        warnings = self.require_usable(current, model_id, confirm)
        self.llm.set_state(ASSISTANT_KEY + assistant, model_id)
        return {"assistant": assistant, "model": model_id, "uses": model_id, "warnings": warnings}

    def _models_in_use(self) -> set[str]:
        return {self.default_model(), *self.assistant_models().values()}

    def _clean_model(self, values: dict, creating: bool) -> dict:
        unknown = set(values) - MODEL_FIELDS - ({"id", "provider"} if creating else set())
        if unknown:
            raise InvalidInput(f"unknown field(s): {sorted(unknown)}")
        clean = dict(values)
        for field in PRICE_FIELDS:
            if field in clean:
                clean[field] = _price(field, clean[field])
        if "tier" in clean and not (isinstance(clean["tier"], int) and 1 <= clean["tier"] <= 5):
            raise InvalidInput("tier: a whole number from 1 (smallest) to 5 (strongest)")
        if "context_window" in clean and not (isinstance(clean["context_window"], int) and clean["context_window"] > 0):
            raise InvalidInput("context_window: a positive whole number of tokens")
        if clean.get("long_context") is not None:
            long_context = dict(clean["long_context"])
            if not isinstance(long_context.get("above_tokens"), int) or long_context["above_tokens"] <= 0:
                raise InvalidInput("long_context.above_tokens: a positive whole number")
            for key in ("input", "output", "cache_read", "cache_write"):
                if key in long_context:
                    long_context[key] = _price(f"long_context.{key}", long_context[key])
            clean["long_context"] = long_context
        return clean

    def add_model(self, values: dict) -> dict:
        if not MODEL_ID.match(str(values.get("id", ""))):
            raise InvalidInput("id: the provider's name for the model, e.g. 'claude-sonnet-5-5'")
        self.provider(values.get("provider", ""))
        clean = self._clean_model(values, creating=True)
        clean.setdefault("cache_read_price", clean["input_price"])
        clean.setdefault("cache_write_price", clean["input_price"])
        clean.setdefault("display_name", clean["id"])
        clean.setdefault("context_window", 200_000)
        try:
            return self.describe_model(self.llm.add_model(clean))
        except DataValidationError as exc:
            raise InvalidInput(str(exc)) from None

    def update_model(self, model_id: str, changes: dict) -> dict:
        self.model(model_id)
        clean = self._clean_model(changes, creating=False)
        if clean.get("enabled") is False and model_id in self._models_in_use():
            raise InUse(f"{model_id} is in use (the default model or an assistant's model); "
                        "choose another model there first, then switch this one off")
        return self.describe_model(self.llm.update_model(model_id, clean))

    def add_provider(self, values: dict) -> dict:
        unknown = set(values) - {"name", "kind", "package", "key_env", "enabled"}
        if unknown:
            raise InvalidInput(f"unknown field(s): {sorted(unknown)}")
        if not PROVIDER_NAME.match(str(values.get("name", ""))):
            raise InvalidInput("name: lower-case letters, digits, '-' or '_' (as LangChain names the provider)")
        if values.get("kind", "langchain") not in KINDS:
            raise InvalidInput(f"kind: one of {list(KINDS)}")
        self._check_env_name(values.get("key_env"))
        clean = {"kind": "langchain", "enabled": True, **values}
        try:
            return self.describe_provider(self.llm.add_provider(clean))
        except DataValidationError as exc:
            raise InvalidInput(str(exc)) from None

    def update_provider(self, name: str, changes: dict) -> dict:
        unknown = set(changes) - {"package", "key_env", "enabled"}
        if unknown:
            raise InvalidInput(f"unknown field(s): {sorted(unknown)}")
        self._check_env_name(changes.get("key_env"))
        try:
            return self.describe_provider(self.llm.update_provider(name, changes))
        except NotFoundError:
            raise NotFound(f"no provider {name!r}", kind="provider", id=name) from None

    @staticmethod
    def _check_env_name(value) -> None:
        # Only the NAME of a variable, never a key: a pasted key here would end up in the database.
        if value is not None and not ENV_NAME.match(str(value)):
            raise InvalidInput("key_env: the NAME of an environment variable, e.g. OPENAI_API_KEY "
                               "(put the key itself in .env, never here)")
