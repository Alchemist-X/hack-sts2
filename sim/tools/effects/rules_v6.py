"""Descriptor v6 rules: the fixes of the independent Fool descriptor audit (2026-11-14), as general rules.

Applied after rules_v3 / rules_v4 / rules_fool (gen_effects.describe), except `modifier_conflicts`, which runs inside
`gen_effects.merge`. Same principles as every earlier version: a rule says only what the text (or the def) states; a part
it cannot decode stays an explicit unknown; rules, not per-item patches. Vocabulary appended in descriptor.py v6:
effect `destroy_arrow`, amount kind `times_per_stack`, count `melody_cards_in_piles`, per-clause column `obj_card`.

Wrong rows the audit found and the rule that fixes each (with every other row the same pattern reached):

1. A text clause must not replace a code-view clause of a different effect kind (`modifier_conflicts`). The text reads
   "gain an additional N Block" / "draw N additional cards" as a gain, the code says it is a modifier (block_mod /
   draw_mod / energy_mod hooks). The text's gain stands only when its trigger is the moment the modifier acts (a draw or
   energy modifier at turn / combat start: "At the start of your turn, draw 1 additional card" is the same thing);
   otherwise the code clause is kept with the text's frequency, condition and object (Stretch: passive block_mod, not
   "gain Block"; Pocketwatch: a next-turn draw modifier, not a card-play trigger).
2. A power whose damage / Block multiplier hook returns its own Amount multiplies by its stacks: amount kind
   `times_per_stack` (Quietus, Hang), never the additive per_stack of Aim (code_effects.py).
3. "Permanently increase this card's <X> by N": the increased quantity must be damage (damage_mod) or Block (block_mod);
   a status the card gives is power_mod with that status (Show Off's Aim); anything else is an explicit unknown
   (text_effects.py).
4. A text with no decoded clause gets one explicit unknown clause (gen_effects.describe), never a zero row.

Incomplete patterns closed here (sentence rules in `post_rules`):
- "the next time ...": used once (limited_uses 1) on a standing modifier; "your next Shot this turn": duration this_turn.
- "the Arrow is destroyed": a destroy_arrow clause on the same trigger / frequency / object as the sentence's shot clause.
- "play the top [N] card(s) of your Draw Pile": autoplay N (1), pile draw; a power's own count is per stack.
- "play ALL ... in your <pile>": autoplay ALL from that pile.
- "Fill your Hand with ...": create_card until_full (the count is "until the Hand is full"); "random cards": obj random;
  an upgrade-only "upgraded": obj_upg + upgraded.
- "Regain any spent <Status>": apply that status equal to its own stacks (count stacks).
- "... for ALL your cards containing "Wah", "Cho", or "Ki"": count melody_cards_in_piles (all three named only).
- "Look at the top N cards of your Draw Pile. Choose K to add to your Hand": select_to_hand K from the draw pile,
  choose_from N; "Choose K of N ... cards": choose_from N on the create / select clause of K cards.
- "<gain Block | deal damage> an additional time" under a condition: the sentence's unknown clause becomes a copy of the
  earlier Block / damage clause with that condition.
- "Transform this into <Card> and return it to your Hand": transform this_card into <Card>, select_to_hand this_card 1.
- "Transform N random <Card> in your Hand into <Card2>": obj_card = <Card> (card_id stays the result).
- "They're free to play this turn" after a create clause: the cost change takes the created cards' object types and pile.
"""
from __future__ import annotations

import re

from descriptor import Clause

# a text gain of effect E against a code modifier MOD_OF[E]
MOD_OF = {'block': 'block_mod', 'draw': 'draw_mod', 'energy': 'energy_mod'}
# the triggers at which that modifier acts (a text gain with this trigger says the same thing as the modifier)
MOD_TIMING = {'block_mod': (), 'draw_mod': ('turn_start', 'combat_start'), 'energy_mod': ('turn_start', 'combat_start')}


def unknown_clause() -> Clause:
    return Clause(trigger='unknown', effect='unknown', unknown=1, source=2)


