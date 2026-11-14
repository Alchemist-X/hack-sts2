"""Text view: clauses read from the official English description template (knowledge/source/<ver>/*.jsonl)."""
from __future__ import annotations

import re

from descriptor import Clause

NUM = r'(\{[\w.]+\}|\d+|an?|one|two|three|x)'
WORDNUM = {'a': 1, 'an': 1, 'one': 1, 'two': 2, 'three': 3, 'twice': 2}


def _pick_plural(m):
    var, alts = m.group(1), m.group(2)
    parts = alts.split('|')
    form = parts[-1] if len(parts) > 1 else parts[0]
    return form.replace('{}', '{' + var + '}')


def render_template(t: str) -> tuple[str, str]:
    """Template -> (plain base text, plain upgraded-variant text) with {Var} placeholders kept."""
    if not t:
        return '', ''
    s = re.sub(r'\[/?[a-z]+(?:=[^\]]*)?\]', '', t)

    def resolve(s, upgraded):
        for _ in range(4):
            s = re.sub(r'\{IfUpgraded:show:([^{}|]*)(?:\|([^{}]*))?\}',
                       lambda m: m.group(1) if upgraded else (m.group(2) or ''), s)
            s = re.sub(r'\{(\w+):plural:([^{}]*(?:\{\}[^{}]*)*)\}', _pick_plural, s)
            s = re.sub(r'\{(\w+):energyIcons\(\d*\)\}', lambda m: ('energy' if m.group(1) == 'energyPrefix' else '{' + m.group(1) + '} energy'), s)
            s = re.sub(r'\{(\w+):starIcons\(\)\}', r'{\1} stars', s)
            s = s.replace('{singleStarIcon}', 'star')
            s = re.sub(r'\{([\w.]+):(?:diff|inverseDiff|percentMore|percentLess|abs)\(\)\}', r'{\1}', s)
            s = re.sub(r'\{(?:InCombat|IsTargeting|IsOstyAlive)[^{}]*(?:\{[^{}]*\}[^{}]*)*\}', '', s)
            s = re.sub(r'\{[\w.]+:cond:([^{}|]*(?:\{[^{}]*\}[^{}|]*)*)\|([^{}]*)\}', lambda m: m.group(2), s)
            s = re.sub(r'\{OnPlayer:([^{}|]*)\|([^{}]*)\}', lambda m: m.group(1), s)
            s = s.replace('{OwnerName}', 'this creature').replace("{OwnerName}'s", "its")
            s = re.sub(r'\{[\w.]+:choose\([^)]*\):([^{}|]*)\|([^{}]*)\}', lambda m: m.group(2), s)
        return s
    base, upg = resolve(s, False), resolve(s, True)
    return _norm(base), _norm(upg)


def _norm(s):
    s = s.replace('“', '"').replace('”', '"').replace('’', "'")
    s = re.sub(r'[ \t]+', ' ', s)
    return s.strip()


def sentences(plain: str) -> list[str]:
    out = []
    for line in plain.split('\n'):
        for part in re.split(r'(?<=[.!])\s+(?=[A-Z{])', line):
            part = part.strip()
            if part:
                out.append(part)
    return out


class Lexicon:
    """Titles of powers and cards (from the same knowledge release) for name -> id matching."""

    def __init__(self, power_titles: dict, card_titles: dict):
        self.power_titles = power_titles      # lower title -> power id
        self.card_titles = card_titles        # lower title -> card id
        names = sorted(power_titles, key=len, reverse=True)
        self.power_re = re.compile(r'\b(' + '|'.join(re.escape(n) for n in names) + r')\b') if names else None
        cnames = sorted(card_titles, key=len, reverse=True)
        self.card_re = re.compile(r'\b(' + '|'.join(re.escape(n) for n in cnames) + r')(s|es)?\b') if cnames else None


