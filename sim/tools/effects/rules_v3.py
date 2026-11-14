"""Descriptor v3 rules that run on merged clauses (design: docs/effect-descriptors-2026-11-14.md, "Descriptor v3").

The phrase-level v3 rules (object type, orb, enchantment, duration, self-cost, rider conditions, "take N damage")
live in text_effects.py next to the other phrase rules; this module holds what needs the merged clause list or the
definition: carrying the text's v3 fields over the code clause in the merge, and the triggers of cards that cannot be
played. Every rule records itself in item.notes as `v3: <rule>` so a search over the whole vocabulary can list what
each rule touched.
"""
from __future__ import annotations

import re

from descriptor import Clause

# effects that last for the rest of the combat once a chosen status / curse card is in effect
_LASTING = {'draw_mod', 'energy_mod', 'play_restriction', 'damage_mod', 'block_mod', 'cost_change', 'power_mod',
            'hp_loss_mod'}


def merge_text_v3(m: Clause, t: Clause) -> None:
    """The text decides the v3 fields it states (the code view does not know them)."""
    if t.obj:
        m.obj = t.obj
    if t.orb:
        m.orb = t.orb
    if t.enchant:
        m.enchant = t.enchant
    if t.duration != 'none':
        m.duration, m.duration_n = t.duration, t.duration_n
    if t.scope == 'this_card':
        m.scope = 'this_card'
        if t.trigger == 'passive':
            m.trigger = 'passive'           # "Costs 1 less energy for each ...": a standing property, not on play
    if t.repeat_upg is not None and t.repeat and m.repeat == t.repeat:
        m.repeat_upg = t.repeat_upg


def post_rules(item, cb, cd, meta: dict, code: list) -> list:
    """Rules on the merged clause list of one item."""
    cl = list(item.clauses)
    cl = _refers_back_object(item, cl)
    if item.kind == 'card' and meta.get('type') in ('Status', 'Curse'):
        cl = _unplayable_triggers(item, cd, cl)
    return cl


def _refers_back_object(item, cl):
    """"Add a random Attack into your Hand. It's free to play this turn.": the cost change is about the card(s) the
    previous clause created / selected, so it carries their object type."""
    if not re.search(r"(?:^|\n|[.!] )(?:it's|it is|they're|they are|they cost|it costs)\b", item.text.lower()):
        return cl
    for prev, c in zip(cl, cl[1:]):
        if c.effect in ('cost_change', 'retain', 'afflict', 'replay') and not c.obj and c.scope == 'cards' \
                and prev.effect in ('create_card', 'select_to_hand', 'upgrade', 'transform') and prev.obj:
            c.obj = prev.obj
            item.notes.append('v3: a sentence referring back takes the previous clause\'s object type')
    return cl


def _unplayable_triggers(item, cd, cl):
    """A status / curse card is not played for its text: a clause the text left on the default on_play trigger takes
    the card's real moment. A def with OnChosen (Knowledge Demon's offered curses) -> on_chosen_self, and the
    modifier lasts the combat; otherwise the effect is a standing one while the card is held (passive)."""
    chosen = cd is not None and re.search(r'\bvoid\s+OnChosen\s*\(', cd.text)
    played = cd is not None and _has_real_onplay(cd.text)
    out = []
    for c in cl:
        if c.trigger == 'on_play' and not played:
            c.trigger = 'on_chosen_self' if chosen else 'passive'
            if chosen and c.effect in _LASTING and c.duration == 'none':
                c.duration = 'this_combat'
            item.notes.append(f'v3: status/curse card text is not an on_play effect -> {c.trigger}')
        out.append(c)
    return out


def _has_real_onplay(text: str) -> bool:
    """True when OnPlay issues a command (Slimed draws a card; Burn's OnPlay is empty)."""
    m = re.search(r'override\s+void\s+OnPlay\s*\([^)]*\)\s*\{', text)
    if not m:
        return False
    depth, j = 1, m.end()
    while j < len(text) and depth:
        depth += {'{': 1, '}': -1}.get(text[j], 0)
        j += 1
    return bool(re.search(r'\w+Cmd\.\w+', text[m.end():j]))
