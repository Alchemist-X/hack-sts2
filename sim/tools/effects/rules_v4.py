"""Descriptor v4 rules (design: docs/effect-descriptors-2026-11-14.md, section "Descriptor v4").

Three entry points, called from the existing modules so that gen_effects.py stays almost untouched:

- `sentence_fields` (from text_effects._post_sentence): phrase rules on the clauses of one sentence: counts on
  frequencies ("the first N ... each turn", "the next N ..."), "free" as set_to 0, source / destination piles, status
  filters of triggers, card filters of modifiers, rooms and other object limits.
- `upgrade_alternatives` (from text_effects.text_clauses): reads both branches of {IfUpgraded:show:A|B} and writes the
  upgraded branch into the *_upg fields of the base clauses.
- `merge_text_v4` (from rules_v3.merge_text_v3) and `post_rules` (from rules_v3.post_rules): carry the text's v4 fields
  over the code clause in the merge; item-level rules on the merged clause list.

Every rule records itself in the item's notes (item-level) or is visible in `--explain`; a part the rules cannot decode
becomes an explicit unknown marker (`unknown = 1`), never a guess.
"""
from __future__ import annotations

import difflib
import re

from descriptor import Clause

PILE_WORDS = {'hand': 'hand', 'draw pile': 'draw', 'discard pile': 'discard', 'deck': 'deck', 'exhaust pile': 'exhaust'}
_COUNT_TOK = r'(\{\w+\}|\d+|an?|one|two|three)'


def _count(tok, vars_get, item_kind, resolve):
    """A count token -> (n, n_upg, kind) with kind flat / per_stack; None when unresolved."""
    if tok is None:
        return 1, 1, 'flat'
    r = resolve(tok, vars_get, item_kind)
    if not r:
        return None
    if r[2] == 'per_stack':
        return 1, 1, 'per_stack'
    if r[2] == 'flat' and (r[0] or r[1]):
        return int(r[0]), int(r[1]), 'flat'
    return None


def _filters(phrase):
    from text_effects import _filters_in
    return tuple(f for f in _filters_in(phrase) if f != 'any')


def _set_count(c, cnt, freq):
    c.freq = freq
    if cnt is None:
        c.freq_n, c.freq_n_upg, c.freq_n_kind, c.unknown = 0, None, 'none', 1
        return
    c.freq_n, c.freq_n_kind = cnt[0], cnt[2]
    c.freq_n_upg = cnt[1] if cnt[1] != cnt[0] else None


# ------------------------------------------------------------------------------------------------ rule 1: counts

# "The first {Amount} cards drawn each turn", "The first 3 card rewards you see", "The first 2 cards you play"
_FIRST_N = re.compile(r'\bthe first ' + _COUNT_TOK.replace('|an?|one|two|three', '') + r' ([^.,;]*)')
# "The next Skill you play", "Your next {Amount} Attacks", "the next card you play this turn"
_NEXT_CARDS = re.compile(r'\b(?:your|the) next (?:' + _COUNT_TOK + r' )?((?:ethereal |non-\w+ )?'
                         r'(?:cards?|attacks?|skills?|powers?|shivs?))\b(?! (?:of|in) your)')
_NEXT_TIMES = re.compile(r'\bthe next ' + _COUNT_TOK + r' times\b')
_PLAYED_EFFECTS = {'autoplay', 'select_to_hand', 'replay'}


def _rule_counts(made, low, trig, item_kind, vars_get, resolve):
    m = _FIRST_N.search(low)
    if m:
        cnt = _count(m.group(1), vars_get, item_kind, resolve)
        rest = low[m.end(1):]
        freq = ('once_per_turn' if re.search(r'\beach turn\b', rest) else
                'once_per_combat' if re.search(r'\beach combat\b', rest) else 'limited_uses')
        played = re.match(r' (?:[\w-]+ )*?(?:cards?|attacks?|skills?|powers?|shivs?)(?: or \w+)? you play', rest)
        for _p, c in made:
            if c.effect == 'unknown' or c.freq not in ('none', 'once_per_turn', 'once_per_combat', 'limited_uses'):
                continue
            _set_count(c, cnt, freq)
            if played and c.trigger == 'passive' and c.effect in _PLAYED_EFFECTS:
                c.trigger = 'card_played'          # "The first N cards you play each turn are played an extra time"
        return
    m = _NEXT_CARDS.search(low)
    if m and not re.search(r'\bnext (?:\{\w+\} |\d+ )?(?:turns?|combats?|act|rooms?|orb)\b', low[m.start():m.end() + 8]):
        cnt = _count(m.group(1), vars_get, item_kind, resolve)
        fl = _filters(m.group(2))
        for _p, c in made:
            if c.effect == 'unknown':
                continue
            if fl and not [f for f in c.filters if f != 'any'] and c.trig_filter == 'any' \
                    and c.trigger in ('passive', 'on_play'):
                c.filters, c.trig_filter = fl, fl[0]   # "The next Ethereal card you play": the modifier's filter
            if c.freq == 'this_turn' and c.duration == 'none':
                c.duration = 'this_turn'           # the frequency column now holds the count; "this turn" is kept
            _set_count(c, cnt, 'limited_uses')    # consumed by the next N matching cards
            if c.duration == 'none':
                c.duration = 'until_played'
        return
    m = _NEXT_TIMES.search(low)
    if m:
        cnt = _count(m.group(1), vars_get, item_kind, resolve)
        for _p, c in made:
            if c.effect != 'unknown' and c.freq in ('none', 'limited_uses'):
                _set_count(c, cnt, 'limited_uses')
                if c.effect == 'hp_loss_mod' and re.search(r'\bprevent the next\b', low):
                    c.amount, c.amount_upg, c.amount_kind, c.var = 0, 0, 'set_to', ''   # the HP loss becomes 0