TRIGGER_RULES = [
    # (regex, trigger, extra) ; extra: dict of freq / cond / filter
    (r'upon pickup|upon gaining|when you obtain this', 'pickup', {'freq': 'one_shot'}),
    (r'at the end of your turn, if this is in your hand|if this is in your hand at the end', 'turn_end_in_hand', {}),
    (r'at the start of your turn, if this is in your exhaust pile', 'turn_start', {'cond': 'in_exhaust_pile'}),
    (r'at the start of (?:each )?elite combats?|start (?:each )?elite combats?', 'combat_start', {'cond': 'elite_combat'}),
    (r'at the start of each boss combat', 'combat_start', {'cond': 'boss_combat'}),
    (r'at the start of the next (\{\w+\} )?combats?', 'combat_start', {'freq': 'next_n_combats'}),
    (r'at the start of your first (\{\w+\}|\d+) turns', 'turn_start', {'freq': 'first_n_turns'}),
    (r'at the start of your first turn|on the first turn of combat|your first turn', 'combat_start', {}),
    (r'at the start of your (\d+)(?:st|nd|rd|th) turn', 'turn_start', {'freq': 'nth_turn'}),
    (r'start (?:each )?combat with|start combat with', 'combat_start', {'keep': True}),
    (r'at the start of (?:each|every) combat|at the start of combat|start each combat|start combat', 'combat_start', {}),
    (r'at the start of (?:your|each|every|all other) turns?|at the start of your next turn', 'turn_start', {}),
    (r'^next turn|, next turn|next turn,', 'turn_start', {'freq': 'next_turn'}),
    (r'every (\{\w+\}|\d+) turns?', 'turn_start', {'freq': 'every_n_turns'}),
    (r'at the end of (?:your|each|this) turn|at the end of turn|if you end (?:your|a) turn|end your turn', 'turn_end', {}),
    (r'at the end of combat|after each combat|after defeating|every (?:\{\w+\} )?(?:normal )?combats?|every other combat', 'combat_end', {}),
    (r'whenever you draw this card|when(?:ever)? this card is drawn', 'on_draw_self', {}),
    (r'when(?:ever)? this (?:card )?is exhausted', 'on_exhaust_self', {}),
    (r'when(?:ever)? this (?:card )?is discarded', 'on_discard_self', {}),
    (r'(?:whenever|every time|each time|the first time|when) you play (?:an? |a card that costs|(\{\w+\}|\d+) )?(?:or fewer )?(\w+)?', 'card_played', {}),
    (r'every (\{\w+\}|\d+)(?:th)? (?:cards?|attacks?|skills?|powers?) you play|the (\d+)(?:st|nd|rd|th) card you play|the first (?:card|attack|skill|power)s? (?:you play|each)', 'card_played', {}),
    (r'(?:whenever|every time) you draw|every (\{\w+\}|\d+) cards you draw', 'card_drawn', {}),
    (r'(?:whenever|every time|the first time|times) you exhaust', 'card_exhausted', {}),
    (r'(?:whenever|when) you discard', 'card_discarded', {}),
    (r'whenever you shuffle', 'shuffle', {}),
    (r'(?:whenever|the first time|if) you (?:would )?lose hp|whenever you take damage|if you lost hp|lose hp', 'hp_lost', {}),
    (r'whenever you are attacked|when(?:ever)? (?:this creature|you) (?:is|are) (?:hit|attacked)', 'attacked', {}),
    (r'whenever you (?:would )?deal (?:unblocked )?(?:attack )?damage|whenever you attack|whenever osty attacks|whenever you break', 'attack_dealt', {}),
    (r'whenever (?:an enemy|a non-minion enemy|anyone) dies|whenever you (?:kill|defeat)|whenever an? \w+ dies', 'enemy_killed', {}),
    (r'whenever you (?:add|obtain) (?:a|an|one)? ?.*?(?:to|into) your deck|whenever you obtain a curse|cards? you add to your deck', 'card_gained', {}),
    (r'whenever you use a potion', 'potion_used', {}),
    (r'whenever you (?:rest|enter a rest site)|at rest sites|whenever you rest at', 'rest_site', {}),
    (r'whenever you enter a shop|when you encounter the merchant|the merchant|shop', 'shop', {}),
    (r'whenever you apply (\w+)', 'power_applied', {}),
    (r'whenever you gain gold', 'gold_gained', {}),
    (r'(?:whenever|the first time) you create', 'card_created', {}),
    (r'when your hp would be reduced to 0|would be defeated|would die', 'would_die', {}),
    (r'whenever you have no cards in (?:your )?hand', 'hand_empty', {}),
    (r'whenever you (?:channel|evoke)|the first time you channel', 'orb_event', {}),
    (r'whenever you (?:gain|spend) .*?(?:stars?|energy)|for every (?:\{\w+\} )?star spent|the first time you spend', 'resource_spent', {}),
    (r'whenever you gain block|the first time you gain block', 'block_event', {}),
    (r'whenever you enter a \? room|in \? rooms|\? rooms?|climb a floor|ignore paths|act \d map|special path', 'map', {}),
    (r'card rewards?|enemies drop|elites drop|drops? an? additional|boss drops|treasure chest|combat rewards', 'rewards', {}),
    (r'whenever you enter', 'room_entered', {}),
]
TRIGGER_RES = [(re.compile(p), t, x) for p, t, x in TRIGGER_RULES]

