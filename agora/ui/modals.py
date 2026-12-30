"""Bronze-tablet modal screens for Talos seals, pickers and confirmations."""

from __future__ import annotations

from typing import List, Tuple

from rich.text import Text
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.widgets import Input, OptionList, Static
from textual.widgets.option_list import Option

from . import theme


class TalosModal(ModalScreen):
    """Bronze guardian approval tablet.

    Returns True for allow-once, "session" for allow-for-session, False for refuse.
    """

    BINDINGS = [
        ("y", "choose('once')", "Seal once"),
        ("a", "choose('session')", "Seal session"),
        ("n", "choose('no')", "Refuse"),
        ("escape", "choose('no')", "Refuse"),
    ]

    def __init__(self, action: str, reason: str = ""):
        super().__init__()
        self.action_text = action
        self.reason = reason

    def compose(self):
        with Vertical(id="modal-box", classes="talos"):
            yield Static("ΤΑΛΩΣ · THE BRONZE GUARDIAN", id="modal-title")
            yield Static(
                "Talos bars the way. A destructive act demands the bronze seal of the Archon.",
                id="modal-sub",
            )
            body = Text()
            body.append(self.action_text + "\n", style=f"bold {theme.MARBLE}")
            if self.reason:
                body.append("\nReason: " + self.reason, style=theme.DIM)
            yield Static(body, id="modal-body")
            yield Static(
                Text.from_markup(
                    f"[{theme.GOLD}]\\[Y][/] Seal once    "
                    f"[{theme.AEGEAN}]\\[A][/] Seal for this session    "
                    f"[{theme.TERRA}]\\[N][/] or Esc refuse"
                ),
                id="modal-keys",
            )

    def action_choose(self, value: str) -> None:
        if value == "once":
            self.dismiss(True)
        elif value == "session":
            self.dismiss("session")
        else:
            self.dismiss(False)


class ConfirmModal(ModalScreen):
    BINDINGS = [("y", "yes", "Confirm"), ("escape", "no", "Cancel"), ("n", "no", "Cancel")]

    def __init__(self, title: str, body: str):
        super().__init__()
        self.title_text = title
        self.body_text = body

    def compose(self):
        with Vertical(id="modal-box"):
            yield Static(self.title_text, id="modal-title")
            yield Static(self.body_text, id="modal-body")
            yield Static("[Y] Confirm    [N] / Esc Cancel", id="modal-keys")

    def action_yes(self) -> None:
        self.dismiss(True)

    def action_no(self) -> None:
        self.dismiss(False)


class PickerModal(ModalScreen):
    """Filterable bronze tablet list; dismisses with the chosen option id."""

    BINDINGS = [("escape", "cancel", "Close")]

    def __init__(self, title: str, subtitle: str, items: List[Tuple[str, str, str]]):
        """items: list of (option_id, label, description)."""
        super().__init__()
        self.title_text = title
        self.subtitle = subtitle
        self.all_items = items
        self._id_lookup = {}

    def compose(self):
        with Vertical(id="modal-box"):
            yield Static(self.title_text, id="modal-title")
            yield Static(self.subtitle, id="modal-sub")
            yield Input(placeholder="Type to filter…", id="modal-filter")
            yield OptionList(*self._options(self.all_items), id="modal-list")
            yield Static("[Enter] Choose    [Esc] Close", id="modal-keys")

    def on_mount(self) -> None:
        self.query_one("#modal-filter", Input).focus()
        ol = self.query_one("#modal-list", OptionList)
        if self.all_items:
            ol.highlighted = 0

    def _options(self, rows: List[Tuple[str, str, str]]) -> List[Option]:
        opts = []
        for oid, label, desc in rows:
            prompt = Text()
            prompt.append(label, style=f"bold {theme.MARBLE}")
            if desc:
                prompt.append("   " + desc[:70], style=theme.MUTED)
            safe = _safe_opt_id(oid)
            self._id_lookup[safe] = oid
            opts.append(Option(prompt, id=safe))
        return opts

    def on_input_changed(self, event: Input.Changed) -> None:
        q = event.value.strip().lower()
        filtered = [r for r in self.all_items if q in (r[0] + " " + r[1] + " " + r[2]).lower()]
        ol = self.query_one("#modal-list", OptionList)
        ol.clear_options()
        ol.add_options(self._options(filtered))
        if filtered:
            ol.highlighted = 0

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self._pick_highlighted()

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        if event.option.id:
            self.dismiss(self._id_lookup.get(event.option.id, event.option.id))

    def _pick_highlighted(self) -> None:
        ol = self.query_one("#modal-list", OptionList)
        opt = ol.highlighted_option
        if opt is not None and opt.id:
            self.dismiss(self._id_lookup.get(opt.id, opt.id))

    def action_cancel(self) -> None:
        self.dismiss(None)


def _safe_opt_id(raw: str) -> str:
    import hashlib

    digest = hashlib.md5(raw.encode("utf-8")).hexdigest()[:10]
    return f"opt_{digest}"

