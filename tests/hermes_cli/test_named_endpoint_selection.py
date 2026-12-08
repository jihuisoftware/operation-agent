from unittest.mock import Mock

from hermes_cli.config import get_compatible_custom_providers
from hermes_cli.model_switch import list_authenticated_providers
from hermes_cli.web_models import CustomEndpointUpdate
from hermes_cli.web_routers.config_env import _write_custom_endpoint


def test_named_endpoint_keeps_its_identity_from_save_to_picker(monkeypatch):
    model = "DeepSeek-V4.1-Flash-1017"
    endpoint = "https://relay.example/v1"
    cfg = {"providers": {"deepseek": {"key_env": "RELAY_TEST_KEY"}}}
    monkeypatch.setenv("RELAY_TEST_KEY", "custom-test-key")

    probe = Mock(return_value={"accepted": True, "recognized": True})
    monkeypatch.setattr("hermes_cli.models_validate.validate_requested_model", probe)
    monkeypatch.setattr("agent.models_dev.fetch_models_dev", dict)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "native-test-key")
    _write_custom_endpoint(cfg, CustomEndpointUpdate(name="deepseek", base_url=endpoint,
                           model=model, models=[model], discover_models=False, make_default=True))
    probe.assert_called_once()
    assert probe.call_args.args == (model, "custom:deepseek")
    assert probe.call_args.kwargs["api_key"] == "custom-test-key"
    assert probe.call_args.kwargs["base_url"] == endpoint
    assert (cfg["model"]["provider"], cfg["model"]["default"], cfg["model"]["base_url"]) == (
        "custom:deepseek", model, endpoint)
    rows = list_authenticated_providers(current_provider=cfg["model"]["provider"],
        current_base_url=endpoint, current_model=model, user_providers=cfg["providers"],
        custom_providers=get_compatible_custom_providers(cfg), non_blocking_catalogs=True,
        probe_custom_providers=False)
    native = next(row for row in rows if row["slug"] == "deepseek")
    custom = next(row for row in rows if row["slug"] == "custom:deepseek")
    assert custom["is_current"] and custom["models"] == [model]
    assert not native["is_current"] and model not in native["models"]
