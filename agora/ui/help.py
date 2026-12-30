"""English command reference and Greek-myth glossary for the Agora TUI.

The interface intentionally speaks English with Greek mythological names.
Anyone unfamiliar with a name can read its plain meaning in /help below.
"""

# (command signature, short summary, detailed explanation)
COMMANDS = [
    ("/help", "Show this reference and the myth glossary", "List every slash command and explain all Greek myth names used on screen."),
    ("/model [name]", "Switch the oracle model", "Without an argument, open a model picker listing every model exposed by the current endpoint. With a name, switch immediately."),
    ("/models", "List available models", "Query the endpoint's /models catalogue and mark the model currently in use."),
    ("/resume [session_id]", "Resume a past session", "Open a session picker, or pass a session id (or .jsonl path) to restore its messages, tool history and workspace snapshot."),
    ("/sessions", "List recent sessions", "Show recent session ids, timestamps and opening prompts stored under the agent home."),
    ("/diff", "Inspect workspace changes", "Compare the current project against this session's pre-run snapshot and render unified diffs."),
    ("/rollback [session_id]", "Restore a snapshot", "Undo a session's file modifications and deletions and remove files it created. Prompts for confirmation first."),
    ("/clear", "Begin a fresh assembly", "Start a brand-new session id and empty transcript while keeping the same model, project and provider settings."),
    ("/status", "Session and capital overview", "Show iterations, tool calls, compactions, snapshot coverage, active skills and capital assets."),
    ("/tools", "List exposed tools", "List the built-in, forged and community tools currently callable by the model in this session."),
    ("/skills", "List active disciplines", "Show active skills and learned procedure rules injected into the system prompt."),
    ("/capital", "Open the Capital Book", "Inspect capitalised assets (skills, procedures, tools) and their recorded reuse value."),
    ("/gild", "Run the gilding cycle now", "Mine friction from recent traces and distill repeated lessons into reusable disciplines or tools."),
    ("/touchstone [cmd]", "Test at the Touchstone", "Run the project's test command (default: python3 -m unittest discover -v) and report pass or failure."),
    ("/cancel", "Interrupt the current run", "Equivalent to pressing Esc while the agent is working. Unblocks pending Talos seal prompts."),
    ("/quit or /exit", "Leave the Agora", "Shut down cleanly. Any unfinished tool call pairs are sealed so the session can be resumed later."),
]

GLOSSARY = [
    ("Agora (*ἀγορά*)", "Ancient Greek for 'the assembly / marketplace of ideas'. The name of this agent and its council of tools."),
    ("Archon (*ἄρχων*)", "You. The human owner who issues decrees (tasks) and holds the final seal of authority."),
    ("Delphic Oracle", "The language model you are talking to. Switch it with /model. Tool calls are its instruments in the world."),
    ("Talos (*Τάλως*)", "The bronze guardian of Crete. Dangerous shell commands (recursive rm, git push, sudo, etc.) are refused unless Talos stamps the bronze seal. In this interface Talos asks you directly in a bronze modal: [Y] seal once, [A] seal for the rest of this session, or [N] / Esc refuse. In plain line mode it asks at a text prompt: y / a / N."),
    ("Touchstone (Lapis Lydius)", "In goldsmithing, a dark stone used to test whether gold is real. In Agora, a newly forged tool must pass a live smoke test on example arguments before it may be used. The /touchstone command runs your project's test suite the same way."),
    ("Gilding / Chrysos (turning into gold)", "The capitalization cycle. Recurring failures become 'friction'; lessons distilled from them are gilded into versioned skills or tools recorded in the Capital Book. /gild runs this cycle on demand; it also runs quietly after turns."),
    ("Forge / Hephaestus (*Ἥφαιστος*)", "The divine smith. The Forge tool mints a brand-new Python tool for a missing capability and puts it through the Touchstone self-test before exposing it to the model."),
    ("Capital Book (*βιβλίο κεφαλαίου*)", "The ledger where proven tools and procedures become durable assets that appreciate in value each time they are reused without failing."),
    ("Disciplines / Procedure Lessons", "Rules distilled from real mistakes (for example 'verify after edit'). They are automatically inscribed into the next session's system prompt."),
    ("Meander / Greek Key", "The continuous interlocking border pattern used on Greek temples and pottery. It marks the boundary of a message, tool card or oracle decree on screen."),
    ("Colors on screen", "Gold/Bronze = authority, borders and running tools. Laurel green = verified success. Terracotta red = error or refusal. Aegean teal = the model's voice. Violet-grey = the oracle's private reasoning."),
]


def help_markdown() -> str:
    lines = [
        "# ϟ Agora — Command & Myth Guide",
        "",
        "Everything on screen is English with Greek names. Type `/` to open the command menu, "
        "use arrow keys and Tab to complete, and press Enter to send.",
        "",
        "## Keyboard",
        "",
        "| Key | Action |",
        "|---|---|",
        "| `Enter` | Send message or run slash command |",
        "| `Shift+Enter` / `Ctrl+J` | Insert a newline (multi-line prompt) |",
        "| `Esc` | Interrupt the running turn (or close a menu / modal) |",
        "| `Ctrl+C` | Interrupt a running turn; press again at idle to quit |",
        "| `Tab` | Complete the highlighted slash command |",
        "| `↑` / `↓` (in `/` menu) | Move through slash command suggestions |",
        "| Click a tool card header | Expand or collapse its full output |",
        "",
        "In **plain mode** (`agora ui --plain`, used automatically when Textual is not installed or output is not a TTY):",
        "",
        "| Key | Action |",
        "|---|---|",
        "| `Enter` | Send the prompt or run a slash command |",
        "| `Ctrl+C` | Interrupt the running turn (at the prompt: clear the line) |",
        "| `Ctrl+D` or `/quit` | Leave the Agora; the session is saved and resumable |",
        "| `y` / `a` / `N` at a Talos seal prompt | Seal once / seal for this session / refuse |",
        "| A number or id at a picker | Select a model or session; `Enter` cancels |",
        "",
        "## Slash Commands",
        "",
        "| Command | Purpose | Details |",
        "|---|---|---|",
    ]
    for sig, summary, detail in COMMANDS:
        lines.append("| `%s` | %s | %s |" % (sig, summary, detail.replace("|", "/")))
    lines += ["", "## Glossary of Mythic Names", "", "| Name | Meaning |", "|---|---|"]
    for name, meaning in GLOSSARY:
        lines.append("| **%s** | %s |" % (name, meaning.replace("|", "/")))
    lines += [
        "",
        "## Example prompts",
        "",
        "- `Find why the failing test fails, fix the source (never edit tests), and re-run tests to prove it passes.`",
        "- `Explain what this module does and where errors are handled. Read-only, do not modify files.`",
        "- `Forge a tool that counts words in text, then use it on README.md.`",
    ]
    return "\n".join(lines)