# ------------------------------------------------------------------------------------------------ rule 7: free

def _rule_free(made, low):
    """"costs 0" / "free to play": the cost becomes 0 (set_to 0); flat 0 would read as "changes by 0".
    "cards ... that do not cost 0" is a filter of another clause, not a cost change: no cost_change clause; the
    filter has no column, so the clause it limits gets the unknown marker."""
    if re.search(r"\bthat (?:do not |don't |does not )?costs? ", low):
        drop = [x for x in made if x[1].effect == 'cost_change']
        if drop:
            made[:] = [x for x in made if x[1].effect != 'cost_change']
            for _p, c in made:
                c.unknown = 1
    for _p, c in made:
        if c.effect == 'cost_change' and (c.var == 'free' or (
                c.amount_kind == 'flat' and c.amount == 0 and c.amount_upg == 0 and re.search(r'\bcosts? 0\b', low))):
            c.amount, c.amount_upg, c.amount_kind = 0, 0, 'set_to'


# ------------------------------------------------------------------------------------------------ rule 2 helpers

ORB_WORDS = {'lightning': 'LIGHTNING_ORB', 'frost': 'FROST_ORB', 'dark': 'DARK_ORB', 'plasma': 'PLASMA_ORB',
             'glass': 'GLASS_ORB'}


def _rule_named_cards(made, low, lex, vars_get, item_kind, resolve):
    """"Add a Soul+", "Shivs+": the named card is created upgraded (obj upgraded). "Transform ... into Fuel": card_id
    is the card it becomes; "into Fuel+" (an upgraded result) has no column: unknown marker. "Add X Souls": X."""
    for pos, c in made:
        seg = re.split(r'[.;]', low[pos:])[0]
        if c.effect == 'create_card' and c.card and re.search(r"\b[a-z][a-z' ]+?\+(?=[\s.,]|$)", seg) \
                and not re.search(r'\bx\+', seg) and 'upgraded' not in c.obj:
            c.obj = tuple(c.obj) + ('upgraded',)
        if c.effect == 'transform' and not c.card and lex is not None and lex.card_re is not None:
            tm = re.search(r"\binto (?:an? )?([a-z][a-z' ]+?)(\+)?(?:[.,;]|$)", seg)
            cm = lex.card_re.fullmatch(tm.group(1)) if tm else None
            if cm and lex.card_titles.get(cm.group(1)):
                c.card = lex.card_titles[cm.group(1)]
                if tm.group(2):
                    c.unknown = 1                  # the result is the upgraded card: no column says so
        if c.effect in ('create_card', 'channel_orb', 'summon') and re.match(r'(?:add|shuffle|create|channel|summon) '
                                                                            r'x(?:\+\d+)?\b', seg):
            c.amount, c.amount_upg, c.amount_kind = 1, 1, 'x_cost'   # "Add X Souls", "Channel X Lightning"
            c.var, c.count_of = '', 'none'
        if c.effect in ('transform', 'upgrade', 'exhaust', 'discard', 'enchant', 'remove_card') \
                and re.search(r'\bany number of\b', seg):
            c.amount, c.amount_upg, c.amount_kind, c.var, c.unknown = 0, 0, 'none', '', 1   # a count the player picks
            c.any_number = True
        if c.effect == 'evoke_orb' and c.amount_kind in ('none', 'flat') and re.search(r'\bevoke all (?:of )?your orbs\b', seg):
            c.amount, c.amount_upg, c.amount_kind = 1, 1, 'all'   # "Evoke all of your Orbs"
        if c.effect in ('evoke_orb', 'channel_orb', 'other', 'autoplay', 'summon') and c.repeat in (0, 1) \
                and re.search(r'\bx(?:\+\d+)? times\b', seg):
            c.repeat, c.repeat_upg = -1, None      # "Evoke your rightmost Orb X times"


