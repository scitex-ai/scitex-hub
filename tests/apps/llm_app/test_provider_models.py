"""The models the setup page offers with an own key exist at their provider."""

import pytest

from apps.infra.llm_app.litellm_import import import_litellm
from apps.infra.llm_app.utils import LLM_PROVIDERS

OFFERED = [
    (provider, info["model_prefix"], model)
    for provider, info in LLM_PROVIDERS.items()
    for model in info["curated_models"] or ()
]


@pytest.mark.parametrize("provider, prefix, model", OFFERED)
def test_an_offered_model_is_known(provider, prefix, model):
    # Arrange
    known = import_litellm().model_cost
    # Act
    entry = known.get(prefix + model) or known.get(model)
    # Assert
    assert entry and entry["litellm_provider"] == provider
