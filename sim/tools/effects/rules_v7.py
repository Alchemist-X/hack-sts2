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

POWER_SRC: dict = {}      # power id -> its def's source (set by gen_effects before describing; rules 21, 24)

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

    # 5 (+ round 2: every kind, the condition of a guarded apply, an amount read from the code): a dropped apply_power
    # comes back when no clause names that power
    _restore_named_statuses(item, cls, dropped, code, get)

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
    _round2(item, cls, code, low, dropped)
    return cls


# ------------------------------------------------------------------------------------------------ round 2 (2026-11-15)
# The independent re-check of round 1. Rules:
# 5'  (rule 5 revised) the restored status keeps the condition under which the code applies it (Ki Rest: only with a
#     Wah / Cho Melody; The Hunt: only when Fatal), applies to relics / potions / powers too (Tune, Clarity, Reptile
#     Trinket ...), and reads an amount the scan left unresolved from the Apply call (Prolong: your Block; Ship in a
#     Bottle: {Block}).
# 19. A power that adds plays through ModifyCardPlayCount ("played an extra time") is replay, not autoplay (Burst, Ki
#     Verse, One-Two Punch, Signal Boost, Echo Form, Throwing Axe), on its own row and on the rows that apply it.
# 20. "You cannot draw additional cards this turn" (No Draw: ShouldDraw false) is draw_mod x0 this turn, not a play
#     restriction (Battle Trance, Bullet Time).
# 21. "copies of that card" after a choice from the Hand: flag copy_of_chosen (Nightmare).
# 22. Damage the def deals only through CreatureCmd.Damage with ValueProp.Unpowered (never DamageCmd.Attack): flag
#     unpowered on the damage clauses (God Byrd, Thorns, Rolling Boulder ...).
# 23. A power that reacts to being hit only for powered attacks (IsPoweredAttack in its damage-received hook): flag
#     powered_attacks on the attacked clause (Thorns).
# 24. A power the def removes when its applier dies (AfterDeath -> ApplierId / casters -> PowerCmd.Remove): flag
#     until_applier_dies on every clause (Dampen, Hex, Shrink).
# 25. A power that skips its first turn-end trigger when an enemy applied it on its own turn (WasJustAppliedByEnemy):
#     flag skip_turn_applied (Ritual).


def _camel(pid: str) -> str:
    return ''.join(w.capitalize() for w in pid.lower().split('_'))


def _call_args(code: str, open_paren: int) -> list[str]:
    """Top-level comma-separated arguments of the call whose '(' is at open_paren."""
    depth, i, start, args = 0, open_paren, open_paren + 1, []
    while i < len(code):
        ch = code[i]
        if ch in '([{<' and not (ch == '<' and code[i + 1:i + 2] in ' ='):
            depth += 1
        elif ch in ')]}>' and not (ch == '>' and code[i - 1:i] in ' =-'):
            depth -= 1
            if depth == 0:
                args.append(code[start:i].strip())
                return args
        elif ch == ',' and depth == 1:
            args.append(code[start:i].strip())
            start = i + 1
        i += 1
    return args


def _apply_sites(code: str, pid: str) -> list[tuple[int, list[str]]]:
    """(position, amount argument) of every PowerCmd.Apply of power pid in the def."""
    consts = re.findall(r'\bconst\s+string\s+(\w+)\s*=\s*"' + re.escape(pid) + '"', code)
    out = []
    for m in re.finditer(r'PowerCmd\.Apply<' + _camel(pid) + r'>\s*\(', code):
        a = _call_args(code, m.end() - 1)
        out.append((m.start(), a[2] if len(a) > 2 else ''))
    if consts:
        for m in re.finditer(r'PowerCmd\.Apply\s*\(', code):
            a = _call_args(code, m.end() - 1)
            if len(a) > 3 and re.search(r'\b(?:' + '|'.join(consts) + r')\b', a[1]):
                out.append((m.start(), a[3]))
    return out


_NULL_CHECK = re.compile(r'^\s*if\s*\(\s*[\w.!]+\s*(?:!=\s*null|is\s+not\s+null)\s*\)\s*$')


def _guarded(code: str, pos: int) -> bool:
    """True when the statement at pos sits under an if / else inside its method (an early return does not count, nor
    a null check of a just-chosen object: Nightmare's selected card)."""
    stmt_start = max(code.rfind(';', 0, pos), code.rfind('{', 0, pos), code.rfind('}', 0, pos))
    pre = code[stmt_start + 1:pos]
    if re.search(r'\bif\s*\(', pre) and not _NULL_CHECK.match(re.sub(r'\)\s*\w.*$', ')', pre, flags=re.S)):
        return True
    depth, i = 0, pos - 1
    while i >= 0:
        ch = code[i]
        if ch == '}':
            depth += 1
        elif ch == '{':
            if depth == 0:
                j = max(code.rfind(';', 0, i), code.rfind('{', 0, i), code.rfind('}', 0, i))
                head = code[j + 1:i]
                if re.search(r'\b(?:override|void|public|private|protected|internal|class)\b', head):
                    return False
                if (re.search(r'^\s*(?:if\s*\(|else\b)', head) or re.search(r'\belse\s*$', head)) \
                        and not _NULL_CHECK.match(head):
                    return True
            else:
                depth -= 1
        i -= 1
    return False


