"""How a metric's name carries the team it scored.

A single-team run reports a metric under its base name, such as
``round_success``. A run with several teams reports one measurement per team,
named ``{base}_{team_id}``, such as ``round_success_team_a``.
"""


def team_metric_name(base: str, team_id: str | None) -> str:
    """Return ``base`` for a single-team measurement, or ``base_{team_id}`` for one team's."""
    if team_id is None:
        return base
    return f"{base}_{team_id}"
