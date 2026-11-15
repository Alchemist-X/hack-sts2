"""Descriptor v7 rules: the fixes of the second independent Fool audit (2026-11-15), as general rules.

Applied last in gen_effects.describe (after rules_v3 / rules_v4 / rules_fool / rules_v6). Same principles as every
earlier version: a rule says only what the def (the game's code, ported) or the text states; what it cannot decode stays
an explicit unknown; rules first, overrides.json only for one-off texts. Vocabulary appended in descriptor.py v7 (see
SCHEMA in the design note): triggers opp_turn_start / opp_turn_end / ally_died, effects downgrade / orb_mod /
negate_debuff / redirect_attacks / combat_continues / add_keyword / escape, scope other_enemies, condition
enemy_has_power, amount kinds cap / cap_per_stack / random_upto, counts floors_traveled / gold / florescence_exhausted /
plays_this_combat, durations until_opp_turn_end / until_own_turn_start, card filter cheapest; per-clause columns flags
(CLAUSE_FLAGS bits), cond_power, cond_n_upg, affliction.

Rules (each names the audit pattern it closes):
1. Shot gate. On a card whose def shoots an Arrow (ArrowCmd.ShootArrowAtTarget / TryShootArrow), the attack and every
   effect carried by the shot happen only when an Arrow is shot: damage / extra_hits / destroy_arrow and the apply_power
   clauses of the play (the code applies them inside the shot callback or under `if (ShootArrowAtTarget(...))`) get flag
   in_shot and, when they have no other condition, cond has_arrow (Quick Shot, Hobbling Shot, Blossom Shot ...).
2. One Arrow per shot. A multi-hit shot fires ONE arrow whose attack hits N times: the hit count stays on the damage
   clause, the shoot clause loses its repeat (Rapid Shot, Repeat Shot).
3. Dislodge loop. A def that dislodges in a `while` loop dislodges ALL your arrows in the target: amount kind all
   (Uproot, Wrest, Recall).
4. "Damage ALL other enemies": scope other_enemies (the target is excluded: Omnislice, Rain Shot).
5. A status the play applies is named. A code apply_power clause dropped for the text's description of its effect
   (code-only dropped) comes back when no kept clause names that power (Dislike You, Encore, Equilibrium, Feeding
   Frenzy, God Byrd, Panic Button, The Gambit, Show Off): the network sees the status the card puts on a creature.
6. "up to N": flag up_to on the clause of that sentence (the player may pick fewer or none: Neow's Fury, Purity).
7. Upgraded generated cards. A def that upgrades the cards it creates when the card is upgraded (`IsUpgraded` ->
   CardCmd.Upgrade on the created cards) sets 'upgraded' in obj_mask_upg of the create clause (Jackpot, The Moon,
   Splash). An upgraded object keeps the base object's other filters (Mythic Form: random|tarot|upgraded).
8. A power's countdown is its stacks. next_n_turns / after_n_turns / nth_turn on a power row with freq_n 0 whose def counts
   its Amount down (PowerCmd.Decrement / TickDownDuration on itself) becomes freq_n 1 x stacks (freq_n_kind per_stack),
   the same convention as limited_uses.
9. Affliction id. An afflict clause names the affliction the def applies (Bound, Galvanized, Hexed, Tainted, Smog,
   Ringing, Entangled).
10. Damage direction. A power's damage_mod from a ModifyDamage hook that checks `target == Owner` changes damage the
    holder RECEIVES (flag received), `dealer == Owner` damage it DEALS (flag dealt); IsPoweredAttack() in that hook:
    flag powered_attacks (Vulnerable, Weak, Conductor's Baton, Flutter, Serrated Arrows ...).
11. "from another character" / "from other characters": flag other_characters on the clause that makes the cards.
12. An upgraded threshold. A condition threshold read from a def var keeps the upgraded value in cond_n_upg (Judgement).
13. "for every {Gold} Gold you have": count_of gold; freq_n_upg is the upgraded var (My Shinies 20 -> 10).
14. "for each floor traveled": count_of floors_traveled (The Tower).
15. "<status> X times" on an X-cost card that applies a status in a loop of X: amount kind x_cost (Brace).
16. reduceOnly / canSkip in the def: flags reduce_only (a set_to cost) / can_skip (the choice).
17. "and increase this damage by N" on a power that deals its own Amount: the power's own stacks grow by N (apply_power
    <that power> N TO self, same trigger), not a damage_mod of cards (Rolling Boulder).
18. "unblocked attack damage": flag powered_attacks on that clause (The Gambit).
"""
from __future__ import annotations

import re

from descriptor import Clause

SHOT_RE = re.compile(r'ArrowCmd\.(?:ShootArrowAtTarget|TryShootArrow)\s*\(')


def _code(src: str) -> str:
    """The def without comments."""
    src = re.sub(r'/\*.*?\*/', '', src or '', flags=re.S)
    return re.sub(r'//[^\n]*', '', src)


