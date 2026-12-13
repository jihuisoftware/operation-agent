"""Invalidate cached evaluations when the selected model or its endpoint changes."""

import hashlib
import json


def fingerprint(lane):
    from hermes_cli.config import load_config_readonly

    config = load_config_readonly()
    primary = config.get("model") or {}
    auxiliary = config.get("auxiliary") or {}
    route = auxiliary.get(lane) if isinstance(auxiliary, dict) else None
    providers = config.get("providers") or {}
    fields = ("provider", "model", "default", "base_url", "api_mode")

    def record(data):
        if not isinstance(data, dict):
            return data if isinstance(data, str) else None
        return [data.get(k) for k in fields]

    named = []
    for item in (primary, route):
        if isinstance(item, dict) and isinstance(providers, dict):
            named.append(record(providers.get(item.get("provider"))))
    value = [lane, record(primary), record(route), named]
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, default=str).encode()
    ).hexdigest()