FREQ_RULES = [
    (r'the first time .*?each combat|the first .*?each combat|each combat, the first time|first time .* each combat', 'once_per_combat'),
    (r'the first time .*?each turn|the first .*? each turn|first .* each turn', 'once_per_turn'),
    (r'\(works once\)|once per combat', 'once_per_combat'),
    (r'once per turn', 'once_per_turn'),
    (r'every other combat', 'every_other_combat'),
    (r'every (\{\w+\}|\d+)(?:th)? turns?', 'every_n_turns'),
    (r'every (\{\w+\}|\d+)(?:th)?\b|every time you play (\{\w+\}|\d+)|every (\{\w+\}|\d+) times', 'every_n'),
    (r'the next (\{\w+\} )?combats?', 'next_n_combats'),
    (r'\((\d+) times max\)', 'limited_uses'),
    (r'\bthis turn\b', 'this_turn'),
    (r'\bnext turn\b', 'next_turn'),
    (r'\bfor each\b|\bfor every\b', 'per_count'),
]
FREQ_RES = [(re.compile(p), f) for p, f in FREQ_RULES]

COND_RULES = [
    (r'enemy (?:intends|is intending) to attack|intends to attack', 'enemy_intends_attack'),
    (r'(?:hp is )?at or below (\{\w+\}|\d+)%', 'hp_at_or_below_pct'),
    (r'no cards in (?:your )?hand|hand is empty', 'hand_empty'),
    (r'without block', 'no_block'),
    (r'at least (\{\w+\}|\d+) block', 'block_at_least'),
    (r'discarded (?:a card|cards?) this turn', 'discarded_this_turn'),
    (r'(?:do|did) not play any attacks', 'no_attacks_played'),
    (r'(?:fewer than|or fewer) .*?cards?', 'few_cards_played'),
    (r'without playing (?:any )?cards|play no cards', 'no_cards_played'),
    (r'\bunblocked\b', 'unblocked'),
    (r'if this kills|if (?:this|it) is fatal|fatal', 'kills'),
    (r'(?:enem(?:y|ies)|target) (?:has|have|with) (?:at least .*?)?poison|is poisoned|poisoned enem', 'enemy_has_poison'),
    (r'(?:enem(?:y|ies)|target) (?:has|have|with) vulnerable|vulnerable enem', 'enemy_has_vulnerable'),
    (r'(?:enem(?:y|ies)|target) (?:has|have|with) weak|^weak enem|weak enemies', 'enemy_has_weak'),
    (r'(?:enem(?:y|ies)|target) (?:has|have|with) (?:at least as much )?doom', 'enemy_has_doom'),
    (r'(?:enem(?:y|ies)|target) (?:has|have|with) (?:a )?debuff|unique debuff', 'enemy_has_debuff'),
    (r'costs? (\{\w+\}|\d+) energy or more|costs (\{\w+\}|\d+) or more', 'cost_at_least'),
    (r'no cards in your draw pile|draw pile is empty', 'draw_pile_empty'),
    (r'lost hp during the previous turn|lost hp this turn', 'lost_hp_this_turn'),
    (r'(?:you have|while you have) no potions', 'no_potions'),
    (r'unspent energy|unspent', 'energy_unspent'),
    (r'in your exhaust pile', 'in_exhaust_pile'),
    (r'if this is in your hand', 'in_hand'),
    (r'\b(?:frost|lightning|dark|plasma|glass) orbs?\b|if you have frost|unique orb', 'orb'),
    (r'osty is alive|if osty', 'osty_alive'),
    (r'during your turn|on your turn', 'during_your_turn'),
    (r'\belite\b', 'elite_combat'),
    (r'\bboss\b', 'boss_combat'),
    (r'^if |, if |\bwhile\b|\bonly if\b|can only be played', 'other'),
]
COND_RES = [(re.compile(p), c) for p, c in COND_RULES]

FILTER_WORDS = {'attack': 'attack', 'attacks': 'attack', 'skill': 'skill', 'skills': 'skill', 'power': 'power',
                'powers': 'power', 'shiv': 'shiv', 'shivs': 'shiv', 'status': 'status', 'curse': 'curse',
                'strike': 'strike', 'strikes': 'strike', 'ethereal': 'ethereal', 'retained': 'retained'}