def _rule_twice(made, low):
    """"Evoke your rightmost Orb twice", "Trigger ... all Dark Orbs twice": a one-effect sentence done two times."""
    real = [c for _p, c in made if c.effect != 'unknown']
    if len(real) == 1 and re.search(r'\btwice\.?$', low) and real[0].repeat in (0, 1) \
            and real[0].effect not in ('damage', 'double'):
        real[0].repeat = real[0].repeat_upg = 2
    for _p, c in made:                             # "Trigger all Lightning against the enemy": the orbs it names
        if c.effect == 'other' and not c.orb and re.search(r'\btrigger\b', low):
            om = re.search(r'\b(lightning|frost|dark|plasma|glass)\b', low)
            if om:
                c.orb = ORB_WORDS[om.group(1)]
            if re.search(r'against the enemy', low):
                c.scope = 'one_enemy'


# ------------------------------------------------------------------------------------------------ rule 3: holder frame

_HOLDER_RE = re.compile(r"\b(?:this enemy|this creature)(?:'s)? (?:loses?|gains?|takes?|deals?)\b|"
                        r"\bto this (?:enemy|creature)\b")


def _rule_holder_frame(made, low, item_kind):
    """A power row is described from its holder's side: "self" is the creature holding the power. In a power's text
    "this enemy" / "this creature" is the holder ("Whenever you play a card this turn, this enemy loses N HP":
    Strangle, held by the enemy -> lose_hp TO self), and "a random enemy loses" is a random enemy."""
    for pos, c in made:
        if c.effect == 'lose_hp' and c.scope == 'one_enemy' and re.search(r'\ba random enemy loses\b', low):
            c.scope = 'random_enemy'
    if item_kind != 'power':
        return
    for pos, c in made:
        if c.scope in ('one_enemy', 'all_enemies', 'random_enemy') and c.effect in (
                'lose_hp', 'apply_power', 'block', 'damage', 'self_damage', 'heal', 'stun', 'damage_mod') \
                and _HOLDER_RE.search(low) and not re.search(r'\b(?:all |a random |another )?enem(?:y|ies)\b',
                                                              _HOLDER_RE.sub(' ', low)):
            c.scope = 'self'
            c.holder_self = True


# ------------------------------------------------------------------------------------------------ rule 5: filters

_MOD_EFFECTS = {'damage_mod', 'block_mod', 'cost_change', 'hit_all', 'replay', 'autoplay', 'retain', 'afflict',
                'play_restriction'}
_SUBJECT = re.compile(r"(?:^|, )(?:your |all |the )?((?:0 ?energy |zerocost |\d+ ?energy )?(?:ethereal |non-\w+ )?"
                      r"(?:attacks?|skills?|powers?|shivs?|cards?)(?: or (?:attacks?|skills?|powers?))?)"
                      r"(?: in your hand)? (?:now )?(?:deal|cost|gain|are|hit|is)")


def _rule_filters(made, low, trig, lex):
    """Filters the text names that defaulted to "any": the cards a modifier is about ("Next turn, Attacks deal double
    damage": attack), a card named as the subject ("Sovereign Blade deals double damage": card_id; "Sovereign Blade
    now gains N Block": when it is played, trig_card), the card a trigger names ("Whenever you play a Soul":
    trig_card) and the status a trigger names ("Whenever you apply Poison", "The first time you gain Strength":
    trig_power)."""
    sm = _SUBJECT.search(low)
    fl = _filters(sm.group(1)) if sm else ()
    for _p, c in made:
        if fl and c.effect in _MOD_EFFECTS and not [f for f in c.filters if f != 'any'] and c.trig_filter == 'any' \
                and not c.card:
            c.filters, c.trig_filter = fl, fl[0]
    if lex is None:
        return
    if lex.card_re is not None:
        cm = re.match(r"([a-z][a-z' ]+?) (?:now )?(deals?|gains?|hits?|is|are)\b", low)
        cid = lex.card_titles.get(cm.group(1)) if cm and lex.card_re.fullmatch(cm.group(1)) else None
        if cid:
            for _p, c in made:
                if c.effect in ('block', 'apply_power', 'heal', 'energy', 'draw') and cm.group(2).startswith('gain') \
                        and c.trigger in ('passive', 'on_play'):
                    c.trigger, c.trig_card, c.scope = 'card_played', cid, 'self'   # "Sovereign Blade now gains N Block"
                elif c.effect not in ('forge', 'unknown') and not c.card:
                    c.card = cid                   # the modifier's object card
        tm = re.search(r"\b(?:whenever|every time|each time|the first time) you play (?:a |an )?([a-z][a-z' ]+?)(?:,| each| this|$)",
                       low)
        tid = lex.card_titles.get(tm.group(1)) if tm and lex.card_re.fullmatch(tm.group(1)) else None
        if tid and tm.group(1).rstrip('s') not in ('shiv', 'strike', 'defend', 'attack', 'skill', 'power', 'card'):
            for _p, c in made:
                if c.trigger == 'card_played' and not c.trig_card:
                    c.trig_card = tid
    if lex.power_re is not None:
        names = lex.power_re.pattern[3:-3]
        pm = re.search(r"\b(?:whenever|every time|each time|the first time) you (apply|gain) (" + names + r")\b", low)
        if pm:
            pid = lex.power_titles.get(pm.group(2), '')
            for _p, c in made:
                if c.effect == 'unknown':
                    continue
                if c.trigger in ('passive', 'power_applied'):
                    c.trigger, c.trig_power = 'power_applied', pid
                if c.effect == 'double' and not c.power and re.search(r'double the amount gained', low):
                    c.power = pid                  # Ruined Helmet: the Strength gained is doubled