def _add_flag(c: Clause, *fl):
    c.flags = tuple(dict.fromkeys(tuple(c.flags) + fl))


def _sents(text: str) -> list[str]:
    from text_effects import sentences
    return sentences(text or '')


def _bodies(code: str, name_re: str) -> list[str]:
    """Bodies of the methods whose name matches name_re (brace matched)."""
    out = []
    for m in re.finditer(r'\b(?:' + name_re + r')\s*\([^)]*\)\s*\{', code):
        i, depth = m.end(), 1
        while i < len(code) and depth:
            depth += {'{': 1, '}': -1}.get(code[i], 0)
            i += 1
        out.append(code[m.end():i])
    return out


def post_rules(item, get, lex=None, tmpl: str = '', src: str = '', dropped=(), code_view=()) -> list:
    kind = item.kind
    code = _code(src)
    cls = item.clauses
    sents = _sents(item.text)
    low = (item.text or '').lower()

    # 1 + 2: the shot gate, one arrow per shot
    if kind == 'card' and SHOT_RE.search(code) and any(c.effect == 'shoot' for c in cls):
        for c in cls:
            if c.trigger != 'on_play':
                continue
            if c.effect in ('damage', 'extra_hits', 'destroy_arrow', 'apply_power'):
                _add_flag(c, 'in_shot')
                if c.cond == 'none':
                    c.cond = 'has_arrow'
            if c.effect == 'shoot' and c.repeat:
                item.notes.append(f'v7: one arrow per shot (the hits stay on the damage clause; was shoot x{c.repeat})')
                c.repeat, c.repeat_upg = 0, None

    # 3: dislodge in a while loop = all your arrows
    if kind == 'card' and re.search(r'while\s*\([^{]*\)\s*\{[^}]*ArrowCmd\.DislodgeArrow', code):
        for c in cls:
            if c.effect == 'dislodge' and c.amount_kind in ('flat', 'none') and c.amount in (0, 1):
                c.amount, c.amount_upg, c.amount_kind, c.amount_kind_upg = 0, 0, 'all', None

    # 4: "Damage ALL other enemies"
    if re.search(r'\ball other enemies\b', low):
        for c in cls:
            if c.effect == 'damage' and c.scope == 'all_enemies' and c.amount_kind == 'equal_to':
                c.scope = 'other_enemies'

    # 5: a dropped apply_power of the play comes back when no clause names that power
    if kind == 'card' and not any(c.effect == 'unknown' for c in cls):    # (a variant card: no union of riders)
        named = {c.power for c in cls} | {c.trig_power for c in cls} | {c.cond_power for c in cls}
        for d in dropped:
            if d.effect == 'apply_power' and d.power and d.power not in named and d.trigger == 'on_play' \
                    and d.amount_kind not in ('none', 'per_count') and d.amount_kind == 'flat' and (d.amount or d.amount_upg):
                q = Clause(**{f: getattr(d, f) for f in d.__dataclass_fields__})
                cls.append(q)
                named.add(d.power)
                item.notes.append(f'v7: the status the play applies is named: {d.power}')

    # 6: "up to N"
    for si, s in enumerate(sents):
        if re.search(r'\bup to (\{\w+\}|\d+)', s.lower()):
            for c in cls:
                if (c.sent == si or len(sents) == 1) and c.effect in ('exhaust', 'discard', 'select_to_hand', 'upgrade',
                                                                       'transform', 'remove_card', 'retain'):
                    _add_flag(c, 'up_to')

    # 7: upgraded generated cards; an upgraded object keeps the base filters
    if kind == 'card' and re.search(r'IsUpgraded\b[^;{]*\)\s*\{?[^}]*CardCmd\.Upgrade\(cs,\s*(?!\w+\.Card\b)', code) \
            and any(d.effect == 'upgrade' for d in dropped):
        for c in cls:
            if c.effect == 'create_card' and c.trigger == 'on_play':
                base = tuple(c.obj if c.obj_upg is None else c.obj_upg)
                if 'upgraded' not in base:
                    c.obj_upg = tuple(dict.fromkeys(tuple(c.obj) + base + ('upgraded',)))
                    item.notes.append('v7: the created cards are upgraded when this card is (code: IsUpgraded -> Upgrade)')
    for c in cls:
        if c.obj_upg is not None and 'upgraded' in c.obj_upg and set(c.obj) - set(c.obj_upg):
            c.obj_upg = tuple(dict.fromkeys(tuple(c.obj) + tuple(c.obj_upg)))

    # 8: a power's countdown is its stacks
    if kind == 'power' and re.search(r'PowerCmd\.(?:Decrement|TickDownDuration)\(cs,\s*this\)', code):
        for c in cls:                  # (a power the code removes after one turn, Shadow Step, keeps its row)
            if c.freq in ('next_n_turns', 'after_n_turns', 'nth_turn') and not c.freq_n:
                c.freq_n, c.freq_n_kind = 1, 'per_stack'

    # 9: the affliction id
    aff = re.findall(r'AfflictionId\s*=\s*"([A-Z_]+)"|Afflict<(\w+)>', code)
    ids = {a or b.upper() for a, b in aff}
    if len(ids) == 1:
        aid = ids.pop()
        for c in cls:
            if c.effect == 'afflict' and not c.affliction:
                c.affliction = aid

    # 10: damage direction (power rows)
    if kind == 'power':
        hooks = _bodies(code, r'ModifyDamage(?:Additive|Multiplicative)')
        if hooks:
            h = ' '.join(hooks)
            recv = re.search(r'\(\s*target\s*,\s*Owner\s*\)|\(\s*Owner\s*,\s*target\s*\)|target\s*==\s*Owner\b', h)
            deal = re.search(r'\(\s*dealer\s*,\s*Owner\s*\)|\(\s*Owner\s*,\s*dealer\s*\)|dealer\s*==\s*Owner\b', h)
            for c in cls:
                if c.effect == 'damage_mod' and c.scope in ('self', 'all_enemies', 'one_enemy', 'none'):
                    if recv and not deal:
                        _add_flag(c, 'received')
                    elif deal and not recv:
                        _add_flag(c, 'dealt')
                    if 'IsPoweredAttack()' in h:
                        _add_flag(c, 'powered_attacks')

    # 11: cards from other characters' pools
    if re.search(r'\bfrom (?:another character|other characters)\b', low):
        for c in cls:
            if c.effect in ('create_card', 'card_reward') and c.trigger == 'on_play':
                _add_flag(c, 'other_characters')

    # 12: an upgraded threshold
    plain = re.sub(r'\[/?\w+\]', '', tmpl or '')
    plain = re.sub(r'\{(\w+):diff\(\)\}', r'{\1}', plain)
    for c in cls:
        if c.cond != 'none' and c.cond_n and c.cond_n_upg is None:
            for v in re.findall(r'\{(\w+)\}', plain):
                r = get(v)
                if r and r[0] == c.cond_n and r[1] != r[0] and re.search(r'\{' + v + r'\}[^.]*\b(?:or less|or more|or fewer|or below)\b', plain):
                    c.cond_n_upg = int(r[1])

    # 13: "for every {Gold} Gold you have"
    mm = re.search(r'for every \{(\w+)\} gold you have', plain, re.I)
    if mm:
        r = get(mm.group(1))
        for c in cls:
            if c.freq == 'every_n' and r and c.freq_n == r[0]:
                c.count_of = 'gold' if c.count_of == 'none' else c.count_of
                c.freq_n_upg = int(r[1])

    # 14: "for each floor traveled"
    for phrase, cnt in ((r'\bfor each floor traveled\b', 'floors_traveled'),
                        (r'\bfor each card exhausted by florescence\b', 'florescence_exhausted')):
        if re.search(phrase, low):
            for c in cls:
                if c.amount_kind == 'per_count' and c.count_of == 'none':
                    c.count_of = cnt

    # 15: "Gain N <status> X times" (an X loop of a status)
    if kind == 'card' and re.search(r'\bx times\b', low) and re.search(r'for\s*\(int \w+ = 0; \w+ < xValue;', code):
        for c in cls:
            if c.effect == 'apply_power' and c.amount_kind == 'flat' and c.repeat == 0:
                c.amount_kind = 'x_cost'

    # 16: reduceOnly / canSkip
    if 'reduceOnly: true' in code:
        for c in cls:
            if c.effect == 'cost_change' and c.amount_kind == 'set_to':
                _add_flag(c, 'reduce_only')
    if re.search(r'canSkip:\s*true', code):
        for c in cls:
            if c.choose_from or c.effect == 'card_reward':
                _add_flag(c, 'can_skip')

    # 17: "and increase this damage by N" (a power that deals its own Amount)
    mm = re.search(r'\band increase this damage by (\{\w+\}|\d+)', low)
    if mm:
        pid = item.id if kind == 'power' else next((c.power for c in cls if c.effect == 'apply_power'
                                                    and c.trigger == 'on_play' and c.scope == 'self'), '')
        for i, c in enumerate(cls):
            if c.effect == 'damage_mod' and c.scope == 'cards' and pid:
                q = Clause(trigger=c.trigger, effect='apply_power', power=pid, scope='self', amount=c.amount,
                           amount_upg=c.amount, amount_kind='flat', source=c.source, sent=c.sent)
                cls[i] = q
                item.notes.append(f'v7: "increase this damage": the power {pid} grows by {c.amount:g} (its own stacks)')

    # an inherited power clause counted per play of its card: on the card's own row the card adds its own one
    if kind == 'card':
        for c in cls:
            if c.source & 8 and c.count_of == 'plays_this_combat' and c.amount_kind == 'flat':
                c.count_of = 'none'

    # 18: "unblocked attack damage"
    if re.search(r'\bunblocked attack damage\b', low):
        for c in cls:
            if c.cond == 'unblocked':
                _add_flag(c, 'powered_attacks')
    return cls
