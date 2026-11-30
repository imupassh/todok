"""Shared moderation hooks; developer 2 can replace the default checker."""


def nickname_is_banned(nickname: str) -> bool:
    # Keep the interface stable until the shared banned-word service is delivered.
    return False
