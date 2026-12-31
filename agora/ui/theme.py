"""Ancient Greek visual identity for the Agora terminal interface.

Palette: obsidian night, Pentelic marble, Athenian bronze & gold, Aegean teal,
laurel olive, Attic terracotta and Delphic violet. Only typographic symbols
and Greek letters are used — no pictographic emojis.
"""

BG = "#0b0e14"
PANEL = "#111621"
PANEL_ALT = "#161d2b"
BORDER = "#272f40"
BRONZE = "#d4a056"
GOLD = "#f2c572"
BRONZE_DEEP = "#7d5c31"
AEGEAN = "#63b8b2"
LAUREL = "#93c47d"
TERRA = "#e0765b"
MARBLE = "#e8e1d2"
DIM = "#949bb0"
MUTED = "#636b80"
ORACLE = "#b9a5ea"

SPINNER = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]

# Mythic phases shown in the live status bar while the turn runs.
PHASE_VERBS = [
    "Consulting the Delphic Oracle",
    "Reading the bronze tablets",
    "Seeking omens in the codebase",
    "Weighing arguments in the Assembly",
    "Polishing marble arguments",
    "Listening to the Muses",
]

TOOL_ICONS = {
    "Read": "◈",
    "Glob": "⌖",
    "Grep": "⌖",
    "Edit": "✎",
    "Write": "✎",
    "MultiEdit": "✎",
    "Bash": "ϟ",
    "Forge": "Φ",
    "Talos": "Ψ",
    "TodoWrite": "≡",
    "ToolLoad": "⤓",
    "TestRun": "⚖",
    "SyntaxCheck": "✓",
    "HttpRequest": "⇄",
    "HttpBatch": "⇄",
    "WebFetch": "⇩",
    "GitDiff": "±",
    "JsonQuery": "⧉",
    "FindSymbol": "⌕",
    "ImageStats": "▦",
    "ViewImage": "◉",
    "ProcessStart": "▶",
    "ProcessLogs": "▤",
    "ProcessStop": "■",
    "SqliteQuery": "⛁",
    "BlenderRun": "⬢",
    "BlenderInspect": "⬡",
    "BlenderRender": "◐",
    "GodotRun": "◆",
    "GodotCheck": "◇",
}

# Tool categories drive the accent colour of a tool card in the TUI.
TOOL_GROUPS = {
    "read": ("Read", "Glob", "Grep", "FindSymbol", "JsonQuery", "GitDiff", "ImageStats", "ViewImage",
             "SyntaxCheck", "ProcessLogs", "BlenderInspect", "BlenderRender", "WebFetch"),
    "write": ("Edit", "Write", "MultiEdit"),
    "run": ("Bash", "TestRun", "HttpRequest", "HttpBatch", "ProcessStart", "ProcessStop",
            "SqliteQuery", "BlenderRun", "GodotRun", "GodotCheck"),
    "meta": ("Forge", "Talos", "TodoWrite", "ToolLoad"),
}


def tool_group(name: str) -> str:
    for group, names in TOOL_GROUPS.items():
        if name in names:
            return group
    return "meta"


def tool_icon(name: str) -> str:
    if name in TOOL_ICONS:
        return TOOL_ICONS[name]
    return "✦"


