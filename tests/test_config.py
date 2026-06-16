from llm_gateway.config import GatewaySettings, ModelSpec, PurposeRoute


def test_defaults():
    spec = ModelSpec(model="m", api_key_env="KEY")
    assert spec.adapter == "openai_compatible"
    assert spec.max_tokens == 4096

    route = PurposeRoute(primary="m")
    assert route.fallbacks == []
    assert route.temperature == 0.7
    assert route.top_p == 1.0


def test_from_yaml(tmp_path):
    yaml_path = tmp_path / "gateway.yaml"
    yaml_path.write_text(
        """
models:
  primary-model:
    adapter: openai_compatible
    model: some-model
    api_key_env: SOME_API_KEY
    api_base_env: SOME_API_BASE
    max_tokens: 2048
  backup-model:
    model: backup
    api_key_env: BACKUP_API_KEY

routing:
  general:
    primary: primary-model
    fallbacks: [backup-model]
    temperature: 0.4
    top_p: 0.9

default_purpose: general
structured_max_retries: 1
fallback_cooldown_seconds: 15
""",
        encoding="utf-8",
    )

    settings = GatewaySettings.from_yaml(yaml_path)

    assert settings.models["primary-model"].model == "some-model"
    assert settings.models["primary-model"].max_tokens == 2048
    assert settings.models["backup-model"].adapter == "openai_compatible"
    assert settings.routing["general"].primary == "primary-model"
    assert settings.routing["general"].fallbacks == ["backup-model"]
    assert settings.routing["general"].temperature == 0.4
    assert settings.structured_max_retries == 1
    assert settings.fallback_cooldown_seconds == 15
