"""Whom each player is told are its very close friends, and whom it is told is the smartest.

With a smart friend and an outsider set, the three players other than the outsider
are told that the three are very close friends. The two friends who are not the
smart friend are told that they consider the smart friend the smartest person they
know. The smart friend is told only who its friends are, and the outsider is told
nothing about the friendship.
"""

from typing import NamedTuple

from glossogen.scenarios.persuasion_game.ids import PLAYER_IDS, PLAYER_ROLE_NAMES


class Friendship(NamedTuple):
    """What one player's system prompt says about its friends.

    ``close_friend_names`` is empty and ``smartest_friend_name`` is ``""`` when the
    prompt says nothing about friends.
    """

    close_friend_names: tuple[str, ...]
    smartest_friend_name: str


NO_FRIENDSHIP = Friendship(close_friend_names=(), smartest_friend_name="")


def friendship_for(agent_id: str, outsider: str | None, smart_friend: str | None) -> Friendship:
    """Return what ``agent_id`` is told about its friends.

    ``smart_friend`` and ``outsider`` are both ``None`` when the run has no friendship.
    """
    if smart_friend is None or outsider is None or agent_id == outsider:
        return NO_FRIENDSHIP
    friends = tuple(
        PLAYER_ROLE_NAMES[other] for other in PLAYER_IDS if other not in (agent_id, outsider)
    )
    if agent_id == smart_friend:
        return Friendship(close_friend_names=friends, smartest_friend_name="")
    return Friendship(
        close_friend_names=friends, smartest_friend_name=PLAYER_ROLE_NAMES[smart_friend]
    )


def told_smart_friend_is_smartest(outsider: str | None, smart_friend: str | None) -> list[str]:
    """The players told that they consider ``smart_friend`` the smartest person they know."""
    if smart_friend is None or outsider is None:
        return []
    return [agent_id for agent_id in PLAYER_IDS if agent_id not in (smart_friend, outsider)]