def modifier_conflicts(merged: list, code: list, used: set, item) -> list:
    """Rule 1 (see the module doc). `merged` / `used` are gen_effects.merge's lists; returns the new merged list and
    marks the code clauses it keeps as used."""
    out = []
    for t in merged:
        mod = MOD_OF.get(t.effect)
        if mod is None or not (t.source & 2) or (t.source & 1) or t.trigger in MOD_TIMING[mod]:
            out.append(t)
            continue
        i = next((i for i, c in enumerate(code) if i not in used and c.effect == mod), None)
        if i is None:
            out.append(t)
            continue
        used.add(i)
        c = code[i]
        m = Clause(**{k: getattr(c, k) for k in c.__dataclass_fields__})
        m.source = c.source | t.source
        for f in ('freq', 'freq_n', 'cond', 'cond_n', 'duration', 'duration_n', 'sent'):
            dv = Clause.__dataclass_fields__[f].default
            if getattr(t, f) != dv:
                setattr(m, f, getattr(t, f))
        if t.filters:
            m.filters = t.filters
        if t.obj:
            m.obj = t.obj
        m.unknown = max(m.unknown, t.unknown)
        item.notes.append(f'v6: text {t.effect} ({t.trigger}) is the code\'s {mod}: kept the modifier')
        out.append(m)
    return out


def _sents(text: str) -> list[str]:
    from text_effects import sentences
    return sentences(text or '')


def _amount(tok, get, kind):
    from text_effects import _resolve_amount
    return _resolve_amount(tok, get, kind) if tok else None


def _of(item, si, single):
    return [c for c in item.clauses if c.sent == si or (single and c.sent < 0)]


def _card(lex, s: str) -> str:
    if lex is None or lex.card_re is None:
        return ''
    m = lex.card_re.search(s)
    return lex.card_titles.get(m.group(1), '') if m else ''


def _with_code(item, cls, effect):
    """The sentence's clauses, or, when none has `effect`, the def's clauses of that effect that no sentence claims
    (sent < 0: a code-only clause of a multi-sentence text)."""
    if any(c.effect == effect for c in cls):
        return cls
    return [c for c in item.clauses if c.sent < 0 and c.effect == effect]


PILE_WORDS = {'hand': 'hand', 'draw pile': 'draw', 'discard pile': 'discard', 'exhaust pile': 'exhaust'}


