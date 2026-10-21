"""Public candidate inspection never exposes credentials or invokes a model."""
from types import SimpleNamespace
from unittest.mock import MagicMock

from iris.llm.service import LLMService


def test_routing_candidates_respect_chain_and_redact_credentials():
    service = object.__new__(LLMService)
    provider = MagicMock()
    service._provider = provider
    provider._router.route.return_value = SimpleNamespace(matched_rule="image-rule")
    provider._build_fallback_chain.return_value = [
        ("adv", "a", {"model": "vision", "provider": "test", "multimodal": True,
                      "api_key": "secret", "api_base_url": "private-url"}),
        ("adv", "text", {"multimodal": False}),
        ("adv", "disabled", {"multimodal": True, "enabled": False}),
        ("adv", "a", {"multimodal": True}),
        ("base", "b", {"multimodal": True}),
    ]
    result = service.routing_candidates({"input_type": "multimodal"}, multimodal=True)
    assert [(r["role"], r["model_id"]) for r in result] == [("adv", "a"), ("base", "b")]
    assert "secret" not in str(result)
    assert "private-url" not in str(result)
    assert result[0]["matched_rule"] == "image-rule"
    provider.generate.assert_not_called()
    provider.generate_multimodal.assert_not_called()