# ------------------------------------------------------------------------------------------------ rule 4: piles

_LEX = {}


def lex_cards(title):
    lex = _LEX.get('lex')
    if lex is None or lex.card_re is None or not lex.card_re.fullmatch(title):
        return ''
    return lex.card_titles.get(lex.card_re.fullmatch(title).group(1), '')


def _rule_piles(made, low, vars_get, item_kind, resolve):
    """The pile contract: `pile` is the SOURCE pile of the cards a clause acts on (create_card / add_curse: the
    destination, the cards have no source); `pile_to` is where moved or created cards go. select_to_hand: "from your
    Discard Pile" -> pile discard, "into your Hand" -> pile_to hand, "on top of your Draw Pile" -> pile_to draw;
    "choose a card from it" after "shuffle your Draw Pile" -> pile draw. "this card" / "this" is the card itself."""
    for pos, c in made:
        if c.effect == 'select_to_hand':
            dest = ('draw' if re.search(r'\bon (?:the )?top of your draw pile', low) else
                    'hand' if re.search(r'\b(?:into|to) your hand\b', low) else 'none')
            sm = (re.search(r'\bfrom (?:your|the) (discard pile|draw pile|hand|exhaust pile)\b', low)
                  or re.search(r'\b(?:cards?|attacks?|skills?|powers?) in your (draw pile|discard pile|exhaust pile)\b', low)
                  or re.search(r'\bshuffle your (draw pile)\b.*\bfrom it\b', low))
            c.pile, c.pile_to = (PILE_WORDS[sm.group(1)] if sm else 'none'), dest
            c.pile_text = True
            if re.search(r'\b(?:put|return) this(?: card)? (?:on|into|to)\b', low):
                c.scope = 'this_card'              # "Put this card on top of your Draw Pile", "put this into your Hand"
            if re.search(r'\bput (?:all|every)\b', low) and c.amount_kind in ('none', 'flat', 'per_count'):
                c.amount, c.amount_upg, c.amount_kind, c.count_of = 1, 1, 'all', 'none'   # "Put ALL 0-cost cards ..."
            if c.amount_kind in ('none', 'per_count') and c.amount == 0:
                am = re.search(r'\b(?:put|return) (an?|one|\d+|\{\w+\}) ', low)
                r = resolve(am.group(1), vars_get, item_kind) if am else None
                if r and r[2] in ('flat', 'per_stack'):
                    c.amount, c.amount_upg, c.amount_kind, c.var, c.count_of = r[0], r[1], r[2], r[3], 'none'
            cm = re.search(r"\bput ([a-z][a-z' ]+?) into your hand", low)
            if cm and not c.card and lex_cards(cm.group(1)):
                c.card = lex_cards(cm.group(1))     # "Put Sovereign Blade into your Hand from anywhere"
        elif c.effect == 'shuffle_into_draw':
            c.pile_to = 'draw'
            sm = re.search(r'\bshuffle your (discard pile|hand)\b', low)
            if sm:
                c.pile = PILE_WORDS[sm.group(1)]
    prev = None
    for pos, c in made:                            # "... into your Hand and Upgrade it / them": the cards just moved
        if prev is not None and prev.effect == 'select_to_hand' and c.effect in ('upgrade', 'enchant', 'cost_change',
                                                                                 'retain', 'afflict') \
                and re.search(r'\b' + c.effect[:5] + r'\w* (?:it|them)\b', low):
            c.pile = prev.pile_to if prev.pile_to != 'none' else c.pile
            c.amount, c.amount_upg, c.amount_kind, c.var, c.count_of = (prev.amount, prev.amount_upg, prev.amount_kind,
                                                                        prev.var, prev.count_of)
            c.obj = prev.obj
        prev = c


