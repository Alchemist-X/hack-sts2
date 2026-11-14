"""Descriptor v5 rules for the Fool's mechanics (v0.113.0): arrows, Shoot, Impale / Dislodge, Aim, the melody tags.

Item-level rules over the official text's sentences (and, for the melody tags, the def's canonical tags), applied after
rules_v3 / rules_v4 (gen_effects.describe). Same principles as before: a rule says only what the text (or the def's
static tags) states; a part it cannot decode stays an explicit unknown; rules, not per-item patches. The vocabulary
(appended in descriptor.py v5):

- effect `shoot` (scope = the damage clause's target, repeat = its hits): the attack is an Arrow shot. Game rule
  (Fool kernel, AttackCommand.FromArrow): it fires one of your Retrieved Arrows and Impales the target. Added next to
  the damage clause of every "Shoot an Arrow to deal ..." sentence; the damage clause is unchanged.
- effect `dislodge` ("Dislodge", imperative), `arrow_slot` ("Gain N additional Arrows"), `extra_hits` ("Hits an
  additional time for each Melody you have": amount 1 per_count melodies), `aim_mod` ("Aim affects this card N times":
  amount N, kind times), `gain_melody` (melody tag rule below).
- triggers `arrow_shot` ("Whenever you Shoot an Arrow"), `impale` ("Whenever you Impale an enemy"), `dislodge`
  ("The first time you Dislodge an Arrow each turn" / "Whenever you Dislodge"), `melody_gained` ("Whenever you gain a
  [Wah|Cho|Ki] Melody": filter_mask wah / cho / ki, none = any; "When you gain every Melody": + cond all_melodies).
- conditions `enemy_impaled` ("If the enemy is Impaled"), `has_arrow` ("If you have an Arrow"), `has_melody` ("if you
  have a Wah Melody or Ki Melody": filter_mask), `dislodges_arrow` ("If this Dislodges an Arrow").
- card filters `shoot` ("a card that can Shoot"), `wah` / `cho` / `ki` (the quoted names "Wah", "Cho", "Ki"), `tarot`
  ("a random Tarot card"); counts `melodies` ("for each Melody you have"), `sadness_created_this_combat`.
- Aim (AIM_POWER "Your next Arrow deals {Amount} more damage"): the damage modifier's object is an Arrow shot
  (obj shoot) and it is used once (freq limited_uses 1, the v4 contract for "the next N ...").
- IMPALED_POWER ("This Arrow is Dislodged after you hit this enemy {HitCounter} more times", holder frame = the
  impaled enemy): trigger attacked, effect dislodge, freq every_n with the count NOT encoded (HitCounter is the
  power's display number, not its stacks): unknown = 1.
- melody tag rule (code): a card whose def declares CardTag.Wah / Cho / Ki (`CanonicalTags`) lights that Melody when it
  is the first card with the tag the player finishes playing this turn (MelodyCmd.PlayedThisTurn, the Fool combat UI):
  clause on_play, cond first_play_this_turn, effect gain_melody, obj = the tag(s), scope self.
"""
from __future__ import annotations

import re

from descriptor import Clause

_TAGS = ('wah', 'cho', 'ki')
_TAG_DECL = re.compile(r'ReadOnlyCollection<CardTag>\s+Tags\s*=\s*Array\.AsReadOnly\(new\[\]\s*\{([^}]*)\}')


def _sents(text: str) -> list[str]:
    from text_effects import sentences
    return sentences(text or '')


def _amount(tok, get):
    from text_effects import _resolve_amount
    return _resolve_amount(tok, get, 'card') if tok else None


def _of(item, si, single):
    """The clauses of sentence si (a single-sentence text: every text clause)."""
    return [c for c in item.clauses if c.sent == si or (single and c.sent < 0 and c.source & 2)]


def _set_cond(cls, cond, filters=()):
    for c in cls:
        if c.cond in ('none', 'unknown', 'other'):
            was_unknown_cond = c.cond == 'unknown'
            c.cond = cond
            if filters:
                c.filters = tuple(dict.fromkeys(tuple(c.filters) + tuple(filters)))
            if was_unknown_cond and c.effect != 'unknown' and c.unknown and c.amount_kind != 'none':
                c.unknown = 0          # the cond was the only undecoded part (text_clauses: unknown = cond unknown)