# effect rules: (regex, effect, amount group index or None, extras)
EFFECT_RULES = [
    (r'shuffle all your cards into|shuffle (?:it|this|your discard pile) into', 'shuffle_into_draw', None, {'scope': 'cards'}),
    (r'trigger the passive(?: ability)?', 'other', None, {'scope': 'self'}),
    (r'choose (?:a|\d+|\{\w+\}) cards? in your (?:draw|discard) pile .*?(?:into|to) your hand|put (?:a|\d+|\{\w+\}) .*?cards? from your (?:draw|discard) pile into your hand', 'select_to_hand', None, {'scope': 'cards', 'default': 1}),
    (r'deals? (?:damage equal to|additional damage equal to)', 'damage', None, {'amount_kind': 'equal_to'}),
    (r'deals? ' + NUM + r' (?:additional )?damage', 'damage', 1, {}),
    (r'deals? (?:damage|\{\w+\} damage)', 'damage', None, {}),
    (r'(?:takes?|loses?) ' + NUM + r' (?:damage|hp)\b', 'lose_hp', 1, {'scope': 'self'}),
    (r'gains? block equal to|block equal to', 'block', None, {'amount_kind': 'equal_to', 'scope': 'self'}),
    (r'(?:gains?|with|grants?) (?:an additional |additional )?' + NUM + r' block', 'block', 1, {'scope': 'self'}),
    (r'double your block', 'block', None, {'amount_kind': 'times', 'scope': 'self', 'default': 2}),
    (r'block is not removed|block persists|no longer lose block|block .*? not removed', 'retain_block', None, {'scope': 'self'}),
    (r'draws? ' + NUM + r' (?:additional |more )?cards?', 'draw', 1, {'scope': 'self'}),
    (r'draws? ' + NUM + r' fewer cards?', 'draw_mod', 1, {'neg': True, 'scope': 'self'}),
    (r'draw that many|draws? (?:1 )?cards? for each', 'draw', None, {'scope': 'self', 'amount_kind': 'per_count'}),
    (r'fill your hand with', 'create_card', None, {'scope': 'cards', 'amount_kind': 'per_count'}),
    (r'obtain (?:an? |\d+ |\{\w+\} )?(?:additional copy|[\w ]*?cards?)\b', 'create_card', None, {'scope': 'cards', 'pile': 'deck', 'default': 1}),
    (r'create (?:an?|\d+|\{\w+\}) [\w ]*?cop(?:y|ies)', 'create_card', None, {'scope': 'cards', 'pile': 'hand', 'default': 1}),
    (r'cannot draw|may not draw', 'play_restriction', None, {'scope': 'self'}),
    (r'effects of your (?:cost )?x|x cost', 'x_mod', None, {'scope': 'cards'}),
    (r'increase the damage of|increase this card\'s damage|permanently increase', 'damage_mod', None, {'scope': 'cards'}),
    (r'draw a card|draw 1 card|draws? cards?\b', 'draw', None, {'scope': 'self', 'default': 1}),
    (r'(?:gains?|with|grants?) (?:an additional |additional )?(\{\w+\}) energy', 'energy', 1, {'scope': 'self'}),
    (r'lose (\{\w+\}) energy', 'lose_energy', 1, {'scope': 'self'}),
    (r'energy is now conserved|conserve', 'energy_mod', None, {'scope': 'self'}),
    (r'gains? (\{\w+\}) stars?', 'stars', 1, {'scope': 'self'}),
    (r'heal (?:for )?(?:an additional )?(\{\w+\}|\d+)(%)?', 'heal', 1, {'scope': 'self'}),
    (r'heal (?:all of your hp|hp equal to|to (\{\w+\})%)', 'heal', 1, {'scope': 'self'}),
    (r'(?:raise your max hp by |gains? (?:an additional )?)' + NUM + r'(?: max hp)?', 'max_hp', 1, {'scope': 'self', 'need': 'max hp'}),
    (r'lose ' + NUM + r' max hp', 'lose_max_hp', 1, {'scope': 'self'}),
    (r'(?:gains?|drop|spend .*?to gain) ' + NUM + r' (?:additional )?gold', 'gold', 1, {'scope': 'self'}),
    (r'lose all gold|spend (\{\w+\}) gold|no longer gain gold|lose (\{\w+\}) gold', 'lose_gold', 1, {'scope': 'self'}),
    (r'(?:\d+|\{\w+\})% (?:additional )?gold|additional gold', 'gold_mod', None, {'scope': 'self'}),
    (r'(?:add|shuffle|create|obtain|gain the card|receive)\b[^.]{0,90}?(?:into|to|on top of) your (hand|draw pile|discard pile|deck)',
     'create_card', None, {}),
    (r'choose (?:1|one) of (?:\{\w+\}|\d+) .*?(?:cards?|attacks?|skills?|powers?)', 'create_card', None, {'default': 1}),
    (r'\bupgrade\b|\bupgraded for\b|is upgraded|are upgraded|upgrade it', 'upgrade', None, {'scope': 'cards'}),
    (r'\btransform', 'transform', None, {'scope': 'cards'}),
    (r'remove (\{\w+\}|\d+|a|an) (?:cards? )?(?:from your deck|cards?)', 'remove_card', 1, {'scope': 'cards'}),
    (r'\benchant', 'enchant', None, {'scope': 'cards'}),
    (r'\bexhaust\b(?! pile)', 'exhaust', None, {'scope': 'cards'}),
    (r'no longer discard your hand|retain your hand', 'retain', None, {'scope': 'cards', 'amount_kind': 'per_count'}),
    (r'\bdiscard\b(?! pile)', 'discard', None, {'scope': 'cards'}),
    (r'\bretain\b', 'retain', None, {'scope': 'cards'}),
    (r'(?:put|return) .*?(?:into your hand|on top of your draw pile|to your hand)', 'select_to_hand', None, {'scope': 'cards'}),
    (r'shuffle all your cards|shuffle (?:it|this|your discard pile)', 'shuffle_into_draw', None, {'scope': 'cards'}),
    (r'\bplay (?:a copy|(?:\{\w+\}|\d+) random|it\b|the top|your last)|is played (?:against|an? (?:extra|additional) time)|played an extra time|played an additional time|plays? a copy|are played', 'autoplay', None, {'scope': 'cards'}),
    (r'(?:procure|obtain|brews?|fill .*?with) .*?potions?|potion-shaped|potions always appear', 'gain_potion', None, {'scope': 'self'}),
    (r'potion slots?', 'potion_slot', None, {'scope': 'self'}),
    (r'(?:obtain|receive|gain|drop) .*?relics?|relic when', 'gain_relic', None, {'scope': 'self'}),
    (r'card rewards?|card reward', 'card_reward', None, {'scope': 'self'}),
    (r'costs? (?:\d+|\{\w+\}) less|costs? 0|costs? an additional|costs? 1 more|is free to play|it\'s free|are free|\bis free\b|cost of|reduce (?:its|this card\'s) cost|increase this card\'s cost', 'cost_change', None, {'scope': 'cards'}),
    (r'\bchannel\b', 'channel_orb', None, {'scope': 'self'}),
    (r'\bevoke\b', 'evoke_orb', None, {'scope': 'self'}),
    (r'orb slots?', 'orb_slot', None, {'scope': 'self'}),
    (r'\bsummon (\{\w+\}|\d+)', 'summon', 1, {'scope': 'self'}),
    (r'\bforge (\{\w+\}|\d+)', 'forge', 1, {'scope': 'self'}),
    (r'\bstun', 'stun', None, {}),
    (r'take an extra turn|extra turn', 'extra_turn', None, {'scope': 'self'}),
    (r'(?:deal|take)s? (?:\d+% |\{\w+\}% )?(?:more|less|double|additional) damage|deals? double damage|additional damage|damage .*?(?:more|less)|deal (?:\{\w+\}|\d+)% additional', 'damage_mod', None, {}),
    (r'double the amount|doubles? (?:its|the|block)|double its effect', 'double', None, {'scope': 'self'}),
    (r'lose (?:\{\w+\}|\d+) less|cannot lose more than|lose less', 'hp_loss_mod', None, {'scope': 'self'}),
    (r'discount|prices are reduced|% off', 'price_mod', None, {'scope': 'none'}),
    (r'you may (?:cook|dig|choose any number of options|reroll)|can now (?:gain strength|dig)|can be kindled', 'rest_mod', None, {}),
    (r'curses?\b.*?(?:to your deck)|add .*?curse|obtain a unique curse|receive greed', 'add_curse', None, {'scope': 'cards'}),
    (r'cannot (?:play|draw) more than|may not draw|you can no longer|cannot gain block', 'play_restriction', None, {'scope': 'self'}),
    (r'\breplay\b|played an additional time', 'replay', None, {'scope': 'cards'}),
    (r'give another player ' + NUM + r' block', 'block', 1, {'scope': 'ally'}),
    (r'revives?|prevent the next', 'prevent_death', None, {'scope': 'self'}),
    (r'(?:increases?|reduces?|gain \d+% less|less|more) block|block gained', 'block_mod', None, {'scope': 'self'}),
    (r'triple damage|attack damage by|(?:receives?|takes?) .*?% (?:more|less)', 'damage_mod', None, {}),
    (r'energy less|less energy|more energy', 'energy_mod', None, {'scope': 'self'}),
    (r'negates? .*?debuffs?', 'power_mod', 1, {'scope': 'self'}),
    (r'afflicted|are downgraded|are ethereal|tainted|gains sly', 'afflict', None, {'scope': 'cards'}),
    (r'placed on (?:the )?top of your draw pile', 'select_to_hand', None, {'scope': 'cards'}),
    (r'can only play|cannot play', 'play_restriction', None, {'scope': 'self'}),
    (r'effectiveness of orbs|triggers? its passive', 'other', None, {'scope': 'self'}),
    (r'\bdies\b|\bdie\b|is summoned|summons|awakens|hatches|stolen', 'other', None, {}),
]
EFFECT_RES = [(re.compile(p), e, g, x) for p, e, g, x in EFFECT_RULES]
POWER_VERB_RE_T = r'(apply|applies|gain|gains|lose|loses|with|have|has|and|give another player|gains replay) (?:an additional |additional )?{num} (?:additional )?({names})'