# ------------------------------------------------------------------------------------------------ rule 6: limits

_ROOM_WORDS = [(r'\? rooms?', 'question_room'), (r'\btreasure (?:chest|room)s?\b', 'treasure'),
               (r'\b(?:normal|regular) (?:enemies|enemy combats?|combats?)\b', 'monster'), (r'\belites? drop\b', 'elite'),
               (r'\bbosse?s? drops?\b', 'boss')]
_REWARD_OBJ = re.compile(r'\b(?:upgrade|enchant|transform)\w* (?:all |each |every )?(?:cards in )?(?:your )?'
                         r'(?:first (?:\d+ )?)?card rewards?\b|\bcard rewards? you see are upgraded\b|'
                         r'\bcards? in (?:each|your first|every) card reward\b')
_RARITY_PARTS = re.compile(r'(\d+) (common|uncommon|rare) cards?\b')


def _rule_limits(made, low, vars_get=None, item_kind='', resolve=None):
    """Object and location limits a general phrase states: the room a trigger / effect is limited to ("Whenever you
    enter a ? room", "Normal enemies drop", "The first Treasure Chest"); the cards of a card reward as the object
    (pile reward: "Upgrade all card rewards", "Enchant all cards in your first card reward"); "the first <thing>"
    without "each turn / combat" is one use; "Channel 7 Orbs" as the trigger's count (trig_n); "a copy of this card"
    names the card itself (filled in post_rules); "2 Common, 2 Uncommon and 1 Rare card" is one clause per rarity."""
    room = next((r for rx, r in _ROOM_WORDS if re.search(rx, low)), 'none')
    for _p, c in made:
        if room != 'none' and c.room == 'none' and c.effect != 'unknown':
            c.room = room
        if c.effect in ('upgrade', 'enchant', 'transform', 'reward_mod') and _REWARD_OBJ.search(low):
            c.pile = 'reward'
            if re.search(r'\bcard rewards? you see are upgraded\b', low) and c.amount_kind in ('none', 'flat'):
                c.amount, c.amount_upg, c.amount_kind = 1, 1, 'all'   # every card of those rewards
        if c.trigger == 'orb_event' and not c.trig_n:
            om = re.search(r'\b(?:channel|evoke) (\{\w+\}|\d+) orbs\b', low)
            cnt = _count(om.group(1), vars_get, item_kind, resolve) if om and resolve else None
            if cnt and cnt[2] == 'flat':
                c.trig_n = cnt[0]        # "The first time you Channel 7 Orbs each combat"
        if c.trigger == 'map' and not c.trig_n:
            om = re.search(r'\bafter entering (\{\w+\}|\d+) (?:more )?\? rooms\b', low)
            cnt = _count(om.group(1), vars_get, item_kind, resolve) if om and resolve else None
            if cnt and cnt[2] == 'flat':
                c.trig_n, c.freq = cnt[0], 'one_shot'   # Dowsing: after the 5th ? room
        if re.search(r'\bcopy of this card\b', low) and c.effect == 'create_card' and not c.card:
            c.copy_self = True
    fm = re.search(r'\b(?:the|your) first (?!time\b|\d)(?:[\w-]+ ){0,2}?(card rewards?|treasure chests?)\b', low)
    if fm and not re.search(r'\beach (?:turn|combat)\b', low):
        for _p, c in made:
            if c.effect != 'unknown' and c.freq == 'none' and c.trigger not in ('pickup',):
                c.freq, c.freq_n, c.freq_n_kind = 'limited_uses', 1, 'flat'   # one use: "your first card reward"


# ------------------------------------------------------------------------------------------------ more phrase rules