def _new(trig, effect, si, **kw):
    c = Clause(trigger=trig, effect=effect, source=2)
    c.sent = si
    for k, v in kw.items():
        setattr(c, k, v)
    return c


def _replace_unknown(item, cls, new):
    """Put `new` in place of the sentence's unknown-effect clause (or append it)."""
    for c in cls:
        if c.effect == 'unknown':
            i = item.clauses.index(c)
            item.clauses[i] = new
            return
    item.clauses.append(new)


def _melody_filters(s: str) -> tuple:
    return tuple(t for t in _TAGS if re.search(r'\b' + t + r'\b', s))


def post_rules(item, get, def_text: str = '') -> list:
    kind = item.kind
    text = item.text or ''
    sents = _sents(text)
    single = len(sents) == 1
    default_trig = {'card': 'on_play', 'potion': 'on_play', 'relic': 'passive', 'power': 'passive'}[kind]
    for si, s in enumerate(sents):
        low = s.lower()
        cls = _of(item, si, single)
        # ---- triggers
        trig, tfilt, tcond = None, (), None
        m = re.search(r'\bwhenever you shoot an arrow\b', low)
        if m:
            trig = 'arrow_shot'
        elif re.search(r'\bwhenever you impale an enemy\b', low):
            trig = 'impale'
        elif re.search(r'\b(?:the first time|whenever) you dislodge an arrow\b', low):
            trig = 'dislodge'
        else:
            mm = re.search(r'\bwhenever you gain an? ((?:wah|cho|ki) )?melody\b', low)
            if mm:
                trig, tfilt = 'melody_gained', _melody_filters(mm.group(1) or '')
            elif re.search(r'\bwhen you gain every melody\b', low):
                trig, tcond = 'melody_gained', 'all_melodies'
        if trig:
            for c in cls:
                # card_played: the older rules read "Whenever you gain a Melody" as a card play (a Melody is gained by
                # the first play of a tagged card in a turn, but not by every play): replaced
                if c.trigger in ('unknown', 'none', default_trig, 'passive', 'card_played'):
                    c.trigger = trig
                    if tfilt:
                        c.filters = tuple(dict.fromkeys(tuple(c.filters) + tfilt))
                    if tcond:
                        c.cond = tcond
                    if trig == 'dislodge' and re.search(r'\beach turn\b', low) and c.freq == 'none':
                        c.freq = 'once_per_turn'
        mm = re.search(r'\bwhenever you create an? (sadness|joy)\b', low)
        if mm:
            for c in cls:
                if c.trigger in ('unknown', 'none', default_trig, 'passive', 'card_created'):
                    c.trigger, c.trig_card = 'card_created', mm.group(1).upper()
        # ---- conditions
        if re.search(r'\bif (?:the enemy|the target|it) is impaled\b', low):
            _set_cond(cls, 'enemy_impaled')
        elif re.search(r'\bif you have an arrow\b', low):
            _set_cond(cls, 'has_arrow')
        elif re.search(r'\bif this dislodges an arrow\b', low):
            _set_cond(cls, 'dislodges_arrow')
        else:
            mm = re.search(r'\bif you have an? ((?:wah|cho|ki) melody(?: or (?:an? )?(?:wah|cho|ki) melody)?)', low)
            if mm:
                _set_cond(cls, 'has_melody', _melody_filters(mm.group(1)))
        cond = next((c.cond for c in cls if c.cond != 'none'), 'none')
        # ---- effects
        if kind == 'card' and re.search(r'(?<!you )\bshoot an arrow to deal\b', low) and trig is None:
            for d in [c for c in cls if c.effect == 'damage']:
                item.clauses.append(_new(d.trigger, 'shoot', si, scope=d.scope or 'one_enemy', amount=1, amount_upg=1,
                                         amount_kind='flat', repeat=d.repeat, repeat_upg=d.repeat_upg, cond=d.cond))
                break
        if re.search(r'(?:^|, |\band )dislodge\b(?! an arrow)', low) and not any(c.effect == 'dislodge' for c in cls):
            item.clauses.append(_new(cls[0].trigger if cls else default_trig, 'dislodge', si, scope='one_enemy',
                                     amount=1, amount_upg=1, amount_kind='flat', cond=cond))
        mm = re.search(r'\bgain (\{\w+\}|\d+) additional arrows?\b', low)
        if mm:
            r = _amount(mm.group(1), get)
            new = _new(default_trig if kind != 'power' else 'passive', 'arrow_slot', si, scope='self')
            if r and r[2] == 'flat':
                new.amount, new.amount_upg, new.amount_kind, new.var = r
            else:
                new.unknown = 1
            _replace_unknown(item, cls, new)
        mm = re.search(r'\baim affects this card (\{\w+\}|\d+) times\b', low)
        if mm:
            r = _amount(mm.group(1), get)
            new = _new(default_trig, 'aim_mod', si, scope='this_card', amount_kind='times')
            if r and r[2] == 'flat':
                new.amount, new.amount_upg, new.var = r[0], r[1], r[3]
            else:
                new.unknown = 1
            _replace_unknown(item, cls, new)
        if re.search(r'\bhits an additional time for each melody you have\b', low):
            d = next((c for c in item.clauses if c.effect == 'damage'), None)
            new = _new(default_trig, 'extra_hits', si, scope=d.scope if d else 'one_enemy', amount=1, amount_upg=1,
                       amount_kind='per_count', count_of='melodies')
            _replace_unknown(item, cls, new)
        if re.search(r'\bfor each melody you have\b', low):
            for c in cls:
                if c.amount_kind in ('per_count', 'equal_to') and c.count_of in ('none', 'other'):
                    c.count_of = 'melodies'
        if re.search(r'\bfor each sadness you have created this combat\b', low):
            for c in cls:
                if c.amount_kind in ('per_count', 'equal_to') and c.count_of in ('none', 'other'):
                    c.count_of = 'sadness_created_this_combat'
        # ---- object filters
        add = ()
        if re.search(r'\bcards? that can shoot\b', low):
            add += ('shoot',)
        if re.search(r'\btarot cards?\b', low):
            add += ('tarot',)
        q = tuple(t for t in _TAGS if re.search(r'"' + t + r'"', low))
        if q and not re.search(r'cards containing', low):
            add += q
        if add:
            for c in cls:
                if c.effect in ('create_card', 'select_to_hand', 'exhaust', 'autoplay', 'replay', 'discard', 'retain',
                                'upgrade', 'transform', 'cost_change'):
                    c.obj = tuple(dict.fromkeys(tuple(c.obj) + add))
        # Aim: "Your next Arrow deals {Amount} more damage"
        if re.search(r'\byour next arrow deals\b', low):
            for c in cls or [c for c in item.clauses if c.effect == 'damage_mod']:
                if c.effect == 'damage_mod':
                    c.obj = tuple(dict.fromkeys(tuple(c.obj) + ('shoot',)))
                    if c.freq == 'none':
                        c.freq, c.freq_n = 'limited_uses', 1
        if re.search(r'^arrows deal\b', low):
            for c in cls:
                if c.effect == 'damage_mod':
                    c.obj = tuple(dict.fromkeys(tuple(c.obj) + ('shoot',)))
        # IMPALED_POWER
        if kind == 'power' and re.search(r'\bthis arrow is dislodged after you hit this enemy\b', low):
            new = _new('attacked', 'dislodge', si, scope='self', freq='every_n', unknown=1)
            _replace_unknown(item, cls, new)
    # ---- melody tag rule (the def's canonical tags)
    if kind == 'card' and def_text:
        m = _TAG_DECL.search(def_text)
        tags = tuple(t.lower() for t in re.findall(r'CardTag\.(Wah|Cho|Ki)\b', m.group(1))) if m else ()
        if tags and not any(c.effect == 'gain_melody' for c in item.clauses):
            item.clauses.append(_new('on_play', 'gain_melody', -1, cond='first_play_this_turn', obj=tags, scope='self',
                                     amount=1, amount_upg=1, amount_kind='flat', source=1))
    return item.clauses
