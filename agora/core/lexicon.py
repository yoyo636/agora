"""Agora's lexicon: the single source of truth for UI naming.

Every surface in the product - console, web UI, receipts, reports - draws its
words from here instead of inventing its own. Code identifiers stay unchanged
(this module never touches runtime logic); what changes is what the human is
shown.

The mythic map is consistent on purpose:

    Archon (执政官)      the human. Never replaced, always final authority.
    Daimon (代蒙)        your agent - the spirit that acts for you.
    Agora (广场)         the agent and its public square; in the end, the city.
    Chrysopoeia (点金)   Capitalization: turning friction into gold.

Two design rules hold everywhere:

1. 中文为主，希腊文为纹章。 A reader who knows no Greek must still understand
   every button and status. Greek words appear as small inscriptions alongside
   plain Chinese, never as a barrier.
2. 古拙而不晦涩。 Short, carved-in-stone phrasing; no exclamation marks, no
   emoji, no marketing adjectives.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List, Optional

GREEK_NUMERALS = ["", "Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ", "Ⅵ", "Ⅶ", "Ⅷ", "Ⅸ", "Ⅹ", "Ⅺ", "Ⅻ"]


def numeral(n: int) -> str:
    """Roman numerals for rounds and steps (carved into stone, not decimals)."""
    if 1 <= n < len(GREEK_NUMERALS):
        return GREEK_NUMERALS[n]
    vals = ((10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"))
    out = []
    for value, symbol in vals:
        while n >= value:
            out.append(symbol)
            n -= value
    return "".join(out) or "0"


@dataclass(frozen=True)
class Term:
    key: str
    code_concept: str
    greek: str
    greek_script: str
    zh: str
    gloss: str

    def as_dict(self) -> Dict[str, str]:
        return {
            "key": self.key,
            "code_concept": self.code_concept,
            "greek": self.greek,
            "greek_script": self.greek_script,
            "zh": self.zh,
            "gloss": self.gloss,
        }


TERMS: Dict[str, Term] = {
    t.key: t
    for t in [
        # Beings
        Term("agent", "agent runtime", "Daimon", "Δαίμων", "代蒙", "你的守护代蒙：代你行事，却始终听命于你"),
        Term("user", "human owner", "Archon", "Ἄρχων", "执政官", "你本人。唯一拥有最终拍板权的人"),
        Term("system", "Agora platform", "Agora", "Ἀγορά", "阿戈拉", "广场：万物交汇、立约、点金之地"),
        Term("community", "community", "Polis", "Πόλις", "城邦", "当众多代蒙共处一方广场，广场便成城邦"),
        Term("member", "community member", "Polites", "Πολίτης", "公民", "城邦中一位有名有姓的成员"),
        # Core loop
        Term("cycle", "capitalization cycle", "Chrysopoeia", "Χρυσοποιία", "点金", "把一次摩擦点成一门永久技艺"),
        Term("round", "cycle index", "Kronos", "Κρόνος", "纪", "第几轮点金"),
        Term("asset_value", "capital", "Chrysos", "Χρυσός", "金量", "资产被复用而滚存出的黄金"),
        Term("capital_book", "capital book", "Thesauros", "Θησαυρός", "宝库", "金量与技艺入库的账本"),
        Term("forge", "tool forge", "Hephaisteion", "Ἡφαιστεῖον", "锻炉", "赫菲斯托斯的作坊：现场铸出新器"),
        Term("selftest", "tool selftest", "Basanos", "Βάσανος", "试金石", "新器先过试金石：真金还是凡铁，一试便知"),
        Term("regression", "regression suite", "Dokimasia", "Δοκιμασία", "共试", "每一门旧艺都重新考校，一门不过则新器不准上岗"),
        Term("tool", "tool", "Organon", "Ὄργανον", "器", "工具，青铜之手或熔炉所铸"),
        Term("skill", "promoted skill", "Techne", "Τέχνη", "技艺", "经试炼晋升、可长久复用的本事"),
        # Loop stages
        Term("loop", "agent loop", "Periplous", "Περίπλους", "巡行", "环海而航：观察、行动、校秤，往复直至抵达"),
        Term("observe", "observe stage", "Skopos", "Σκοπός", "巡看", "动手之前先看清楚（猫头鹰之目）"),
        Term("act", "act stage", "Praxis", "Πρᾶξις", "执事", "亲手去改变世界"),
        Term("verify", "verify stage", "Stathmos", "Σταθμός", "校秤", "不信自己的话：读回来，称一称"),
        # Guardrails and authority
        Term("guardian", "authorization check", "Talos", "Τάλος", "塔罗斯", "青铜守门人：未奉神印，不许毁物"),
        Term("grant", "grant", "Sphragis", "Σφραγίς", "神印", "一份盖章的授权契约"),
        Term("destructive_grant", "destructive grant", "Kyrion", "Κύριον", "赤铜大权", "Κύριον 意为主宰之权：允许删除与执行命令的最高授权"),
        Term("refusal", "refusal engine", "Parainesis", "Παράινεσις", "代蒙之诫", "代蒙主动劝你三思、或谢绝动手"),
        Term("receipt", "receipt", "Psephos", "Ψῆφος", "石筹", "每一次行动留下的一颗刻字石子"),
        Term("trace", "trace ledger", "Stele", "Στήλη", "碑林", "只刻不涂的哈希链石简"),
        Term("mutation", "mutation record", "Charagma", "Χάραγμα", "刻痕", "改动前后的印纹，证明改过什么"),
        # Attention & time
        Term("brief", "decision brief", "Bema", "Βῆμα", "议事台", "只呈至多三枚石子，候君投之"),
        Term("reject", "rejection memory", "Ostrakon", "Ὄστρακον", "陶片", "否决过的名字刻上陶片，不复相扰"),
        Term("memory", "memory store", "Mnemosyne", "Μνημοσύνη", "谟涅摩叙涅", "记忆之泉，由你亲掌"),
        Term("forget", "forget memory", "Lethe", "Λήθη", "忘川", "让一条记忆流入忘川：碑在而文泯"),
        Term("obligation", "obligation", "Horkos", "Ὅρκος", "誓约", "赫西俄德笔下，Ὅρκος 本身就是司誓之代蒙：谁欠谁什么，何时还"),
        Term("breach", "breach", "Epiorkia", "Ἐπιορκία", "破誓", "错过期限的誓约，须当面交代"),
        Term("goal", "long-horizon goal", "Kion", "Κίων", "石柱", "一根要慢慢立起来的柱"),
        Term("milestone", "milestone", "Spondylos", "Σπόνδυλος", "柱鼓", "里程碑：Σπόνδυλος 本义即柱身的一段石鼓，完成一环便垒上一段"),
        # Community
        Term("market", "capability market", "Emporion", "Ἐμπόριον", "商埠", "城邦之间交换技艺的集市"),
        Term("reputation", "reputation", "Kleos", "Κλέος", "荣耀", "荷马式的声名：由真实交付累积"),
        Term("quarantine", "quarantine", "Katharsis", "Κάθαρσις", "净火", "未过共试的器，隔于净火之外，不准入城"),
        Term("shared_suite", "shared suite", "Koinos Dokimasia", "Κοινὴ Δοκιμασία", "共约之试", "全城通用的考题，谁的能力都要当面做一遍"),
    ]
}


PURPOSE_LABELS = {"observe": "巡看", "act": "执事", "verify": "校秤"}


def term(key: str) -> Term:
    return TERMS[key]


def label(key: str, include_greek: bool = False) -> str:
    t = TERMS[key]
    return "%s · %s" % (t.zh, t.greek) if include_greek else t.zh


# Message templates keyed by runtime events.
PHRASES: Dict[str, str] = {
    "cycle.start": "炉火已燃 · 第 {round} 次点金始",
    "cycle.gap": "察知器之不足：{capability}。此为一炉可待之矿。",
    "forge.begin": "执锤于砧 · 铸新器 {tool}",
    "selftest.pass": "试金石下，器是真金。",
    "selftest.fail": "试金石前现了凡铁 · 新器已弃，不入城",
    "regression.pass": "共试皆绿 · 旧艺无一受损",
    "regression.fail": "新器伤及旧艺 · 拒而不用",
    "promote": "点金成器 · {skill} 已列你的技艺，归藏宝库",
    "rollback": "器有裂 · 已退回上一锻",
    "guard.block": "塔罗斯守门 · 未奉神印，不敢毁物",
    "refuse": "代蒙劝诫：{reason}",
    "brief.present": "议事台上置 {count} 枚石子，候君投之。",
    "ostracize": "已刻于陶片 · 此事不复相扰",
    "lethe": "已送此言入忘川 · 碑在而文已泯",
    "verify.pass": "复称以验 · 石上铭文与所期相合",
    "verify.fail": "校秤不合 · 木已成舟而舟未至，再行校之",
    "loop.noprogress": "环舟不前 · 同一动作已试过，代蒙不再原地打转",
    "quarantine": "未过共约之试 · 已隔于净火之外",
    "glory": "{member} 之荣耀（Kleos）增至 {score}",
}


def phrase(key: str, **kwargs: Any) -> str:
    template = PHRASES.get(key, key)
    return template.format(**kwargs) if kwargs else template


def all_terms() -> List[Dict[str, str]]:
    return [t.as_dict() for t in TERMS.values()]


def palette() -> Dict[str, str]:
    """The material palette: stone, bronze, terracotta, gold and sea."""
    return {
        "marble": "#F4EFE6",
        "marble_light": "#FBF9F4",
        "ink": "#1C1917",
        "patina": "#3F6F66",
        "terracotta": "#B3532E",
        "aegean": "#243B55",
        "gold": "#B8892E",
        "gold_bright": "#D6B25E",
        "mist": "#8C857B",
        "obsidian": "#141210",
    }


def tokens() -> Dict[str, Any]:
    """Design tokens consumable by any front end."""
    return {
        "terms": {k: t.as_dict() for k, t in TERMS.items()},
        "purpose_labels": PURPOSE_LABELS,
        "phrases": PHRASES,
        "palette": palette(),
        "typography": {
            "inscription": "'Cinzel', 'Noto Serif SC', 'Songti SC', Georgia, serif",
            "body": "'Noto Serif SC', 'Songti SC', 'PingFang SC', serif",
            "mono": "'SF Mono', 'Menlo', monospace",
        },
        "numerals": "roman",
    }