def _rule_more(made, low, lex):
    """Phrases the earlier rules left without their object or limit: "lower the cost of a random Retained card by 1"
    (amount -1, object retained|random); "dies to Doom" (the trigger's status); "loses all its Strength" (its own
    clause, the holder's whole Strength); "the first time" without "each" / "this turn" / "on your turn" is one use."""
    for _p, c in made:
        if c.effect == 'cost_change' and c.amount_kind in ('none', 'flat') and c.amount == 0:
            cm = re.search(r'\b(?:lower|reduce) the cost of (a |an |\d+ )?([\w ]*?)cards? by (\d+)\b', low)
            if cm:
                c.amount = c.amount_upg = -int(cm.group(3))
                c.amount_kind = 'flat'
                ob = tuple(f for f in _filters(cm.group(2)))
                ob += ('retained',) if 'retained' in cm.group(2) else ()
                ob += ('random',) if 'random' in cm.group(2) else ()
                if ob and not c.obj:
                    c.obj = ob
    if lex is not None and lex.power_re is not None:
        names = lex.power_re.pattern[3:-3]
        dm = re.search(r'\bdies to (' + names + r')\b', low)
        if dm:
            for _p, c in made:
                if c.trigger == 'enemy_killed' and not c.trig_power:
                    c.trig_power = lex.power_titles.get(dm.group(1), '')
        lm = re.search(r'\bloses? all (?:its|your|their) (' + names + r')\b', low)
        pid = lex.power_titles.get(lm.group(1), '') if lm else ''
        if pid and made and not any(c.effect == 'apply_power' and c.power == pid for _p, c in made):
            base = made[-1][1]
            q = Clause(trigger=base.trigger, trig_filter=base.trig_filter, freq=base.freq, freq_n=base.freq_n,
                       cond=base.cond, cond_n=base.cond_n, effect='apply_power', power=pid, scope='self',
                       amount=-1, amount_upg=-1, amount_kind='all', source=2, sent=base.sent)
            q.same_moment = True                   # its trigger is the other clause's (set after the merge)
            made.append((lm.start(), q))
    gk = re.search(r'^(?:they|it) gains? (?:ethereal|innate|sly)\b|\bapply (?:ethereal|sly) to (?:them|it)\b', low)
    if gk:                                         # the keyword granted is no filter / object of the cards
        prev = None
        for _p, c in made:
            if c.effect == 'afflict':
                c.filters, c.trig_filter = (), 'any'
                c.obj = tuple(prev.obj) if prev is not None else ()
                c.refers_back = gk.group(0).startswith(('they', 'it'))
            prev = c
    if re.match(r'(?:the|each combat, the) first time\b', low) and not re.search(
            r'\beach (?:turn|combat)\b|\bthis turn\b|\bon your turn\b|\bper (?:turn|combat)\b', low):
        for _p, c in made:
            if c.effect != 'unknown' and c.freq == 'none':
                c.freq, c.freq_n, c.freq_n_kind = 'limited_uses', 1, 'flat'


# ------------------------------------------------------------------------------------------------ entry points

def sentence_fields(made, low, trig, item_kind, vars_get, lex, resolve):
    """v4 phrase rules on the clauses of one sentence (made = [(position, Clause)])."""
    _LEX['lex'] = lex
    _rule_counts(made, low, trig, item_kind, vars_get, resolve)
    _rule_free(made, low)
    _rule_named_cards(made, low, lex, vars_get, item_kind, resolve)
    _rule_twice(made, low)
    _rule_holder_frame(made, low, item_kind)
    _rule_filters(made, low, trig, lex)
    _rule_piles(made, low, vars_get, item_kind, resolve)
    _rule_limits(made, low, vars_get, item_kind, resolve)
    _rule_more(made, low, lex)


# ------------------------------------------------------------------------------------------------ rule 2: IfUpgraded

_ALT = re.compile(r'\{IfUpgraded:show:(?:[^{}|]|\{[^{}]*\})*\|')


def upgrade_alternatives(out, template, base, upg, item_kind, lex, vars_get, target_type, card_type, item_id,
                         text_clauses):
    """{IfUpgraded:show:A|B}: both branches are read. The base branch filled the clauses; the upgraded branch is parsed
    on its own and each of its sentences that differs from the base one is paired with it clause by clause (same
    effect, status and card); a field that differs goes into the clause's *_upg field (amount_upg, repeat_upg,
    freq_upg, freq_n_upg, amount_kind_upg, obj_upg, duration_upg, duration_n_upg). A base clause without a partner in
    the upgraded sentence, or whose partner carries an unknown part, gets the unknown marker: the upgraded side is not
    decoded, and the base value is never copied as the upgraded one. A sentence only the upgraded text has becomes an
    upgrade-only clause (gen_effects, the v2 convention)."""
    if item_kind != 'card' or not template or not _ALT.search(template) or base == upg:
        return
    from text_effects import sentences
    up, _ = text_clauses(template, item_kind, lex, vars_get, target_type, card_type, variant='upg', item_id=item_id)
    sb, su = sentences(base), sentences(upg)
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(a=sb, b=su, autojunk=False).get_opcodes():
        if op != 'replace':
            continue
        for k in range(min(i2 - i1, j2 - j1)):
            _pair([c for c in out if c.sent == i1 + k], [c for c in up if c.sent == j1 + k])


