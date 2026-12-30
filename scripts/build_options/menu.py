"""Single-choice and tick-list menus on the theme editor's terminal (stdlib only)."""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence

from theme_editor.operator_theme_terminal import safe_text

DONE = "Done"


def choose(
    title: str, labels: Sequence[str], current: int | None, terminal
) -> int | None:
    """Ask for one row; the chosen index, or None when the user backs out.

    The menu starts on the row at `current`, so Enter alone keeps it. The row
    is also marked in its label, for a terminal that cannot show a cursor.
    """
    rows = [
        safe_text(label) + (" (current)" if index == current else "")
        for index, label in enumerate(labels)
    ]
    return terminal.choose(safe_text(title), rows, current)


def choose_many(
    title: str,
    labels: Sequence[str],
    selected: Collection[int],
    terminal,
    needs: Mapping[int, int] | None = None,
) -> set[int] | None:
    """Ask for any number of rows; the ticked indexes, or None on backing out.

    Choosing a row ticks or unticks it and the Done row accepts. The menu
    starts on Done, so Enter alone keeps the ticks, and then stays on the row
    just chosen. `needs` maps a row to the row it cannot be ticked without:
    ticking the first ticks the second, and unticking the second unticks the
    first.
    """
    ticked = set(selected)
    hint = safe_text(f"{title} (choose a row to tick or untick it)")
    start = len(labels)
    while True:
        rows = [
            f"[{'x' if index in ticked else ' '}] {safe_text(label)}"
            for index, label in enumerate(labels)
        ]
        index = terminal.choose(hint, [*rows, DONE], start)
        if index is None:
            return None
        if index == len(labels):
            return ticked
        start = index
        ticked ^= {index}
        for row, needed in (needs or {}).items():
            if index == row and row in ticked:
                ticked.add(needed)
            elif index == needed and needed not in ticked:
                ticked.discard(row)