def post_rules(item, get, lex=None, tmpl: str = '') -> list:
    kind = item.kind
    sents = _sents(item.text)
    single = len(sents) == 1
    default_trig = {'card': 'on_play', 'potion': 'on_play', 'relic': 'passive', 'power': 'passive'}[kind]
    for si, s in enumerate(sents):
        low = s.lower()
        cls = _of(item, si, single)
        # "the next time ...": a standing modifier used once
        if re.search(r'^the next time\b', low):
            for c in cls:
                if c.trigger == 'passive' and c.effect.endswith('_mod') and c.freq == 'none':
                    c.freq, c.freq_n = 'limited_uses', 1
        # "your next Shot this turn": the once-used modifier also ends with the turn
        if re.search(r'\byour next shot this turn\b', low):
            for c in cls:
                if c.effect == 'damage_mod' and 'shoot' in (c.obj or ()) and c.duration == 'none':
                    c.duration = 'this_turn'
        # "the Arrow is destroyed"
        if re.search(r'\bthe arrow is destroyed\b', low) and not any(c.effect == 'destroy_arrow' for c in cls):
            base = next((c for c in cls if 'shoot' in (c.obj or ()) or c.effect == 'shoot'), None)
            new = Clause(trigger=base.trigger if base else default_trig, effect='destroy_arrow', scope='self', source=2)
            if base:
                for f in ('freq', 'freq_n', 'freq_upg', 'freq_n_upg', 'duration', 'duration_upg', 'cond', 'cond_n'):
                    setattr(new, f, getattr(base, f))
                new.obj = tuple(o for o in base.obj if o == 'shoot')
            new.sent = si
            item.clauses.append(new)
        # "play the top [N] card(s) of your Draw Pile"
        mm = re.search(r'\bplay the (?:next )?(?:top (?:(\{\w+\}|\d+) )?|(\{\w+\}|\d+) top )cards? of your draw pile\b', low)
        if mm:
            tok = mm.group(1) or mm.group(2)
            r = _amount(tok, get, kind) if tok else (1, 1, 'flat', '')
            for c in _with_code(item, cls, 'autoplay'):
                if c.effect == 'autoplay' and (c.amount_kind == 'none' or (c.amount_kind == 'per_count' and c.count_of == 'none')
                                               or (c.amount_kind == 'flat' and not c.amount)):
                    if r and r[2] in ('flat', 'per_stack'):
                        c.amount, c.amount_upg, c.amount_kind = r[0], r[1], r[2]
                        if kind == 'power' and not tok:
                            c.amount_kind = 'per_stack'     # LostLutePower: n x Amount cards
                    else:
                        c.unknown = 1
                    c.pile = 'draw'
        # "play ALL ... in your <pile>"
        mm = re.search(r'\bplay all\b[^.]*?\bin your (hand|draw pile|discard pile|exhaust pile)\b', low)
        if mm:
            for c in _with_code(item, cls, 'autoplay'):
                if c.effect == 'autoplay' and (c.amount_kind == 'none' or (c.amount_kind == 'per_count' and c.count_of == 'none')):
                    c.amount, c.amount_upg, c.amount_kind = 0, 0, 'all'
                    c.pile = PILE_WORDS[mm.group(1)]
        # "Fill your Hand with ..."
        if re.search(r'\bfill your hand with\b', low):
            for c in cls:
                if c.effect == 'create_card' and (c.amount_kind == 'none' or (c.amount_kind == 'per_count' and c.count_of == 'none')):
                    c.amount, c.amount_upg, c.amount_kind, c.count_of = 0, 0, 'until_full', 'none'
                    c.pile = c.pile_to = 'hand'
                    mc = re.search(r'\bfill your hand with ([a-z\' ]+?)\s*$', low.rstrip('.'))
                    if mc and not c.card and not mc.group(1).startswith('random'):
                        c.card = _card(lex, mc.group(1))
                    if re.search(r'\bfill your hand with random\b', low):
                        c.obj = tuple(dict.fromkeys(tuple(c.obj) + ('random',)))
                    if re.search(r'\{ifupgraded:show: upgraded\|\}', (tmpl or '').lower()):
                        c.obj_upg = tuple(dict.fromkeys(tuple(c.obj) + ('upgraded',)))
        # "Regain any spent <Status>"
        mm = re.search(r'\bregain any spent ([a-z ]+?)\s*$', low.rstrip('.'))
        if mm and lex is not None:
            pid = lex.power_titles.get(mm.group(1).strip(), '')
            for c in item.clauses:
                if c.effect == 'apply_power' and pid and c.power == pid and c.amount_kind in ('per_count', 'none'):
                    c.amount, c.amount_upg, c.amount_kind, c.count_of = 1, 1, 'equal_to', 'stacks'
                    c.amount_kind_upg = None
        # "... for ALL your cards containing "Wah", "Cho", or "Ki""
        mm = re.search(r'\bfor all your cards containing ((?:"\w+",? ?(?:or )?)+)', low)
        if mm and all('"' + t + '"' in mm.group(1) for t in ('wah', 'cho', 'ki')):
            for c in cls:
                if c.count_of == 'other' and c.amount_kind == 'per_count':
                    c.count_of, c.unknown = 'melody_cards_in_piles', 0
        # "Look at the top N cards of your Draw Pile. Choose K to add to your Hand"
        mm = re.search(r'^choose (\{\w+\}|\d+|one|a card) to add to your hand\b', low)
        if mm and si > 0 and re.search(r'\blook at the top (\{\w+\}|\d+) cards of your draw pile\b', sents[si - 1].lower()):
            k = {'one': (1, 1, 'flat', ''), 'a card': (1, 1, 'flat', '')}.get(mm.group(1)) or _amount(mm.group(1), get, kind)
            prev = [c for c in item.clauses if c.sent in (si - 1, si)]
            unk = next((c for c in prev if c.effect == 'unknown'), None)
            new = Clause(trigger=default_trig, effect='select_to_hand', scope='cards', pile='draw', pile_to='hand',
                         source=2)
            new.sent = si
            n = _amount(re.search(r'\blook at the top (\{\w+\}|\d+) cards', sents[si - 1].lower()).group(1), get, kind)
            if n and n[2] == 'flat':
                new.choose_from, new.choose_from_upg = int(n[0]), int(n[1])
            else:
                new.unknown = 1                          # "of the top N" with an N the defs do not resolve
            if k and k[2] == 'flat':
                new.amount, new.amount_upg, new.amount_kind = k[0], k[1], 'flat'
            if unk is not None:
                item.clauses[item.clauses.index(unk)] = new
            elif not any(c.effect == 'select_to_hand' for c in prev):
                item.clauses.append(new)
        # "Choose K of N ... cards": the K are chosen from N offered cards
        mm = re.search(r'\bchoose (\{\w+\}|\d+) of (\{\w+\}|\d+) (?!packs?\b)', low)
        if mm:
            k, n = _amount(mm.group(1), get, kind), _amount(mm.group(2), get, kind)
            if k and n and k[2] == n[2] == 'flat':
                for c in cls:
                    if c.effect in ('create_card', 'select_to_hand') and c.amount_kind == 'flat' and c.amount == k[0] \
                            and not c.choose_from and not c.card:      # a named card ("add 1 Injury") is not chosen
                        c.choose_from, c.choose_from_upg = int(n[0]), int(n[1])
                        break                                          # the one clause the choice makes
        # "<gain Block | deal damage> an additional time" (under the sentence's condition)
        mm = re.search(r'\b(gain block|deal damage) an additional time\b', low)
        if mm:
            eff = 'block' if mm.group(1) == 'gain block' else 'damage'
            unk = next((c for c in cls if c.effect == 'unknown'), None)
            src = next((c for c in item.clauses if c.effect == eff and c.sent < si and c is not unk), None)
            if unk is not None and src is not None:
                new = Clause(**{f: getattr(src, f) for f in src.__dataclass_fields__})
                new.cond, new.cond_n, new.sent, new.source, new.unknown = unk.cond, unk.cond_n, si, 2, 0
                if new.cond == 'unknown':
                    new.unknown = 1
                item.clauses[item.clauses.index(unk)] = new
        # "Transform this into <Card> and return it to your Hand"
        mm = re.search(r'\btransform this(?: card)? into ([a-z\' ]+?)(?: and\b|$)', low.rstrip('.'))
        if mm:
            card = _card(lex, mm.group(1))
            for c in cls:
                if c.effect == 'transform' and c.scope in ('cards', 'none', 'this_card'):
                    c.scope = 'this_card'
                    c.amount, c.amount_upg, c.amount_kind = 1, 1, 'flat'
                    if card and not c.card:
                        c.card = card
                if c.effect == 'select_to_hand' and re.search(r'\breturn it to your hand\b', low):
                    c.scope = 'this_card'
                    c.amount, c.amount_upg, c.amount_kind, c.pile_to = 1, 1, 'flat', 'hand'
        # "Transform N random <Card> in your Hand into <Card2>": the source card
        mm = re.search(r'\btransform (?:\{\w+\}|\d+|a|an) random ([a-z\' ]+?) in your (hand|draw pile|discard pile)\b',
                       low)
        if mm:
            card = _card(lex, mm.group(1))
            for c in item.clauses:
                if c.effect == 'transform' and card and not c.obj_card and (c.sent in (si, -1) or single):
                    c.obj_card = card
        # "They're free to play this turn" after a create clause: the created cards' object and pile
        if re.search(r"^(?:they're|they are|it's|it is) free to play\b", low) and si > 0:
            made = next((c for c in item.clauses if c.effect == 'create_card' and c.sent == si - 1), None)
            if made is not None:
                for c in cls:
                    if c.effect == 'cost_change' and set(c.obj) <= {'random'}:
                        c.obj = tuple(made.obj)
                        c.obj_upg = None if made.obj_upg is None else tuple(made.obj_upg)
                        if c.pile == 'none':
                            c.pile = made.pile_to if made.pile_to != 'none' else made.pile
    return item.clauses