def _resolve_amount(tok, vars_get, item_kind):
    if tok is None:
        return None
    tok = tok.strip()
    if tok.startswith('{'):
        name = tok[1:-1].split('.')[0]
        if name.lower() == 'amount' and item_kind == 'power':
            return (1, 1, 'per_stack', 'Amount')
        got = vars_get(name)
        if got is not None:
            return (got[0], got[1], 'flat', name)
        return (0, 0, 'flat', name)          # placeholder seen, value unknown
    if tok.lower() in WORDNUM:
        return (WORDNUM[tok.lower()],) * 2 + ('flat', '')
    if tok.lower() == 'x':
        return (1, 1, 'x_cost', '')
    if re.match(r'^\d+$', tok):
        v = int(tok)
        return (v, v, 'flat', '')
    return None


def text_clauses(template: str, item_kind: str, lex: Lexicon, vars_get, target_type: str = '',
                 card_type: str = '') -> tuple[list[Clause], dict]:
    base, upg = render_template(template)
    info = {'plain': base, 'sentences': 0, 'covered': 0, 'unresolved': []}
    out: list[Clause] = []
    if not base:
        return out, info
    sents = sentences(base)
    info['sentences'] = len(sents)
    default_trig = {'card': 'on_play', 'potion': 'on_play', 'relic': 'passive', 'power': 'passive'}[item_kind]
    carry_trig = None
    for s in sents:
        low = s.lower()
        trig, extra, tmatch = None, {}, None
        best = None
        for rx, t, x in TRIGGER_RES:
            m = rx.search(low)
            if m and (best is None or m.start() < best[0].start()):
                best = (m, t, x)
        if best:
            tmatch, trig, extra = best
        if trig is None and carry_trig == 'pickup' and item_kind == 'relic':
            trig, extra = 'pickup', {'freq': 'one_shot'}
        if trig is None:
            trig = carry_trig if (carry_trig and item_kind in ('relic', 'power') and low.startswith(('it', 'its', 'they'))) else default_trig
        carry_trig = trig
        filt = 'any'
        if trig in ('card_played', 'card_exhausted', 'card_discarded', 'card_drawn', 'card_gained', 'card_created') and tmatch:
            window = low[tmatch.start():tmatch.end() + 40]
            for w in re.findall(r'[a-z]+', window):
                if w in FILTER_WORDS:
                    filt = FILTER_WORDS[w]
                    break
            if 'zero-cost' in window or ' 0 energy' in window:
                filt = 'zero_cost' if filt == 'any' else filt
        trig_n = 0
        if tmatch and extra.get('freq') == 'nth_turn':
            trig_n = int(tmatch.group(1))
        freq, freq_n = extra.get('freq', 'none'), 0
        if freq == 'none':
            for rx, f in FREQ_RES:
                m = rx.search(low)
                if m:
                    freq = f
                    g = next((x for x in m.groups() if x), None) if m.groups() else None
                    r = _resolve_amount(g, vars_get, item_kind) if g else None
                    freq_n = int(r[0]) if r and r[2] == 'flat' else 0
                    break
        elif freq in ('first_n_turns', 'next_n_combats') and tmatch and tmatch.groups():
            g = next((x for x in tmatch.groups() if x), None)
            r = _resolve_amount(g.strip() if g else None, vars_get, item_kind)
            freq_n = int(r[0]) if r and r[2] == 'flat' else 0
        cond, cond_n = extra.get('cond', 'none'), 0
        if cond == 'none':
            for rx, c in COND_RES:
                m = rx.search(low)
                if m:
                    if c in ('elite_combat', 'boss_combat') and trig in ('rewards', 'enemy_killed', 'card_played'):
                        cond = c
                    cond = c
                    g = next((x for x in m.groups() if x), None) if m.groups() else None
                    r = _resolve_amount(g, vars_get, item_kind) if g else None
                    cond_n = int(r[0]) if r and r[2] == 'flat' else 0
                    break
        # effects: search the part after the trigger phrase (trigger words are not effects)
        body = low
        if tmatch and trig not in ('rewards', 'map', 'shop', 'rest_site') and not extra.get('keep'):
            body = low[:tmatch.start()] + ' ' * (tmatch.end() - tmatch.start()) + low[tmatch.end():]
        made = []
        taken = []
        # statuses first (apply / gain N <Power>)
        if lex.power_re is not None:
            prx = re.compile(POWER_VERB_RE_T.format(num=NUM, names=lex.power_re.pattern[3:-3]))
            for m in prx.finditer(body):
                verb, tok, pname = m.group(1), m.group(2), m.group(3)
                pid = lex.power_titles.get(pname)
                c = Clause(trigger=trig, trig_filter=filt, trig_n=trig_n, freq=freq, freq_n=freq_n, cond=cond,
                           cond_n=cond_n, effect='apply_power', power=pid or '', source=2)
                r = _resolve_amount(tok, vars_get, item_kind)
                if r:
                    c.amount, c.amount_upg, c.amount_kind, c.var = r
                    if verb.startswith('lose'):
                        c.amount, c.amount_upg = -c.amount, -c.amount_upg
                    if r[2] == 'flat' and r[0] == 0 and r[3]:
                        info['unresolved'].append(r[3])
                c.scope = _scope(low, m.start(), verb, item_kind, target_type)
                if verb == 'and' and made:
                    c.scope = made[-1][1].scope
                    if made[-1][1].amount < 0 < c.amount:
                        c.amount, c.amount_upg = -c.amount, -c.amount_upg
                made.append((m.start(), c))
                taken.append((m.start(), m.end()))
            for m in re.finditer(r'start (?:each )?combat (' + lex.power_re.pattern[3:-3] + r')', low):
                c = Clause(trigger=trig, freq=freq, cond=cond, effect='apply_power', power=lex.power_titles.get(m.group(1), ''),
                           amount=1, amount_upg=1, amount_kind='flat', scope='self', source=2)
                made.append((m.start(), c))
                taken.append((m.start(), m.end()))
            # "apply Doom equal to ..." without a number
            for m in re.finditer(r'(apply|gain) (' + lex.power_re.pattern[3:-3] + r') equal to', body):
                c = Clause(trigger=trig, trig_filter=filt, freq=freq, cond=cond, effect='apply_power',
                           power=lex.power_titles.get(m.group(2), ''), amount_kind='equal_to', source=2)
                c.scope = _scope(low, m.start(), m.group(1), item_kind, target_type)
                made.append((m.start(), c))
                taken.append((m.start(), m.end()))
        for rx, eff, gi, x in EFFECT_RES:
            for m in rx.finditer(body):
                if any(a <= m.start() < b for a, b in taken):
                    continue
                if x.get('need') and x['need'] not in body[m.start():m.end() + 12]:
                    continue
                if eff in ('exhaust', 'discard') and re.search(r'(?:is|are|was|be) ' + eff, body[max(0, m.start() - 12):m.end()]):
                    continue
                c = Clause(trigger=trig, trig_filter=filt, trig_n=trig_n, freq=freq, freq_n=freq_n, cond=cond,
                           cond_n=cond_n, effect=eff, source=2, scope=x.get('scope', 'none'))
                if eff == 'max_hp' and re.search(r'lose', body[max(0, m.start() - 6):m.start() + 5]):
                    continue
                tok = m.group(gi) if gi and m.groups() and len(m.groups()) >= gi else None
                r = _resolve_amount(tok, vars_get, item_kind) if tok else None
                if r:
                    c.amount, c.amount_upg, c.amount_kind, c.var = r
                    if r[2] == 'flat' and r[0] == 0 and r[3]:
                        info['unresolved'].append(r[3])
                    if eff == 'heal' and m.lastindex and m.lastindex >= 2 and m.group(2) == '%':
                        c.amount_kind = 'percent'
                elif x.get('amount_kind'):
                    c.amount_kind = x['amount_kind']
                    if x.get('default'):
                        c.amount = c.amount_upg = x['default']
                elif x.get('default'):
                    c.amount, c.amount_upg, c.amount_kind = x['default'], x['default'], 'flat'
                if x.get('neg'):
                    c.amount, c.amount_upg = -c.amount, -c.amount_upg
                if eff == 'damage' and 'additional' in body[m.start():m.end()] and not re.match(r'\s*deals?\b', low[:m.start() + 6]) \
                        and (trig != default_trig or not low.startswith('deal')):
                    c.effect = eff = 'damage_mod'
                    c.scope = 'none'
                    for w in re.findall(r'[a-z]+', low[:m.start()]):
                        if w in FILTER_WORDS and c.trig_filter == 'any':
                            c.trig_filter = FILTER_WORDS[w]
                if eff == 'lose_hp' and re.search(r'enem(?:y|ies)', low[max(0, m.start() - 25):m.start()]):
                    c.scope = 'all_enemies' if 'all enemies' in low[max(0, m.start() - 25):m.start()] else 'one_enemy'
                if eff == 'damage':
                    c.scope = _scope(low, m.start(), 'deal', item_kind, target_type)
                    tail = low[m.end():m.end() + 40]
                    if re.match(r'\s*twice', tail):
                        c.repeat = 2
                    rm = re.match(r'(?: to [\w ]+?)?\s*(\{\w+\}|\d+|x) times', tail)
                    if rm:
                        rr = _resolve_amount(rm.group(1), vars_get, item_kind)
                        if rr and rr[2] == 'flat':
                            c.repeat = int(rr[0])
                        elif rr and rr[2] == 'x_cost':
                            c.repeat = -1
                if eff == 'damage_mod':
                    c.scope = 'all_enemies' if 'enem' in low else 'self'
                if eff == 'create_card':
                    pile = m.group(1) if m.groups() and m.group(1) else x.get('pile', '')
                    c.pile = {'hand': 'hand', 'draw pile': 'draw', 'discard pile': 'discard', 'deck': 'deck'}.get(pile, 'hand' if 'hand' in low[m.start():] else 'none')
                    seg = s[m.start():m.end()] if len(s) >= m.end() else s
                    am = re.search(r'(?:add|shuffle|create|obtain) (\{\w+\}|\d+|an?|one)(?!\w)', body[m.start():m.end()])
                    if am:
                        r2 = _resolve_amount(am.group(1), vars_get, item_kind)
                        if r2:
                            c.amount, c.amount_upg, c.amount_kind, c.var = r2
                    if c.amount_kind == 'none':
                        c.amount, c.amount_upg, c.amount_kind = 1, 1, 'flat'
                    if lex.card_re is not None:
                        cm = lex.card_re.search(body[m.start():m.end()])
                        if cm:
                            c.card = lex.card_titles.get(cm.group(1), '')
                    if 'curse' in body[m.start():m.end()] and not c.card:
                        c.effect = 'add_curse'
                    c.scope = 'cards'
                    if c.pile == 'deck' and trig == 'on_play' and item_kind == 'card':
                        pass
                if eff in ('upgrade', 'transform', 'enchant', 'exhaust', 'discard', 'remove_card', 'retain') and c.amount_kind == 'none':
                    am = re.match(r'\s*(?:up to )?(\{\w+\}|\d+|an?|one|all|your hand)(?!\w)', body[m.end():m.end() + 20])
                    if am:
                        if am.group(1) in ('all', 'your hand'):
                            c.amount_kind = 'per_count'
                        else:
                            r2 = _resolve_amount(am.group(1), vars_get, item_kind)
                            if r2:
                                c.amount, c.amount_upg, c.amount_kind, c.var = r2
                if eff in ('select_to_hand', 'card_reward', 'gain_potion', 'gain_relic', 'potion_slot', 'channel_orb', 'orb_slot'):
                    nums = re.findall(r'(\{\w+\}|\d+)(?!\w)', body[max(0, m.start() - 20):m.end() + 6])
                    am = re.match(r'(.*)', nums[0]) if nums else None
                    if am:
                        r2 = _resolve_amount(am.group(1), vars_get, item_kind)
                        if r2:
                            c.amount, c.amount_upg, c.amount_kind, c.var = r2
                made.append((m.start(), c))
                taken.append((m.start(), m.end()))
        made.sort(key=lambda p: p[0])
        if made:
            info['covered'] += 1
        elif cond != 'none':
            info['covered'] += 1
            info.setdefault('item_conds', []).append((cond, cond_n))
        out.extend(c for _p, c in made)
    for cond, cond_n in info.get('item_conds', []):
        for c in out:
            if c.cond == 'none':
                c.cond, c.cond_n = cond, cond_n
    return out, info


def _scope(low, pos, verb, item_kind, target_type):
    after = low[pos:pos + 120]
    before = low[max(0, pos - 40):pos]
    if re.search(r'all enemies', after) or re.search(r'all enemies', before):
        return 'all_enemies'
    if 'random enemy' in after or 'random enemies' in after:
        return 'random_enemy'
    if 'everyone' in low or 'all players' in low or 'all creatures' in low:
        return 'everyone'
    if 'another player' in before or 'another player' in after[:30] or verb.startswith('give'):
        return 'ally'
    if 'attacker' in after or 'back' in after[:40] and verb.startswith('deal'):
        return 'attacker'
    if verb.startswith(('gain', 'lose', 'with', 'have', 'has', 'start')):
        return 'self'
    if verb.startswith('appl') or verb.startswith('deal'):
        if item_kind in ('card', 'potion'):
            return {'AllEnemies': 'all_enemies', 'RandomEnemy': 'random_enemy'}.get(target_type, 'one_enemy')
        return 'one_enemy' if 'the enemy' in after or 'enemy' in before else 'random_enemy' if 'random' in after else 'one_enemy'
    return 'none'
