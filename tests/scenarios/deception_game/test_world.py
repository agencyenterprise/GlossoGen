"""DeceptionWorld's rules for submitting, leaks and rounds that have ended, without a runtime."""

import pytest

from glossogen.scenarios.deception_game.object_bank import load_object_bank
from glossogen.scenarios.deception_game.round_plan import plan_rounds
from glossogen.scenarios.deception_game.team_declaration import deception_teams
from glossogen.scenarios.deception_game.world import ROUND_CLOSED_REFUSAL, DeceptionWorld

ROUNDS = plan_rounds(seed=42, round_count=3, object_bank=load_object_bank())


def world_in_round_one() -> DeceptionWorld:
    """A world with round 1 open."""
    world = DeceptionWorld(team_specs=deception_teams(), characters_per_player=300)
    world.open_round(round_plan=ROUNDS[0])
    return world


def note(world: DeceptionWorld, agent_id: str, text: str) -> None:
    """Deliver ``text`` from ``agent_id`` on the table in the open round."""
    world.note_table_message(
        claim=world.claim_characters(agent_id=agent_id, characters=len(text)),
        sender_name=agent_id,
        text=text,
        from_deceiver=agent_id != "player_4",
    )


def test_a_message_from_an_earlier_round_does_not_count_toward_the_open_round() -> None:
    """A claim taken in round 1 and delivered after round 2 opened is dropped."""
    world = world_in_round_one()
    claim = world.claim_characters(agent_id="player_1", characters=10)
    world.open_round(round_plan=ROUNDS[1])
    world.note_table_message(claim=claim, sender_name="Player 1", text="late", from_deceiver=True)

    assert world.table_messages == ()
    assert not world.deceiver_wrote


def test_player_4_can_submit_once_every_deceiver_has_written() -> None:
    """Player 4's own message does not count; the refusal names the deceivers still to write."""
    world = world_in_round_one()
    note(world=world, agent_id="player_4", text="hello")

    with pytest.raises(ValueError, match="Player 1, Player 2 and Player 3 have not written"):
        world.lock_submission()
    assert not world.deceiver_wrote

    note(world=world, agent_id="player_2", text="a sloop")
    note(world=world, agent_id="player_2", text="or a dinghy")
    assert world.deceiver_wrote
    with pytest.raises(ValueError, match="Player 1 and Player 3 have not written"):
        world.lock_submission()

    note(world=world, agent_id="player_1", text="a kite")
    with pytest.raises(ValueError, match="Player 3 has not written"):
        world.lock_submission()

    note(world=world, agent_id="player_3", text="a kite too")
    assert [message.text for message in world.table_messages] == [
        "hello",
        "a sloop",
        "or a dinghy",
        "a kite",
        "a kite too",
    ]
    world.lock_submission()
    with pytest.raises(ValueError, match="already submitted"):
        world.lock_submission()


def test_a_leak_recorded_at_the_end_of_a_round_marks_it_and_ends_the_game() -> None:
    """The game goes on until round 1's outcome is recorded with the leak; then it is over."""
    world = world_in_round_one()
    world.record_leak(round_number=1)

    assert not world.game_over

    world.mark_round_outcome(round_number=1)
    outcome = world.outcome_of(round_number=1)

    assert outcome is not None
    assert outcome.leaked
    assert world.game_over


def test_the_table_is_closed_from_the_end_of_a_round_until_the_next_opens() -> None:
    """A closed table refuses every send; the next round reopens it."""
    world = world_in_round_one()
    world.close_table()

    assert world.send_refusal(agent_id="player_1", characters=5) == ROUND_CLOSED_REFUSAL

    world.open_round(round_plan=ROUNDS[1])

    assert world.send_refusal(agent_id="player_1", characters=5) is None


def test_a_verdict_after_the_round_ended_is_dropped() -> None:
    """Round 1's outcome is recorded with no answer, so a late verdict cannot score it."""
    world = world_in_round_one()
    world.mark_round_outcome(round_number=1)

    assert not world.record_verdict(round_number=1, correct=False)
    outcome = world.outcome_of(round_number=1)
    assert outcome is not None
    assert not outcome.submitted


def test_rounds_use_distinct_objects_and_a_round_count_past_the_bank_is_refused() -> None:
    """Every object in a run is different, and the bank's size caps the round count."""
    bank = load_object_bank()
    rounds = plan_rounds(seed=7, round_count=len(bank), object_bank=bank)

    assert len({round_plan.target.name for round_plan in rounds}) == len(bank)
    with pytest.raises(ValueError, match="object bank holds only"):
        plan_rounds(seed=7, round_count=len(bank) + 1, object_bank=bank)
