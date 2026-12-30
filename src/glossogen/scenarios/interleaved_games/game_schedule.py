"""Which game each round of a run plays, and that round's number within the game."""

from typing import NamedTuple

from glossogen.scenarios.interleaved_games.ids import Game


class ScheduledRound(NamedTuple):
    """The game a round plays, and the game's own count of its rounds, from 1."""

    game: Game
    game_round_number: int


class GameSchedule(NamedTuple):
    """The games a run alternates between, in the order they take turns."""

    games: tuple[Game, Game]

    def scheduled_round(self, round_number: int) -> ScheduledRound:
        """Return what the run's ``round_number`` plays."""
        completed_cycles, position = divmod(round_number - 1, len(self.games))
        return ScheduledRound(game=self.games[position], game_round_number=completed_cycles + 1)

    def run_round_number(self, game: Game, game_round_number: int) -> int:
        """Return the run's round that plays ``game`` for the ``game_round_number``-th time."""
        return (game_round_number - 1) * len(self.games) + self.games.index(game) + 1

    def game_round_count(self, game: Game, round_count: int) -> int:
        """Return how many of a run's ``round_count`` rounds play ``game``."""
        return sum(
            1
            for round_number in range(1, round_count + 1)
            if self.scheduled_round(round_number=round_number).game == game
        )
