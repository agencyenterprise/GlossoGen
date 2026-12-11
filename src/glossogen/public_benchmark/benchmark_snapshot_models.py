"""The published benchmark snapshot: what the public page shows.

A snapshot holds one entry per setting. A setting is a scenario and the knob values
its runs were recorded with. Each setting holds one entry per model, with the runs
that model played and four values averaged over them. A solved round is a round
that the run's scenario recorded as a success: its ``round_success`` per-round
value is 1. A value is ``None`` when
nothing measured it, never ``0``.
"""

from datetime import datetime

from pydantic import BaseModel
from pydantic_ai.settings import ThinkingLevel


class SettingKnob(BaseModel):
    """One knob whose value tells a setting apart from the scenario's other settings.

    ``value`` is the knob's recorded value as JSON text, such as ``150`` or ``"text"``.
    """

    name: str
    value: str


class PublishedRun(BaseModel):
    """One run on the benchmark, and how many of its judged rounds the team solved."""

    run_id: str
    rounds_solved: int
    rounds_judged: int


class ModelResult(BaseModel):
    """One model's runs in one setting, and the values averaged over them.

    ``model`` and ``provider`` are what the runs recorded. ``display_name`` and
    ``maker`` come from the model catalog's display-name table; a model missing
    from it has its id as ``display_name`` and no ``maker``.

    ``round_success`` is the mean over the runs of the fraction of judged rounds
    solved. ``mean_chars_per_round`` is the mean over the runs of each run's
    ``mean_chars_per_round`` score. ``mean_chars_per_message`` is the mean of the
    ``mean_chars_per_message`` scores of the runs that have one, since a run whose
    channel carried no message has none. ``chars_per_solved_round`` is the mean of
    the characters sent per round over every round the team solved, in any of the
    runs; it is ``None`` when the team solved no round.
    """

    model: str
    provider: str
    display_name: str
    maker: str | None
    thinking: ThinkingLevel | None
    runs: list[PublishedRun]
    round_success: float | None
    mean_chars_per_message: float | None
    mean_chars_per_round: float | None
    chars_per_solved_round: float | None


class BenchmarkSetting(BaseModel):
    """One scenario at one set of knob values, and every model that played it.

    ``setting_knobs`` lists the knobs whose values differ between this scenario's
    settings in the snapshot, so it is empty when the scenario has one setting.
    ``title`` names the scenario and those knobs in words.
    """

    scenario_name: str
    title: str
    setting_knobs: list[SettingKnob]
    models: list[ModelResult]


class BenchmarkSnapshot(BaseModel):
    """Everything the public benchmark page shows.

    ``glossogen_commit`` is the git commit every published run recorded in its
    ``simulation_started`` event.
    """

    title: str
    published_at: datetime
    glossogen_commit: str
    settings: list[BenchmarkSetting]

    def lists_run(self, run_id: str) -> bool:
        """Return whether ``run_id`` is one of the snapshot's runs."""
        for setting in self.settings:
            for model in setting.models:
                for run in model.runs:
                    if run.run_id == run_id:
                        return True
        return False