def _pair(bcl, ucl):
    used = set()
    for b in bcl:
        if b.effect == 'unknown':
            continue
        u = next((x for i, x in enumerate(ucl) if i not in used and x.effect == b.effect and x.power == b.power
                  and x.card == b.card and x.trigger == b.trigger), None)
        if u is None:
            b.unknown = 1                          # the upgraded branch says something the rules do not decode
            continue
        used.add(ucl.index(u))
        if u.unknown:
            b.unknown = 1
        if u.freq != b.freq:
            b.freq_upg = u.freq
        un = u.freq_n if u.freq_n_upg is None else u.freq_n_upg
        if un != (b.freq_n if b.freq_n_upg is None else b.freq_n_upg):
            b.freq_n_upg = un
        if u.amount_kind != b.amount_kind:
            b.amount_kind_upg = u.amount_kind
            b.amount_upg = u.amount_upg
        elif u.amount_kind != 'none' and u.amount_upg != b.amount_upg:
            b.amount_upg = u.amount_upg
        if tuple(u.obj) != tuple(b.obj):
            b.obj_upg = tuple(u.obj)
        if (u.duration, u.duration_n) != (b.duration, b.duration_n):
            b.duration_upg, b.duration_n_upg = u.duration, u.duration_n
        ur = u.repeat if u.repeat_upg is None else u.repeat_upg
        if ur != (b.repeat if b.repeat_upg is None else b.repeat_upg):
            b.repeat_upg = ur
            if b.repeat == 0:
                b.repeat = 1


_V4_FIELDS = ('freq_n_kind', 'freq_upg', 'freq_n_upg', 'amount_kind_upg', 'obj_upg', 'duration_upg', 'duration_n_upg',
              'trig_power', 'trig_card', 'room')


def merge_text_v4(m: Clause, t: Clause) -> None:
    """The text decides the v4 fields it states (the code view does not know them)."""
    for f in _V4_FIELDS:
        v = getattr(t, f)
        if v not in (None, '', 'none'):
            setattr(m, f, v)
    if t.freq_n_kind != 'none':
        m.freq_n = t.freq_n
    if t.pile_to != 'none':
        m.pile_to = t.pile_to
    if getattr(t, 'pile_text', False):
        m.pile = t.pile                            # the text names the source pile (or none): the code's is a destination
    if getattr(t, 'any_number', False):
        m.amount, m.amount_upg, m.amount_kind, m.unknown = 0, 0, 'none', 1   # "any number of": not the code's count
    if getattr(t, 'refers_back', False):
        m.refers_back = True
    if getattr(t, 'copy_self', False):
        m.copy_self = True
    if t.scope == 'this_card':
        m.scope = 'this_card'
    if t.amount_kind == 'x_cost' and m.amount_kind in ('per_count', 'flat') and m.amount == 0:
        m.amount, m.amount_upg, m.amount_kind, m.count_of = t.amount, t.amount_upg, 'x_cost', 'none'
    if t.repeat == -1 and m.repeat == 0:
        m.repeat, m.repeat_upg = -1, None
    if getattr(t, 'holder_self', False):
        m.scope = 'self'                           # the power's holder (rule 3)
    if t.effect == 'other' and t.orb and t.scope == 'one_enemy':
        m.scope = 'one_enemy'                      # "Trigger all Lightning against the enemy"
    m.sent = t.sent


# who holds each power, from the cards / relics / potions that apply it (filled while those kinds are described;
# gen_effects describes cards, relics and potions before powers)
APPLIED_TO: dict = {}
_ENEMY_SCOPES = {'one_enemy', 'all_enemies', 'random_enemy'}
_PLAYER_ONLY = {'summon', 'draw', 'energy', 'stars', 'forge', 'channel_orb', 'evoke_orb'}


def holder_of(pid: str, text: str) -> str:
    """'enemy' when every item that applies the power applies it to enemies, or the text names the holder as "this
    enemy"; 'player' when an item gives it to the player; '' when unknown."""
    sc = APPLIED_TO.get(pid, set())
    if sc and sc <= _ENEMY_SCOPES:
        return 'enemy'
    if 'self' in sc:
        return 'player'
    return 'enemy' if re.search(r'\bthis enemy\b', text.lower()) else ''