def _resolve_amount(code: str, expr: str, get, depth: int = 0):
    """(amount, amount_upg, amount_kind, count_of) of an Apply amount expression, or None."""
    e = re.sub(r'\.(?:IntValue|BaseValue|Value)\b', '', expr.strip())
    e = re.sub(r'^\((?:decimal|int)\)\s*', '', e)
    m = re.fullmatch(r'(-?\d+(?:\.\d+)?)m?', e)
    if m:
        v = float(m.group(1))
        return v, v, 'flat', 'none'
    m = re.fullmatch(r'(?:\w+\.)*(?:Vars|DynamicVars)\[\s*([A-Z]\w*)\s*\]', e)
    if m:                                        # a const string key: Vars[SkillsVarName]
        k = re.search(r'\bconst\s+string\s+' + m.group(1) + r'\s*=\s*"(\w+)"', code)
        e = f'Vars.{k.group(1)}' if k else e
    m = re.fullmatch(r'(?:\w+\.)*(?:Vars|DynamicVars)\.(\w+)', e) or re.fullmatch(
        r'(?:\w+\.)*(?:Vars|DynamicVars)\[\s*"(\w+?)"\s*\]', e)
    if m:
        for name in (m.group(1), m.group(1) + 'Power'):
            r = get(name)
            if r:
                return float(r[0]), float(r[1]), 'flat', 'none'
        return None
    if re.fullmatch(r'\w+\.Block', e):
        return 0, 0, 'equal_to', 'current_block'
    m = re.fullmatch(r'[A-Z]\w*', e) and re.search(r'\bconst\s+(?:int|decimal)\s+' + e + r'\s*=\s*(-?\d+(?:\.\d+)?)m?\s*;', code)
    if m:
        v = float(m.group(1))
        return v, v, 'flat', 'none'
    if re.fullmatch(r'[a-z_]\w*', e) and depth < 3:
        m = re.search(r'\b(?:var|decimal|int)\s+' + e + r'\s*=\s*([^;]+);', code)
        if m:
            return _resolve_amount(code, m.group(1), get, depth + 1)
    return None


def _restore_named_statuses(item, cls, dropped, code, get):
    kind = item.kind
    if any(c.effect == 'unknown' for c in cls):          # a variant / undecoded item: no union of riders
        return
    named = {c.power for c in cls} | {c.trig_power for c in cls} | {c.cond_power for c in cls} | {item.id}
    kept = list(cls)
    # the text's correction of the code's trigger (merge note "trigger text=X code=Y")
    trig_fix = dict((y, x) for x, y in (re.findall(r'^trigger text=(\w+) code=(\w+)$', n)[0]
                                        for n in item.notes if re.match(r'^trigger text=\w+ code=\w+$', n)))
    for d in dropped:
        if d.effect != 'apply_power' or not d.power or d.power in named or d.trigger in ('none', 'passive') \
                or d.scope == 'none':
            continue
        if kind == 'card' and d.trigger != 'on_play' and not d.source & 8:
            continue
        q = Clause(**{f: getattr(d, f) for f in d.__dataclass_fields__})
        # where the def applies it: the item's own code, or (a Power card's inherited clause) the power it applies
        site_code = code
        sites = _apply_sites(code, d.power)
        if not sites and d.source & 8:
            for c in kept:
                if c.effect == 'apply_power' and c.power in POWER_SRC:
                    pc = _code(POWER_SRC[c.power])
                    if _apply_sites(pc, d.power):
                        site_code, sites = pc, _apply_sites(pc, d.power)
                        break
        res = None
        if len(sites) == 1:
            expr = sites[0][1]
            if re.fullmatch(r'\(?\s*(?:this\.)?Amount\s*\)?(?:\.\w+)?', expr.strip()):
                res = (1, 1, 'per_stack', 'none')
            else:
                res = _resolve_amount(site_code, expr, get)
        if q.amount_kind in ('flat', 'per_stack') and (q.amount or q.amount_upg):
            if res is None:
                if len(sites) == 1 and re.search(r'[*+/]|\bresult\b', sites[0][1]):
                    continue                            # an expression the scan cannot have read (damage x stacks)
            elif res[2] == 'per_stack' and q.amount_kind == 'flat' and d.source & 8:
                pass                                    # inherited: the card's own stacks, already flat
            elif (res[2], float(res[0])) != (q.amount_kind, float(q.amount)):
                continue                                # the scan's amount is not the Apply's amount: say nothing
        elif res:
            q.amount, q.amount_upg, q.amount_kind, q.count_of = res
        else:
            continue
        q.trigger = trig_fix.get(q.trigger, q.trigger)
        text = [c for c in kept if c.source & 2]
        same = [c for c in text if c.trigger == q.trigger]
        # the condition of the apply: the code's guard, read from the text clause of the same trigger
        consider = kind != 'card' or bool(d.source & 8) or any(_guarded(site_code, p) for p, _ in sites)
        if consider:
            pool = same if same else text
            key = lambda c: (c.cond, c.cond_n, c.cond_n_upg, c.cond_power, c.trig_filter, tuple(c.filters))
            conds = {key(c): c for c in pool if c.cond != 'none'}
            if not conds and kind == 'card' and not d.source & 8:
                conds = {key(c): c for c in text if c.cond != 'none'}
            if len(conds) > 1 or (kind == 'card' and not d.source & 8 and not conds) \
                    or any(k[0] in ('unknown', 'other') for k in conds):
                item.notes.append(f'v7: {d.power} not restored: its condition is not decoded')
                continue
            if conds:
                src = next(iter(conds.values()))
                q.cond, q.cond_n, q.cond_n_upg, q.cond_power = src.cond, src.cond_n, src.cond_n_upg, src.cond_power
                q.trig_filter, q.filters = src.trig_filter, src.filters
        # the trigger's card filter and the frequency of a same-trigger text clause that applies a status
        # (an event trigger only: on on_play the filter is a condition of the play)
        filt = {(c.trig_filter, tuple(c.filters)) for c in same}
        if len(filt) == 1 and q.trig_filter == 'any' and q.trigger != 'on_play':
            q.trig_filter, q.filters = next(iter(filt))
        sib = {(c.freq, c.freq_n, c.freq_n_kind) for c in same if c.effect == 'apply_power'}
        if len(sib) == 1 and q.freq == 'none' and kind == 'power' and q.trigger in ('turn_start', 'turn_end'):
            q.freq, q.freq_n, q.freq_n_kind = next(iter(sib))
        cls.append(q)
        named.add(d.power)
        item.notes.append(f'v7: the status the play applies is named: {d.power}')


