"""Which config the evaluation keeps for an agent registered more than once."""

from glossogen.evaluation.metric_core.mid_run_swap_overrides import latest_config_per_agent
from glossogen.model_catalog.provider_catalog import Provider
from glossogen.models.agent_config import AgentConfig
from glossogen.models.agent_model_settings import AgentModelSettings
from glossogen.models.compaction_config import CompactionConfig


def config(agent_id: str, model: str) -> AgentConfig:
    return AgentConfig(
        agent_id=agent_id,
        role_name="Speaker",
        system_prompt="You speak.",
        channel_ids=["link"],
        tool_names=["send_message"],
        model=model,
        provider=Provider.OPENAI,
        compaction=CompactionConfig(),
        model_settings=AgentModelSettings(),
    )


def test_the_last_registration_of_each_agent_wins_in_first_seen_order() -> None:
    kept = latest_config_per_agent(
        agent_configs=[
            config(agent_id="a", model="original"),
            config(agent_id="b", model="only"),
            config(agent_id="a", model="imported"),
        ]
    )
    assert [(c.agent_id, c.model) for c in kept] == [("a", "imported"), ("b", "only")]