def meander_rule(char_left: str = "╞", char_right: str = "╡", width: int = 56) -> str:
    inner = max(8, width - 2)
    segment = "══✦"
    body = (segment * ((inner // len(segment)) + 2))[: inner - 2]
    return char_left + body + "══" + char_right


CSS_TEMPLATE = """
* {
    scrollbar-size: 1 1;
    scrollbar-color: __BRONZE_DEEP__ __BG__;
    scrollbar-background: __BG__;
}

App {
    background: __BG__;
    color: __MARBLE__;
}

#topbar {
    dock: top;
    height: 3;
    padding: 0 2;
    background: __PANEL__;
    border-bottom: double __BRONZE_DEEP__;
    color: __MARBLE__;
}

#transcript {
    height: 1fr;
    background: __BG__;
    padding: 1 2 0 2;
    overflow-y: auto;
}

HeroCard {
    height: auto;
    margin: 0 0 1 0;
    padding: 1 3;
    background: __PANEL__;
    border: double __BRONZE__;
    color: __MARBLE__;
}

UserPrompt {
    height: auto;
    margin: 1 0 1 0;
    padding: 1 2;
    background: __PANEL_ALT__;
    border-left: wide __BRONZE__;
    color: __MARBLE__;
}

NoticePanel {
    height: auto;
    margin: 0 0 1 0;
    padding: 0 2;
    border-left: tall __AEGEAN__;
    color: __MARBLE__;
}

NoticePanel.tone-gold {
    border-left: tall __GOLD__;
}

NoticePanel.tone-error {
    border-left: tall __TERRA__;
}

AssistantBlock {
    height: auto;
    margin: 0 0 1 0;
    padding: 0 1;
    background: transparent;
}

.role-label {
    height: 1;
    color: __AEGEAN__;
    text-style: bold;
    margin-bottom: 0;
}

.role-label.archon {
    color: __GOLD__;
}

ThoughtBlock {
    height: auto;
    margin: 0 0 1 2;
    padding: 0 2;
    background: __PANEL__;
    border-left: tall __ORACLE__;
    color: __DIM__;
}

AssistantBlock Markdown {
    height: auto;
    background: transparent;
    padding: 0;
    margin: 0;
}

ToolCard {
    height: auto;
    margin: 0 0 1 3;
    padding: 0;
    background: __PANEL__;
    border-left: wide __BRONZE__;
}

ToolCard.ok {
    border-left: wide __LAUREL__;
}

ToolCard.err {
    border-left: wide __TERRA__;
}

ToolCard #tc-head {
    height: auto;
    padding: 0 2;
    background: __PANEL_ALT__;
    color: __MARBLE__;
}

ToolCard #tc-body {
    height: auto;
    max-height: 15;
    overflow-y: auto;
    padding: 0 2;
    color: __DIM__;
}

ToolCard.expanded #tc-body {
    max-height: 32;
    color: __MARBLE__;
}

#dock {
    dock: bottom;
    height: auto;
    background: __PANEL__;
    border-top: double __BRONZE_DEEP__;
}

#slash-menu {
    height: auto;
    max-height: 9;
    margin: 0 2;
    background: __PANEL_ALT__;
    border: round __BRONZE__;
    color: __MARBLE__;
    display: none;
}

#slash-menu OptionList {
    background: __PANEL_ALT__;
    color: __MARBLE__;
    height: auto;
    max-height: 8;
}

#slash-menu OptionList > .option-list--option-highlighted,
#slash-menu OptionList:focus > .option-list--option-highlighted {
    background: __BRONZE__ !important;
    color: __BG__ !important;
    text-style: bold;
}

#statusbar {
    height: 1;
    padding: 0 2;
    background: __PANEL__;
    color: __DIM__;
}

#input-row {
    height: auto;
    padding: 0 1 0 2;
    background: __PANEL__;
}

#prompt-sigil {
    width: 3;
    height: 3;
    content-align: center middle;
    color: __GOLD__;
    text-style: bold;
}

#composer {
    width: 1fr;
    height: auto;
    min-height: 3;
    max-height: 9;
    background: __PANEL_ALT__;
    color: __MARBLE__;
    border: round __BRONZE_DEEP__;
    padding: 0 1;
}

#composer:focus {
    border: round __BRONZE__;
}

#keybar {
    height: 1;
    padding: 0 2;
    background: __BG__;
    color: __MUTED__;
}

/* Modal screens: bronze temple tablets */
ModalScreen {
    align: center middle;
    background: __BG__ 70%;
}

#modal-box {
    width: 78%;
    max-width: 96;
    height: auto;
    max-height: 85%;
    padding: 1 3;
    background: __PANEL__;
    border: double __BRONZE__;
}

#modal-box.talos {
    border: double __GOLD__;
    background: #16130d;
}

#modal-title {
    height: auto;
    text-style: bold;
    color: __GOLD__;
    margin-bottom: 1;
}

#modal-sub {
    height: auto;
    color: __DIM__;
    margin-bottom: 1;
}

#modal-body {
    height: auto;
    max-height: 22;
    overflow-y: auto;
    padding: 1 2;
    background: __PANEL_ALT__;
    border-left: wide __TERRA__;
    color: __MARBLE__;
    margin-bottom: 1;
}

#modal-filter {
    height: 3;
    background: __PANEL_ALT__;
    border: round __BRONZE_DEEP__;
    color: __MARBLE__;
    margin-bottom: 1;
}

#modal-list {
    height: auto;
    max-height: 16;
    background: __PANEL_ALT__;
    border: round __BRONZE_DEEP__;
    margin-bottom: 1;
}

#modal-list > .option-list--option-highlighted,
#modal-list:focus > .option-list--option-highlighted {
    background: __BRONZE__ !important;
    color: __BG__ !important;
}

#modal-keys {
    height: auto;
    color: __DIM__;
}
#tb-left {
    width: auto;
    padding-right: 2;
}
#tb-right {
    width: 1fr;
    text-align: right;
}
"""