def _ccp_powers() -> set:
    return {pid for pid, src in POWER_SRC.items() if re.search(r'\bModifyCardPlayCount\s*\(', _code(src))}


def _round2(item, cls, code, low, dropped):
    kind = item.kind
    # 19: ModifyCardPlayCount -> replay
    ccp = _ccp_powers()
    own = bool(re.search(r'\bModifyCardPlayCount\s*\(', code))
    applied = {c.power for c in cls if c.effect == 'apply_power'} | {d.power for d in dropped if d.effect == 'apply_power'}
    if own or (applied & ccp):
        for c in cls:
            if c.effect == 'autoplay' and c.pile == 'none' and c.pile_to == 'none':
                c.effect = 'replay'
                item.notes.append('v7: played an extra time (ModifyCardPlayCount): replay')

    # 20: no further draws this turn
    if re.search(r'\b(?:cannot|may not) draw (?:any more|additional) cards this turn\b', low):
        for c in cls:
            if c.effect == 'play_restriction' and c.scope == 'self':
                c.effect, c.amount, c.amount_upg, c.amount_kind = 'draw_mod', 0, 0, 'times'
                c.amount_kind_upg = None
                if c.trigger == 'on_play':
                    c.trigger = 'passive'

    # 21: copies of the chosen card
    if re.search(r'\bcop(?:y|ies) of (?:that|the chosen) card\b', low) and 'CardSelectCmd.FromHand' in code:
        for c in cls:
            if c.effect == 'create_card' and not c.card:
                _add_flag(c, 'copy_of_chosen')

    # 22: unpowered damage
    if 'DamageCmd.Attack' not in code:
        calls = []
        for m in re.finditer(r'CreatureCmd\.Damage\s*\(', code):
            calls.append(' '.join(_call_args(code, m.end() - 1)))
        unp_consts = set(re.findall(r'\b(\w+)\s*=\s*[^;]*ValueProp\.Unpowered', code))
        unp_var = bool(re.search(r'new\s+DamageVar\([^;]*ValueProp\.Unpowered', code))

        def unpowered(a):
            return 'Unpowered' in a or any(re.search(r'\b' + k + r'\b', a) for k in unp_consts) or (
                unp_var and re.search(r'Vars\.Damage\b', a) and 'ValueProp' not in a)
        if calls and all(unpowered(a) for a in calls):
            for c in cls:
                if c.effect in ('damage', 'self_damage') and 'unpowered' not in c.flags:
                    _add_flag(c, 'unpowered')

    if kind == 'power':
        # 23: hit reactions for powered attacks only
        hooks = ' '.join(_bodies(code, r'(?:Before|After)DamageReceived\w*'))
        if 'IsPoweredAttack()' in hooks:
            for c in cls:
                if c.trigger == 'attacked':
                    _add_flag(c, 'powered_attacks')
        # 24: removed when the applier dies
        death = ' '.join(_bodies(code, r'AfterDeath'))
        if re.search(r'\bApplierId\b|_casterIds\b', death) and re.search(r'PowerCmd\.Remove\w*\s*\(', death):
            for c in cls:
                _add_flag(c, 'until_applier_dies')
        # 25: the first turn end after an enemy applied it on its own turn is skipped
        if 'WasJustAppliedByEnemy' in code:
            for c in cls:
                if c.trigger == 'turn_end':
                    _add_flag(c, 'skip_turn_applied')
