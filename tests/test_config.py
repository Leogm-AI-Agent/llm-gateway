from llm_gateway.config import GatewaySettings, ModelSpec, PurposeRoute


def test_model_spec_defaults():
    spec = ModelSpec(model="m", api_key_env="KEY")
    assert spec.adapter == "openai_compatible"
    assert spec.max_tokens == 4096
    assert spec.rpm_limit is None
    assert spec.quota_markers is None
    assert spec.reasoning is False


def test_purpose_route_defaults():
    route = PurposeRoute(primary="m")
    assert route.fallbacks == []
    assert route.temperature == 0.7
    assert route.top_p == 1.0


def test_from_yaml(tmp_path):
    yaml_path = tmp_path / "gateway.yaml"
    yaml_path.write_text(
        """
redis_url: "redis://localhost:6379/0"
key_prefix: "test"

models:
  primary-model:
    adapter: openai_compatible
    model: some-model
    api_key_env: SOME_API_KEY
    api_base_env: SOME_API_BASE
    max_tokens: 2048
    rpm_limit: 15
    reasoning: true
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
auth_cooldown_seconds: 7200
""",
        encoding="utf-8",
    )

    settings = GatewaySettings.from_yaml(yaml_path)

    assert settings.redis_url == "redis://localhost:6379/0"
    assert settings.key_prefix == "test"
    assert settings.models["primary-model"].model == "some-model"
    assert settings.models["primary-model"].max_tokens == 2048
    assert settings.models["primary-model"].rpm_limit == 15
    assert settings.models["primary-model"].reasoning is True
    assert settings.models["backup-model"].reasoning is False
    assert settings.models["backup-model"].adapter == "openai_compatible"
    assert settings.routing["general"].primary == "primary-model"
    assert settings.routing["general"].fallbacks == ["backup-model"]
    assert settings.routing["general"].temperature == 0.4
    assert settings.structured_max_retries == 1
    assert settings.auth_cooldown_seconds == 7200