def post_rules(item, cb, cd, meta: dict, code: list, tmpl: str = '') -> list:
    """Item-level v4 rules on the merged clause list."""
    cl = list(item.clauses)
    cl = _alt_x_plus_n(item, cl, tmpl)
    cl = _alt_plus_var(item, cl, tmpl, cb, cd)
    cl = _rarity_split(item, cl)
    for c in cl:                                   # "becomes Stunned and loses all its Strength": the same moment
        if getattr(c, 'same_moment', False):
            sib = next((o for o in cl if o is not c and o.sent == c.sent and not getattr(o, 'same_moment', False)), None)
            if sib is not None:
                c.trigger, c.trig_n, c.freq, c.freq_n = sib.trigger, sib.trig_n, sib.freq, sib.freq_n
    for prev, c in zip(cl, cl[1:]):                # "Add 1 random card ... They gain Ethereal.": that moment, those cards
        if getattr(c, 'refers_back', False) and c.trigger in ('on_play', 'passive') and prev.sent == c.sent - 1:
            c.trigger, c.freq, c.freq_n, c.obj = prev.trigger, prev.freq, prev.freq_n, tuple(prev.obj)
    for c in cl:                                   # rule 6: "a copy of this card" is the card itself
        if getattr(c, 'copy_self', False) and not c.card and item.kind == 'card':
            c.card = item.id
    for c in cl:                                   # rule 4: a created card's destination is its pile
        if c.effect in ('create_card', 'add_curse') and c.pile != 'none' and c.pile_to == 'none':
            c.pile_to = c.pile
    if item.kind != 'power':
        for c in cl + list(code):
            if c.effect == 'apply_power' and c.power and c.scope != 'none':
                APPLIED_TO.setdefault(c.power, set()).add(c.scope)
    elif holder_of(item.id, item.text) == 'enemy':
        for c in cl:                               # rule 3: the player's own actions, seen from the enemy holding it
            if c.effect in _PLAYER_ONLY and c.scope == 'self':
                c.scope = 'one_enemy'
                item.notes.append('v4: power held by an enemy: the player\'s action is the holder\'s opponent')
    return cl


def _rarity_split(item, cl):
    """"Obtain 2 Common cards, 2 Uncommon cards, and 1 Rare card": one create_card clause per rarity (rule 6; after the
    duplicate removal, which does not compare object types)."""
    parts = _RARITY_PARTS.findall(item.text.lower())
    if len(parts) < 2:
        return cl
    for i, c in enumerate(cl):
        if c.effect == 'create_card' and not c.card and set(c.obj) & {'common', 'uncommon', 'rare'}:
            new = []
            for n, rar in parts:
                q = Clause(**{f: getattr(c, f) for f in c.__dataclass_fields__})
                q.amount = q.amount_upg = int(n)
                q.amount_kind = 'flat'
                q.obj = tuple(f for f in c.obj if f not in ('common', 'uncommon', 'rare')) + (rar,)
                new.append(q)
            item.notes.append('v4: one clause per rarity')
            return cl[:i] + new + cl[i + 1:]
    return cl


def _upgrade_only(c, n):
    q = Clause(**{f: getattr(c, f) for f in c.__dataclass_fields__})
    q.amount, q.amount_upg, q.amount_kind, q.var, q.count_of = 0, n, 'flat', 'upgrade_only', 'none'
    q.repeat, q.repeat_upg, q.amount_kind_upg = 0, None, None
    return q


def _alt_x_plus_n(item, cl, tmpl):
    """{IfUpgraded:show:X+N|X} (Multi-Cast, Tempest): the upgraded card does X + N. Written with the v2 convention for
    an upgrade-only part: a flat clause with amount 0 / amount_upg N next to the X clause (X channels / evokes)."""
    m = re.search(r'\{IfUpgraded:show:X\+(\d+)\|X\}', tmpl or '')
    if not m:
        return cl
    out = list(cl)
    for c in cl:
        if c.amount_kind == 'x_cost' or (c.repeat == -1 and c.effect != 'damage'):
            out.append(_upgrade_only(c, int(m.group(1))))
            item.notes.append('v4: {IfUpgraded:show:X+N|X} -> upgrade-only flat clause (+N)')
    return out


def _alt_plus_var(item, cl, tmpl, cb, cd):
    """{IfUpgraded:show: +{Var}|} after a computed amount (Stack+: Block equal to the Discard Pile + 3): an upgrade-only
    flat clause of the same effect with the variable's upgraded value."""
    m = re.search(r'\{IfUpgraded:show: ?\+\{(\w+)(?::\w+\(\))?\}\|\}', tmpl or '')
    if not m or cd is None:
        return cl
    from code_effects import read_vars
    got = read_vars(cb, cd).get(m.group(1))
    if not got:
        return cl
    out = list(cl)
    for c in cl:
        if c.amount_kind in ('equal_to', 'per_count') and c.var != 'upgrade_only':
            out.append(_upgrade_only(c, int(got[1])))
            item.notes.append('v4: {IfUpgraded:show: +{Var}|} -> upgrade-only flat clause')
            break
    return out
