"""Round-robin pairing generation — who plays whom, in what order.

Deliberately separate from date assignment. This half is pure combinatorics:
deterministic, fast, and correct by construction. The calendar half is the
search problem. Keeping them apart means the solver can shuffle dates freely
without ever risking an invalid tournament.

The circle method (Berger tables) pairs n teams over n-1 rounds: fix one team,
rotate the rest. For odd n a bye slot is added, and the team drawn against it
sits that round out. The second leg is drawn as the mirror of the first with
home and away reversed, so "everyone meets once before anyone meets twice"
holds by construction. The mirrored round order is only where a solver starts:
it may reorder rounds within a leg (#185).
"""

from __future__ import annotations

import random

from ..model.schema import Fixture


def circle_method_rounds(teams: list[str]) -> list[list[tuple[str, str]]]:
    """Single round-robin pairings: `rounds[i]` is a list of (home, away).

    Home/away here is provisional — `assign_home_away` rewrites it to minimise
    breaks. What this guarantees is the pairing structure: every team meets
    every other exactly once, and appears at most once per round.
    """
    if len(teams) < 2:
        return []

    roster = list(teams)
    bye: str | None = None
    if len(roster) % 2 == 1:
        bye = "__bye__"
        roster.append(bye)

    n = len(roster)
    fixed, rotating = roster[0], roster[1:]

    rounds: list[list[tuple[str, str]]] = []
    for round_index in range(n - 1):
        pairs: list[tuple[str, str]] = []

        # The fixed team alternates home and away so it does not end up playing
        # every match of the season at one end.
        opponent = rotating[0]
        if round_index % 2 == 0:
            pairs.append((fixed, opponent))
        else:
            pairs.append((opponent, fixed))

        for i in range(1, n // 2):
            a = rotating[i]
            b = rotating[len(rotating) - i]
            if round_index % 2 == 0:
                pairs.append((a, b))
            else:
                pairs.append((b, a))

        if bye is not None:
            pairs = [(h, a) for h, a in pairs if bye not in (h, a)]

        rounds.append(pairs)
        rotating = [rotating[-1]] + rotating[:-1]

    return rounds


def random_round_robin_rounds(teams: list[str], rng: random.Random) -> list[list[tuple[str, str]]]:
    """Single round-robin pairings drawn at random, not from the circle pattern.

    Same guarantees as `circle_method_rounds`. The circle method on 2n teams
    pairs any two rounds into one loop only when 2n-1 is prime, so a league of
    12 never offers a partial move anything to move; a random draw does (#99).
    """
    if len(teams) < 2:
        return []

    roster = list(teams)
    bye: str | None = None
    if len(roster) % 2 == 1:
        bye = "__bye__"
        roster.append(bye)

    # A random round can leave later rounds with no perfect matching among the
    # pairs still unplayed; a fresh attempt is cheaper than backtracking across rounds.
    for _ in range(_DRAW_ATTEMPTS):
        rounds = _random_rounds_once(roster, rng)
        if rounds is not None:
            if bye is not None:
                rounds = [[p for p in pairs if bye not in p] for pairs in rounds]
            return rounds
    raise ValueError(f"no random round robin found for {len(teams)} teams")  # pragma: no cover


_DRAW_ATTEMPTS = 500


def _random_rounds_once(
    roster: list[str], rng: random.Random
) -> list[list[tuple[str, str]]] | None:
    unplayed = {t: {o for o in roster if o != t} for t in roster}
    rounds: list[list[tuple[str, str]]] = []
    for _ in range(len(roster) - 1):
        pairs = _random_matching(roster, unplayed, rng)
        if pairs is None:
            return None
        for a, b in pairs:
            unplayed[a].discard(b)
            unplayed[b].discard(a)
        rounds.append(pairs)
    return rounds


def _random_matching(
    roster: list[str], unplayed: dict[str, set[str]], rng: random.Random
) -> list[tuple[str, str]] | None:
    """A perfect matching of `roster` over still-unplayed pairs, by depth-first
    search from the most constrained team."""
    free = set(roster)
    pairs: list[tuple[str, str]] = []

    def extend() -> bool:
        if not free:
            return True
        team = min(free, key=lambda t: (len(unplayed[t] & free), t))
        options = sorted(unplayed[team] & free)
        rng.shuffle(options)
        free.discard(team)
        for other in options:
            free.discard(other)
            pairs.append((team, other))
            if extend():
                return True
            pairs.pop()
            free.add(other)
        free.add(team)
        return False

    return pairs if extend() else None


def assign_home_away(rounds: list[list[tuple[str, str]]]) -> list[list[tuple[str, str]]]:
    """Rebalance home/away within each round to even out each team's tally.

    The circle method alternates, but its rotation still leaves some teams
    lopsided. Flipping any pairing that brings both teams closer to even is a
    cheap greedy improvement on the raw circle output.

    Only orientation changes, so round-robin validity is preserved.
    """
    balance: dict[str, int] = {}
    for pairs in rounds:
        for home, away in pairs:
            balance.setdefault(home, 0)
            balance.setdefault(away, 0)

    rebalanced: list[list[tuple[str, str]]] = []
    for pairs in rounds:
        round_pairs: list[tuple[str, str]] = []
        for home, away in pairs:
            # balance[t] is home matches minus away matches so far, so the
            # more home-heavy side gives up the fixture.
            if balance[home] > balance[away]:
                home, away = away, home
            balance[home] += 1
            balance[away] -= 1
            round_pairs.append((home, away))
        rebalanced.append(round_pairs)
    return rebalanced


def generate_fixtures(
    competition_id: str,
    teams: list[str],
    rounds_per_pairing: int = 2,
    draw_rng: random.Random | None = None,
) -> list[Fixture]:
    """Full fixture list for a competition, ordered by round.

    For `rounds_per_pairing=2` the second leg is listed as the mirror of the
    first with home and away reversed, so every pair has met once before any
    pair meets twice.
    Higher values keep alternating — odd legs share leg 1's orientation, even
    legs are its mirror.

    That alternation is what keeps an odd `rounds_per_pairing` fair with no
    extra balancing. Each (orientation, mirror) leg pair cancels exactly for
    every team, leaving at most one unpaired leg, which repeats leg 1's
    orientation — already balanced by `assign_home_away`. So a team's home
    total is `(rounds_per_pairing // 2) * (n - 1) + leg_1_home_count`, and
    since `leg_1_home_count` is within 1 of `(n - 1) / 2`, so is the
    season-total split.

    With a `draw_rng` the pairings come from `random_round_robin_rounds`
    instead of the circle method (#99).
    """
    if len(teams) < 2:
        return []

    base = assign_home_away(
        circle_method_rounds(teams)
        if draw_rng is None
        else random_round_robin_rounds(teams, draw_rng)
    )
    rounds_per_leg = len(base)

    fixtures: list[Fixture] = []
    for leg in range(1, rounds_per_pairing + 1):
        reverse = leg % 2 == 0
        for local_round, pairs in enumerate(base):
            round_index = (leg - 1) * rounds_per_leg + local_round
            for home, away in pairs:
                if reverse:
                    home, away = away, home
                fixtures.append(
                    Fixture(
                        competition_id=competition_id,
                        home_team=home,
                        away_team=away,
                        leg=leg,
                        round_index=round_index,
                    )
                )
    return fixtures


def fixtures_by_round(fixtures: list[Fixture]) -> dict[int, list[Fixture]]:
    grouped: dict[int, list[Fixture]] = {}
    for fixture in fixtures:
        grouped.setdefault(fixture.round_index, []).append(fixture)
    return grouped


def swap_teams(fixtures: list[Fixture], team_a: str, team_b: str) -> list[Fixture]:
    """Return a copy with two teams exchanged throughout.

    A relabelling, so the result is always a valid round-robin, but it
    relocates both teams' entire seasons — the highest-leverage move the local
    search has.
    """
    swapped: list[Fixture] = []
    for fixture in fixtures:
        home = _swap(fixture.home_team, team_a, team_b)
        away = _swap(fixture.away_team, team_a, team_b)
        swapped.append(fixture.model_copy(update={"home_team": home, "away_team": away}))
    return swapped


def _swap(team: str, a: str, b: str) -> str:
    if team == a:
        return b
    if team == b:
        return a
    return team
