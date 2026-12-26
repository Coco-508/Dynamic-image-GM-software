"""Classement des illustrations par jour ou par session de jeu."""

from datetime import timedelta

from .campaign import Illustration

# Au-delà de cette pause entre deux illustrations, on considère une nouvelle session.
# Une partie qui dépasse minuit reste ainsi une seule session.
SESSION_GAP = timedelta(hours=6)

Groups = dict[str, list[Illustration]]


def by_day(illustrations: list[Illustration]) -> Groups:
    """Attend, comme `by_session`, des illustrations de la plus récente à la plus ancienne."""
    groups: Groups = {}
    for illustration in illustrations:
        groups.setdefault(f"{illustration.created_at:%d/%m/%Y}", []).append(illustration)
    return groups


def by_session(illustrations: list[Illustration]) -> Groups:
    sessions: list[list[Illustration]] = []
    for illustration in illustrations:
        if sessions and sessions[-1][-1].created_at - illustration.created_at <= SESSION_GAP:
            sessions[-1].append(illustration)
        else:
            sessions.append([illustration])
    return {f"Session du {s[-1].created_at:%d/%m/%Y à %H:%M}": s for s in sessions}
