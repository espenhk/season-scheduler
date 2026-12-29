"""Names as a first-time reader meets them: options by their algorithm, competitions in
plain words, and nothing named after a later season (#272)."""

from __future__ import annotations

import re
from dataclasses import replace

from ..model.loader import World
from ..model.schema import Competition

# Solver name -> (full title, short form for the sticky bar, jump button and tables).
SOLVER_TITLES: dict[str, tuple[str, str]] = {
    "local": ("Simulated annealing (local search)", "Simulated annealing"),
    "cpsat": ("Constraint programming (CP-SAT)", "Constraint programming"),
    "local+cpsat": ("Local search, then CP-SAT", "Local search, then CP-SAT"),
    "alns": ("Fix-and-optimise (adaptive large neighbourhood search)", "Fix-and-optimise"),
}

# A solver named at the start of a note, or with an option's number after it.
_OPTION = re.compile(r"(?<![\w+])(local\+cpsat|local|cpsat|alns)(?=:| \d)")
# Code names that are no English word, wherever a note has them.
_ELSEWHERE = {
    "local+cpsat": "Local search, then CP-SAT",
    "cpsat": "CP-SAT",
    "alns": "Fix-and-optimise",
}
_CODE = re.compile(r"(?<![\w+./-])(local\+cpsat|cpsat|alns)(?![\w+])")


def solver_title(solver: str) -> str:
    return SOLVER_TITLES.get(solver, (solver, solver))[0]


def solver_short(solver: str) -> str:
    return SOLVER_TITLES.get(solver, (solver, solver))[1]


def option_titles(solver: str, label: str) -> tuple[str, str]:
    """(title, short title) for an option labelled after its solver ("alns", "cpsat 2");
    any other label stands."""
    if solver not in SOLVER_TITLES or not label.startswith(solver):
        return label, label
    number = label[len(solver) :]
    return solver_title(solver) + number, solver_short(solver) + number


def name_solvers(text: str) -> str:
    """A result note with its solvers by name."""
    text = _OPTION.sub(lambda m: solver_short(m[1]), text)
    return _CODE.sub(lambda m: _ELSEWHERE[m[1]], text)


def competition_tag(competition: Competition) -> str:
    """The short label beside a match, in words: "Champions League qual.", "Cup, women"."""
    women = competition.gender == "women"
    if competition.format == "league":
        return competition.name
    if competition.format == "cup":
        return "Cup, women" if women else "Cup, men"
    if " spring " in competition.name:
        return "Europe, women" if women else "Europe"
    return competition.name.removeprefix("UEFA ").replace("qualifying", "qual.")


def reader_world(world: World) -> World:
    """`world` with each competition's short label in words, and one colour per label;
    only the page reads it."""
    colors: dict[str, str | None] = {}
    competitions = {}
    for key, competition in sorted(world.competitions.items()):
        tag = competition_tag(competition)
        color = colors.setdefault(tag, competition.color)
        competitions[key] = competition.model_copy(update={"short_name": tag, "color": color})
    return replace(world, competitions={key: competitions[key] for key in world.competitions})


def drop_later_editions(html: str, year: int) -> str:
    """A cup or UEFA edition that runs into the next year ("NM Cupen 2027/28") without
    its years."""
    return re.sub(rf" {year}/{(year + 1) % 100:02}(?!\d)", ", next edition", html)
