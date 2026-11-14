"""Text view: clauses read from the official English description template (knowledge/source/<ver>/*.jsonl)."""
from __future__ import annotations

import re

from descriptor import ENCHANT_IDS, Clause
import rules_v4

NUM = r'(\{[\w.]+\}|\d+|an?|one|two|three|x)'
WORDNUM = {'a': 1, 'an': 1, 'one': 1, 'two': 2, 'three': 3, 'twice': 2}


def _pick_plural(m):
    var, alts = m.group(1), m.group(2)
    parts = alts.split('|')
    form = parts[-1] if len(parts) > 1 else parts[0]
    # v4: the count inside the plural form may name its variable ("{FeralPower:diff()} times"), not only "{}"
    return re.sub(r'\{(?:' + re.escape(var) + r')?(?::\w+\(\))?\}', '{' + var + '}', form)


# v4: one level of nested placeholder inside an IfUpgraded branch ("{IfUpgraded:show:{Cards} copies|a copy}")
_IFUPG_RE = re.compile(r'\{IfUpgraded:show:((?:[^{}|]|\{[^{}]*\})*)(?:\|((?:[^{}]|\{[^{}]*\})*))?\}')
_PLURAL_RE = re.compile(r'\{(\w+):plural:([^{}]*(?:\{(?:\w+)?(?::\w+\(\))?\}[^{}]*)*)\}')


def render_template(t: str) -> tuple[str, str]:
    """Template -> (plain base text, plain upgraded-variant text) with {Var} placeholders kept."""
    if not t:
        return '', ''
    s = re.sub(r'\[/?[a-z]+(?:=[^\]]*)?\]', '', t)

    def resolve(s, upgraded):
        for _ in range(4):
            s = _IFUPG_RE.sub(lambda m: m.group(1) if upgraded else (m.group(2) or ''), s)
            s = _PLURAL_RE.sub(_pick_plural, s)
            s = re.sub(r'\b(gain|every) \{energyPrefix:energyIcons\((\d+)\)\}', r'\1 \2 energy', s)   # v4: the icon count
            s = re.sub(r'\{(\w+):energyIcons\(\d*\)\}', lambda m: ('energy' if m.group(1) == 'energyPrefix' else '{' + m.group(1) + '} energy'), s)
            s = re.sub(r'\{(\w+):starIcons\(\)\}', r'{\1} stars', s)
            s = s.replace('{singleStarIcon}', 'star')
            s = re.sub(r'\{([\w.]+):percentMore\(\)\}', r'{\1__pm}', s)     # multiplier 1.25 -> "25" (% more)
            s = re.sub(r'\{([\w.]+):percentLess\(\)\}', r'{\1__pl}', s)     # multiplier 0.75 -> "25" (% less)
            s = re.sub(r'\{([\w.]+):(?:diff|inverseDiff|abs)\(\)\}', r'{\1}', s)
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
    plain = re.sub(r',[ \t]*\n[ \t]*', ', ', plain)     # v3: "If you lost HP this turn,\nhits 3 times." is one sentence
    plain = re.sub(r'(?<![.!:,])[ \t]*\n[ \t]*(?=[a-z0-9])', ' ', plain)   # "you play a\n0energy Attack": one line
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
        self.title_of_power = {}
        for t, pid in power_titles.items():
            self.title_of_power.setdefault(pid, t)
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
    (r'at the start of (?:your |the )?next (\{\w+\}|\d+) turns', 'turn_start', {'freq': 'next_n_turns'}),
    (r'at the end of turn (\{\w+\}|\d+)', 'turn_end', {'freq': 'nth_turn'}),
    (r'at the end of (\{\w+\}|\d+) turns|\bin (\{\w+\}|\d+) turns', 'turn_end', {'freq': 'after_n_turns'}),
    (r'at the end of (?:each of )?its turns?|at the end of this creature\'s turn|at the end of the player turn', 'turn_end', {}),
    (r'every (\{\w+\}|\d+) (?:normal )?combats', 'combat_end', {'freq': 'every_n_combats'}),
    (r'after (\{\w+\}|\d+) combats|after defeating (\{\w+\}|\d+)', 'combat_end', {'freq': 'after_n_combats'}),
    (r"whenever you break an enemy's block", 'attack_dealt', {'cond': 'block_broken'}),
    (r'upon first being hit|the first time this creature is hit|whenever this enemy is hit|when hit by an attack', 'attacked', {}),
    (r'when killed|upon dying|upon killing this enemy|when this creature dies', 'death_self', {}),
    (r'when(?:ever)? an ally dies', 'enemy_killed', {}),
    (r'the (\d+)(?:st|nd|rd|th) card you play', 'card_played', {'nth_card': True}),
    (r'at the start of your (\d+)(?:st|nd|rd|th) turn', 'turn_start', {'freq': 'nth_turn'}),
    (r'start (?:each )?combat with|start combat with', 'combat_start', {'keep': True}),
    (r'at the start of (?:each|every) combat|at the start of combat|start each combat|start combat', 'combat_start', {}),
    (r'at the start of (?:your|each|every|all other) turns?|at the start of your next turn', 'turn_start', {}),
    (r'^next turn|, next turn|next turn,', 'turn_start', {'freq': 'next_turn'}),
    (r'every (\{\w+\}|\d+) turns?', 'turn_start', {'freq': 'every_n_turns'}),
    (r'at the end of (?:your|each|this) turn|at the end of turn|if you end (?:your|a) turn|(?<!^)end your turn', 'turn_end', {}),
    (r'at the end of combat|after each combat|after defeating|every (?:\{\w+\} )?(?:normal )?combats?|every other combat', 'combat_end', {}),
    (r'whenever you draw this card|when(?:ever)? this card is drawn', 'on_draw_self', {}),
    (r'when(?:ever)? this (?:card )?is exhausted', 'on_exhaust_self', {}),
    (r'when(?:ever)? this (?:card )?is discarded', 'on_discard_self', {}),
    (r'(?:whenever|every time|each time|the first time|the first (?:\{\w+\}|\d+) times|when) you play (?:an? |a card that costs|(\{\w+\}|\d+) )?(?:or fewer )?(\w+)?', 'card_played', {}),
    (r'every (\{\w+\}|\d+)(?:th)? (?:cards?|attacks?|skills?|powers?) you play|the (\d+)(?:st|nd|rd|th) card you play|the first (?:card|attack|skill|power)s?(?: or (?:attack|skill|power)s?)? (?:you play|each)', 'card_played', {}),
    (r'(?:whenever|every time) you draw|every (\{\w+\}|\d+) cards you draw', 'card_drawn', {}),
    (r'(?:whenever|every time|the first time(?: each combat)?|times) you exhaust', 'card_exhausted', {}),
    (r'(?:whenever|when) you discard', 'card_discarded', {}),
    (r'whenever you shuffle', 'shuffle', {}),
    (r'(?:whenever|the first time|if) you (?:would )?lose hp|whenever you take damage|if you lost hp|if you take (?:unblocked )?(?:attack )?damage|lose hp', 'hp_lost', {}),
    (r'whenever you are attacked|when(?:ever)? (?:this creature|you) (?:is|are) (?:hit|attacked)', 'attacked', {}),
    (r'whenever you (?:would )?deal\b|whenever you attack|whenever osty attacks|whenever you break|whenever an attack deals', 'attack_dealt', {}),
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
    (r'whenever you gain block|the first time you gain block|the first (?:\{\w+\}|\d+) times you gain block', 'block_event', {}),
    (r'whenever you enter a \? room|in \? rooms|\? rooms?|climb a floor|ignore paths|act \d map|special path', 'map', {}),
    (r'card rewards?|enemies drop|elites drop|drops? an? additional|boss drops|treasure chest|combat rewards', 'rewards', {}),
    (r'whenever you enter', 'room_entered', {}),
]
TRIGGER_RES = [(re.compile(p), t, x) for p, t, x in TRIGGER_RULES]

FREQ_RULES = [
    (r'the first time .*?each combat|the first .*?each combat|each combat, the first time|first time .* each combat', 'once_per_combat'),
    (r'the first time .*?each turn|the first .*? each turn|first .* each turn', 'once_per_turn'),
    (r'\(works once\)', 'limited_uses'),
    (r'once per combat', 'once_per_combat'),
    (r'once per turn', 'once_per_turn'),
    (r'upon first being hit', 'once_per_combat'),
    (r'if you play (\{\w+\}|\d+) more cards', 'every_n'),
    (r'every (?:time you play )?(\{\w+\}|\d+) [^.,]*?in a (?:single )?turn', 'every_n_in_turn'),   # v3 (Kunai, Panache); v4 "in a turn"
    (r'every other combat', 'every_other_combat'),
    (r'every other turn', 'every_n_turns'),
    (r'every (\{\w+\}|\d+)(?:th)? turns?', 'every_n_turns'),
    (r'every (\{\w+\}|\d+) (?:normal )?combats', 'every_n_combats'),
    (r'after (\{\w+\}|\d+) combats|after defeating (\{\w+\}|\d+)', 'after_n_combats'),
    (r'every (\{\w+\}|\d+)(?:th)?(?!\w)|every time you play (\{\w+\}|\d+)|every (\{\w+\}|\d+) times', 'every_n'),
    (r'(?<!sleep )for (?:the next )?(\{\w+\}|\d+) turns|lasts for (\{\w+\}|\d+) turns|for the next (\{\w+\}|\d+) turns', 'next_n_turns'),
    (r'ignore paths .*?(\{\w+\}|\d+) times', 'limited_uses'),
    (r'the next (\{\w+\} )?combats?', 'next_n_combats'),
    (r'\((\d+) times max\)', 'limited_uses'),
    (r'the next (\{\w+\}|\d+) times', 'limited_uses'),
    (r'\bfor each\b|\bfor every\b', 'per_count'),
    (r'\bthis turn\b', 'this_turn'),
    (r'\bnext turn\b', 'next_turn'),
]
FREQ_RES = [(re.compile(p), f) for p, f in FREQ_RULES]

COND_RULES = [
    # v3
    (r"\bx if it's (\{\w+\}|\d+) or more", 'x_at_least'),
    (r'(?:if you have |if you )?exhausted a card this turn', 'exhausted_this_turn'),
    (r'(\{\w+\}|\d+) or more cards in your exhaust pile', 'exhaust_pile_at_least'),
    (r'if you applied \w+ this turn', 'applied_power_this_turn'),
    (r'at least as much doom as (?:hp|their hp|its hp)', 'doom_at_least_hp'),
    (r'(?:the enemy|the target|it) is vulnerable', 'enemy_has_vulnerable'),
    (r'if you draw an? (attack|skill|power)', 'drew_card_type'),
    (r'no (attack|skill|power)s? in your hand', 'no_card_type_in_hand'),
    (r'every card in your hand is an? (attack|skill|power)', 'all_hand_card_type'),
    (r'if used in combat', 'in_combat'),
    (r'if you took no damage|took no damage', 'no_damage_taken'),
    (r'fully blocked', 'blocked_fully'),
    (r'if all block is removed|block is broken', 'block_broken'),
    (r'from behind', 'from_behind'),
    (r"while [\w' ]+ is alive", 'holder_ally_alive'),
    (r'hp reaches (\{\w+\}|\d+) or below|has (\{\w+\}|\d+) or less hp', 'hp_at_or_below'),
    (r'no longer works when you spend', 'no_gold_spent_shop'),
    (r'enemy (?:intends|is intending) to attack|intends to attack', 'enemy_intends_attack'),
    (r'(?:hp is )?at or below (\{\w+\}|\d+)%', 'hp_at_or_below_pct'),
    (r'no cards in (?:your )?hand|hand is empty', 'hand_empty'),
    (r'without block', 'no_block'),
    (r'at least (\{\w+\}|\d+) block', 'block_at_least'),
    (r'discarded (?:a card|cards?) this turn', 'discarded_this_turn'),
    (r'(?:do|did) not play any attacks', 'no_attacks_played'),
    (r'(\{\w+\}|\d+) or fewer .*?cards?|(?:fewer than|or fewer) .*?cards?', 'few_cards_played'),   # v6: cond_n = the most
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
    (r'if this (?:card )?is in your exhaust pile', 'in_exhaust_pile'),
    (r'if this is in your hand', 'in_hand'),
    (r'\b(?:frost|lightning|dark|plasma|glass) orbs?\b|if you have frost', 'orb'),   # v3: "unique orb" is a count
    (r'osty is alive|if osty is\b', 'osty_alive'),
    (r'if you play (?:\{\w+\}|\d+) more cards', 'none'),
    (r'during your turn|on your turn', 'during_your_turn'),
    (r'\belites?\b', 'elite_combat'),
    (r'\bboss\b', 'boss_combat'),
    (r'^if |, if |\bwhile\b|\bonly if\b|can only be played|\bif\b', 'unknown'),   # a condition no rule reads
]
COND_RES = [(re.compile(p), c) for p, c in COND_RULES]

FILTER_WORDS = {'attack': 'attack', 'attacks': 'attack', 'skill': 'skill', 'skills': 'skill', 'power': 'power',
                'powers': 'power', 'shiv': 'shiv', 'shivs': 'shiv', 'status': 'status', 'curse': 'curse',
                'strike': 'strike', 'strikes': 'strike', 'ethereal': 'ethereal', 'retained': 'retained'}

# effect rules: (regex, effect, amount group index or None, extras)
EFFECT_RULES = [
    (r'shuffle all your cards into|shuffle (?:it|this|your discard pile) into', 'shuffle_into_draw', None, {'scope': 'cards'}),
    (r'(?:an? |\w+ )?(?:attack|skill|power|card)s? hits? all enemies|shivs (?:now )?hit all enemies|now hits all enemies|now deals damage to all enemies', 'hit_all', None, {'scope': 'all_enemies'}),
    (r'gain (?:an additional |additional )?' + NUM + r' block from', 'block_mod', 1, {'scope': 'self'}),
    (r'must be played before', 'play_restriction', None, {'scope': 'cards'}),
    (r'^end your turn\b', 'end_turn', None, {'scope': 'self'}),          # v3 (Void Form: an effect, not a trigger)
    (r'reduce all damage taken and hp los[st]\w* (?:by this creature )?to (\{\w+\}|\d+)', 'hp_loss_mod', 1, {'scope': 'self'}),
    (r'return all stolen (\w+) to the player', 'restore', None, {'scope': 'one_enemy'}),
    (r'(\w+) triggers? immediately', 'trigger_now', None, {}),
    (r'add (sly|retain|replay|innate|ethereal) to', 'grant_kw', None, {'scope': 'cards'}),
    (r'^(?:\w+s)(?: and \w+s)? gain (ethereal|innate)\b', 'grant_kw', None, {'scope': 'cards'}),
    (r'^(?:they|it) gains? (ethereal|innate|sly)\b|apply (ethereal|sly) to (?:them|it)\b', 'grant_kw', None, {'scope': 'cards'}),   # v4
    (r'increase (\w+) by ' + NUM, 'grow', None, {'scope': 'none'}),   # v3: whose status it is, the text does not say
    (r'is summoned|summons\b', 'summon', None, {'scope': 'self'}),
    (r'transforms? into (?:a |an )?[\w ]*relic', 'gain_relic', None, {'scope': 'self', 'default': 1}),
    (r'prevent the next (\{\w+\}|\d+) times|only loses? (\{\w+\}|\d+) hp instead', 'hp_loss_mod', 1, {'scope': 'self'}),
    (r'ignore paths|special path|replace the act \d map|no longer encountered in \? rooms|mark (\{\w+\}|\d+) random combats', 'map_mod', 1, {}),
    (r'vakuu plays|plays\s+for you', 'autoplay', None, {'scope': 'cards', 'amount_kind': 'all'}),
    (r'increase it to ' + NUM, 'damage_mod', 1, {'scope': 'one_enemy'}),
    (r'(?:, |^)(?:you will be eaten and )?die\b|\bit dies\b', 'die', None, {'scope': 'self'}),
    (r'no longer (?:gain gold|obtain potions)|can no longer (?:gain gold|obtain potions)', 'play_restriction', None, {'scope': 'self'}),
    (r'you may reroll|reroll each card reward', 'reward_mod', None, {'scope': 'self'}),
    (r'(?:chest|reward)s? you open (?:is|are) empty', 'reward_mod', None, {'scope': 'none'}),   # v4 (Silver Crucible)
    (r'(?:obtain|gain) ' + NUM + r' card rewards?', 'card_reward', 1, {'scope': 'self'}),
    (r'reduce (?:the )?(\w+) by ' + NUM + r'|(\w+) is reduced by ' + NUM, 'decay', None, {'scope': 'self'}),
    (r'remove all (\w+) and block from', 'strip', None, {'scope': 'one_enemy'}),
    (r'trigger the passive(?: ability)?|trigger all (?:lightning|frost|dark|plasma|glass)\b', 'other', None, {'scope': 'self'}),
    (r'choose (?:a|\d+|\{\w+\}|1 of (?:\{\w+\}|\d+)) cards? (?:in|from) your (?:draw|discard) pile .*?(?:into|to) your hand|put (?:a|\d+|\{\w+\}) .*?cards? from your (?:draw|discard) pile into your hand', 'select_to_hand', None, {'scope': 'cards', 'default': 1}),
    (r'put every [\w ]*?cards? from your (?:draw|discard) pile into your hand', 'select_to_hand', None, {'scope': 'cards', 'amount_kind': 'all'}),
    (r'choose (?:1|one|a|an) of (?:\{\w+\}|\d+) [^.]*?(?:cards?|attacks?|skills?|powers?|packs? of cards)\b[^.]*?(?:to add|and add)[^.]*?(?:into|to) your (hand|deck)', 'create_card', None, {'default': 1}),
    (r'deals? ' + NUM + r' less damage', 'damage', 1, {'neg': True}),
    (r'damage all (?:other )?enemies equal to', 'damage', None, {'amount_kind': 'equal_to', 'scope': 'all_enemies'}),
    (r'deals? (?:damage equal to|additional damage equal to)', 'damage', None, {'amount_kind': 'equal_to'}),
    (r'deals? ' + NUM + r' (?:additional )?damage', 'damage', 1, {}),
    (r'deals? (?:damage|\{\w+\} damage)', 'damage', None, {}),
    (r'takes? ' + NUM + r' damage\b', 'self_damage', 1, {'scope': 'self'}),     # v3: blockable damage to yourself
    (r'(?:takes?|loses?) ' + NUM + r' (?:damage|hp)\b', 'lose_hp', 1, {'scope': 'self'}),
    (r'gains? block equal to|block equal to', 'block', None, {'amount_kind': 'equal_to', 'scope': 'self'}),
    (r'(?:gains?|with|grants?|and) (?:an additional |additional |another )?' + NUM + r' block', 'block', 1, {'scope': 'self'}),
    (r'double your block gain', 'block_mod', None, {'amount_kind': 'times', 'scope': 'self', 'default': 2}),  # v3 (Shadowmeld)
    (r'double your block', 'block', None, {'amount_kind': 'times', 'scope': 'self', 'default': 2}),
    (r'\bdouble x\b', 'x_mod', None, {'amount_kind': 'times', 'scope': 'this_card', 'default': 2}),   # v3 (Heavenly Drill)
    (r'\bkill (?:all )?(?:enemies|the enemy|it)\b', 'kill', None, {}),                                # v3 (End of Days)
    (r"\bset (?:their|its|the enemy's) hp to 0\b", 'kill', None, {}),                             # v6 (Judgement)
    (r'up to (\{\w+\}|\d+) block persists', 'retain_block', 1, {'scope': 'self'}),
    (r'block is not removed|block persists|no longer lose block|block .*? not removed', 'retain_block', None, {'scope': 'self'}),
    (r'draws? ' + NUM + r' (?:additional |more )?cards?', 'draw', 1, {'scope': 'self'}),
    (r'draws? ' + NUM + r' fewer cards?', 'draw_mod', 1, {'neg': True, 'scope': 'self'}),
    (r'draw that many|draws? (?:1 )?cards? for each', 'draw', None, {'scope': 'self', 'amount_kind': 'per_count'}),
    (r'draw cards until your hand is full', 'draw', None, {'scope': 'self', 'amount_kind': 'until_full'}),
    (r'fill your hand with', 'create_card', None, {'scope': 'cards', 'amount_kind': 'per_count'}),
    (r'obtain (?:an? |\d+ |\{\w+\} )?(?:additional copy|[\w ]*?cards?)\b(?! rewards?)', 'create_card', None, {'scope': 'cards', 'pile': 'deck', 'default': 1}),
    (r'create (?:an?|\d+|\{\w+\}) [\w ]*?cop(?:y|ies)', 'create_card', None, {'scope': 'cards', 'pile': 'hand', 'default': 1}),
    (r'cannot draw|may not draw', 'play_restriction', None, {'scope': 'self'}),
    (r'effects of your (?:cost )?x|x cost', 'x_mod', None, {'scope': 'cards'}),
    (r'(?:increase the damage of|increase this card\'s damage|permanently increase|increase this damage)[^.]*? by ' + NUM, 'damage_mod', 1, {'scope': 'cards'}),
    (r'increase the damage of|increase this card\'s damage|permanently increase', 'damage_mod', None, {'scope': 'cards'}),
    (r'draw a card|draw 1 card|draws? cards?\b', 'draw', None, {'scope': 'self', 'default': 1}),
    (r'(?:gains?|with|grants?) (?:an additional |additional )?(\{\w+\}|\d+) (?:additional )?energy', 'energy', 1, {'scope': 'self'}),
    (r'lose (\{\w+\}) energy', 'lose_energy', 1, {'scope': 'self'}),
    (r'energy is now conserved|conserve', 'energy_mod', None, {'scope': 'self'}),
    (r'gains? (\{\w+\}) stars?', 'stars', 1, {'scope': 'self'}),
    (r'heal (?:for )?(?:an additional )?(\{\w+\}|\d+)(%)?', 'heal', 1, {'scope': 'self'}),
    (r'heal all of your hp', 'heal', None, {'scope': 'self', 'amount_kind': 'all'}),
    (r'heal (?:hp equal to|to (\{\w+\}|\d+)%)', 'heal', 1, {'scope': 'self'}),
    (r'(?:raise your max hp by |gains? (?:an additional )?)' + NUM + r'(?: max hp)?', 'max_hp', 1, {'scope': 'self', 'need': 'max hp'}),
    (r'lose ' + NUM + r' max hp', 'lose_max_hp', 1, {'scope': 'self'}),
    (r'(?:gains?|drop|spend .*?to gain) ' + NUM + r' (?:additional )?gold', 'gold', 1, {'scope': 'self'}),
    (r'lose all gold', 'lose_gold', None, {'scope': 'self', 'amount_kind': 'all'}),
    (r'spend (\{\w+\}|\d+) gold|lose (\{\w+\}|\d+) gold', 'lose_gold', 1, {'scope': 'self'}),
    (r'(\d+|\{\w+\})% (?:additional )?gold|additional gold', 'gold_mod', 1, {'scope': 'self'}),
    (r'(?<!to )(?:add|shuffle|create|obtain|gain the card|receive)\b[^.]{0,90}?(?:into|to|on top of) your (hand|draw pile|discard pile|deck)',
     'create_card', None, {}),
    (r'choose (?:1|one) of (?:\{\w+\}|\d+) .*?(?:cards?|attacks?|skills?|powers?)', 'create_card', None, {'default': 1}),
    (r'\bupgrade\b|\bupgraded for\b|is upgraded|are upgraded|upgrade it', 'upgrade', None, {'scope': 'cards'}),
    (r'\btransform', 'transform', None, {'scope': 'cards'}),
    (r'remove (\{\w+\}|\d+|a|an) (?:cards? )?(?:from your deck|cards?)', 'remove_card', 1, {'scope': 'cards'}),
    (r'^removed from your deck', 'remove_card', None, {'scope': 'cards', 'default': 1}),
    (r'\benchant(?!ment)(?!ed (?:attacks?|cards?|skills?))', 'enchant', None, {'scope': 'cards'}),
    (r'\bexhaust\b(?! pile)', 'exhaust', None, {'scope': 'cards'}),
    (r'no longer discard your hand|retain your hand', 'retain', None, {'scope': 'cards', 'amount_kind': 'all', 'default': 1}),
    (r'\bdiscard\b(?! pile)', 'discard', None, {'scope': 'cards'}),
    (r'\bretain\b', 'retain', None, {'scope': 'cards'}),
    (r'(?:put|return) .*?(?:into your hand|on top of your draw pile|to your hand)', 'select_to_hand', None, {'scope': 'cards'}),
    (r'shuffle all your cards|shuffle (?:it|this|your discard pile)', 'shuffle_into_draw', None, {'scope': 'cards'}),
    (r'\bplay (?:a copy|(?:\{\w+\}|\d+) random|it\b|the top|your last|every)|is played (?:against|an? (?:extra|additional) time)|played an extra time|played an additional time|plays? a copy|are played', 'autoplay', None, {'scope': 'cards'}),
    (r'fill all (?:your )?empty potion slots|slots? filled with', 'gain_potion', None, {'scope': 'self', 'amount_kind': 'all'}),
    (r'(?<!no longer )(?:procure|obtain|brews?|fill .*?with) .*?potions?|potion-shaped|potions always appear|\bprocure\b', 'gain_potion', None, {'scope': 'self'}),
    (r'potion slots?', 'potion_slot', None, {'scope': 'self'}),
    (r'(?:obtain|receive|gain|drops?|and) (?:(?!curse)[^.,])*?(?<!\{)relics?\b|relic when', 'gain_relic', None, {'scope': 'self'}),
    (r'(?:gain|obtain|receive|drops?|an additional|additional|more)[^.]*?card rewards?', 'card_reward', None, {'scope': 'self'}),
    (r'costs? (\{\w+\}|\d+) (?:energy )?less|reduce (?:its|this card\'s) cost by (\{\w+\}|\d+)', 'cost_change', 1, {'scope': 'cards', 'neg': True}),
    (r'costs? (?:an additional |additional )?(\{\w+\}|\d+) (?:more )?energy(?! or more)|costs? (\{\w+\}|\d+) more|increase the cost of this card by (\{\w+\}|\d+)', 'cost_change', 1, {'scope': 'cards'}),
    (r'costs? 0|is free to play|it\'s free|are free|\bis free\b|free to play', 'cost_change', None, {'scope': 'cards', 'free': True}),
    (r'cost of|reduce (?:its|this card\'s) cost|increase this card\'s cost|randomi[sz]e the cost', 'cost_change', None, {'scope': 'cards'}),
    (r'\bchannel\b', 'channel_orb', None, {'scope': 'self'}),
    (r'\bevoke\b', 'evoke_orb', None, {'scope': 'self'}),
    (r'(?<!of your )orb slots?', 'orb_slot', None, {'scope': 'self'}),
    (r'\bsummon (\{\w+\}|\d+)', 'summon', 1, {'scope': 'self'}),
    (r'will accompany you', 'summon', None, {'scope': 'self'}),
    (r'\binstead\b', 'prevent_death', None, {'scope': 'self', 'need_trig': 'would_die'}),
    (r'gain the card [\w\' ]+', 'create_card', None, {'scope': 'cards', 'pile': 'deck', 'default': 1}),
    (r'\bforge (\{\w+\}|\d+)', 'forge', 1, {'scope': 'self'}),
    (r'\bstun', 'stun', None, {}),
    (r'take an extra turn|extra turn', 'extra_turn', None, {'scope': 'self'}),
    (r'(?:deal|take)s? (?:\d+% |\{\w+\}% )?(?:more|less|double|triple|additional) (?:attack )?damage|takes? an additional (?:\{\w+\}|\d+)% damage|deals? (?:double|triple) damage|additional damage|damage .*?(?:more|less)|deal (?:\{\w+\}|\d+)% additional|(?:double|triple) attack damage', 'damage_mod', None, {}),
    (r'triple your block', 'block', None, {'amount_kind': 'times', 'scope': 'self', 'default': 3}),
    (r'double the amount|doubles? (?:its|the|block)|double its effect', 'double', None, {'scope': 'self'}),
    (r'lose (?:\{\w+\}|\d+) less|cannot lose more than|lose less', 'hp_loss_mod', None, {'scope': 'self'}),
    (r'discount|prices are reduced|% off', 'price_mod', None, {'scope': 'none'}),
    (r'you may (?:cook|dig|choose any number of options)|can now (?:gain strength|dig)|can be kindled', 'rest_mod', None, {}),
    (r'curses?\b.*?(?:to your deck)|add .*?curse|obtain a unique curse|receive greed', 'add_curse', None, {'scope': 'cards'}),
    (r'cannot (?:play|draw) more than (\{\w+\}|\d+)|can only play (\{\w+\}|\d+)', 'play_restriction', 1, {'scope': 'cards'}),
    (r'may not draw|you can no longer|cannot gain block', 'play_restriction', None, {'scope': 'self'}),
    (r'(?:gains? )?(\{\w+\}|\d+) replay|replay (\{\w+\}|\d+)', 'replay', 1, {'scope': 'cards'}),
    (r'card rewards? (?:can now |now )?contain|card rewards? (?:are|is) |card rewards? gain', 'reward_mod', None, {'scope': 'none'}),
    (r'(?<!without )\breplay\b|played an additional time', 'replay', None, {'scope': 'cards'}),
    (r'give another player ' + NUM + r' block', 'block', 1, {'scope': 'ally'}),
    (r'revives?', 'prevent_death', None, {'scope': 'self'}),
    (r'(?:increases?|reduces?|gain \d+% less|less|more) block|block gained', 'block_mod', None, {'scope': 'self'}),
    (r'triple damage|attack damage by|(?:receives?|takes?) .*?% (?:more|less)', 'damage_mod', None, {}),
    (r'(\{\w+\}|\d+) less energy', 'energy_mod', 1, {'scope': 'self', 'neg': True}),     # v3: "Gain 1 less energy per turn"
    (r'energy less|less energy|more energy', 'energy_mod', None, {'scope': 'self'}),
    (r'negates? (\{\w+\}|\d+)? ?debuffs?', 'power_mod', 1, {'scope': 'self'}),
    (r'afflicted|are downgraded|are ethereal|tainted|gains sly', 'afflict', None, {'scope': 'cards'}),
    (r'placed on (?:the )?top of your draw pile', 'select_to_hand', None, {'scope': 'cards'}),
    (r'can only play|cannot play', 'play_restriction', None, {'scope': 'self'}),
    (r'effectiveness of orbs|triggers? its passive', 'other', None, {'scope': 'self'}),
    (r'\bdies\b|\bdie\b|awakens|hatches|stolen', 'other', None, {}),
]
EFFECT_RES = [(re.compile(p), e, g, x) for p, e, g, x in EFFECT_RULES]
POWER_VERB_RE_T = r'(apply|applies|gain|gains|lose|loses|with|have|has|and|give another player|gains replay) (?:an additional |additional )?{num} (?:additional )?({names})'


def _resolve_amount(tok, vars_get, item_kind):
    if tok is None:
        return None
    tok = tok.strip()
    if tok.startswith('{'):
        name = tok[1:-1].split('.')[0]
        conv = None
        if name.endswith(('__pm', '__pl')):
            name, conv = name[:-4], name[-2:]
        if name.lower() == 'amount' and item_kind == 'power':
            return (1, 1, 'per_stack', 'Amount')
        got = vars_get(name)
        if got is not None:
            a, b = got
            if conv == 'pm':
                a, b = (round((v - 1) * 100) if v < 10 else v for v in (a, b))
            elif conv == 'pl':
                a, b = (round((1 - v) * 100) if v < 10 else v for v in (a, b))
            return (a, b, 'percent' if conv else 'flat', name)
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
                 card_type: str = '', variant: str = 'base', item_id: str = '') -> tuple[list[Clause], dict]:
    base, upg = render_template(template)
    if variant == 'upg':
        base = upg
    info = {'plain': base, 'sentences': 0, 'covered': 0, 'unresolved': [], 'unknown': []}
    out: list[Clause] = []
    if not base:
        return out, info
    sents = sentences(base)
    info['sentences'] = len(sents)
    default_trig = {'card': 'on_play', 'potion': 'on_play', 'relic': 'passive', 'power': 'passive'}[item_kind]
    carry_trig = None
    for si, s in enumerate(sents):
        low = s.lower()
        trig, extra, tmatch = None, {}, None
        best = None
        for rx, t, x in TRIGGER_RES:
            m = rx.search(low)
            if m and (best is None or m.start() < best[0].start()):
                best = (m, t, x)
        if best and item_kind in ('card', 'potion') and best[1] == 'hp_lost' and best[0].group(0).startswith('if you lost hp'):
            best = None                            # v3: "If you lost HP this turn, ..." is a condition of the play
        if best:
            tmatch, trig, extra = best
        if trig is None and carry_trig == 'pickup' and item_kind == 'relic':
            trig, extra = 'pickup', {'freq': 'one_shot'}
        if trig is None:
            refers_back = low.startswith(('it', 'its', 'they')) or re.search(r'\bthe chosen card\b|\bthat card\b', low)
            trig = carry_trig if (carry_trig and item_kind in ('relic', 'power') and refers_back) else default_trig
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
        if tmatch and (extra.get('freq') == 'nth_turn' or extra.get('nth_card')):
            r = _resolve_amount(tmatch.group(1), vars_get, item_kind)
            trig_n = int(r[0]) if r and r[2] == 'flat' else 0
        freq, freq_n = extra.get('freq', 'none'), 0
        if freq == 'none':
            for rx, f in FREQ_RES:
                m = rx.search(low)
                if m and f == 'this_turn' and not re.search(r'\bthis turn\b', _strip_counts(low, keep_triggers=True)):
                    continue                       # v3: "if you have Exhausted a card this turn" is no frequency
                if m:
                    freq = f
                    g = next((x for x in m.groups() if x), None) if m.groups() else None
                    r = _resolve_amount(g, vars_get, item_kind) if g else None
                    freq_n = int(r[0]) if r and r[2] == 'flat' else 0
                    if freq == 'every_n_turns' and 'every other' in low:
                        freq_n = 2
                    if freq == 'limited_uses' and '(works once)' in low:
                        freq_n = 1
                    break
            if freq == 'none' and trig in ('card_played', 'attacked', 'card_drawn') and re.search(r'\beach turn\b', low):
                freq = 'once_per_turn'
        elif freq in ('first_n_turns', 'next_n_combats', 'next_n_turns', 'after_n_turns', 'every_n_combats',
                      'after_n_combats', 'every_n_turns') and tmatch and tmatch.groups():
            g = next((x for x in tmatch.groups() if x), None)
            r = _resolve_amount(g.strip() if g else None, vars_get, item_kind)
            freq_n = int(r[0]) if r and r[2] == 'flat' else 0
        cond, cond_n = extra.get('cond', 'none'), 0
        cond_filters = ()
        if cond == 'none':
            fe = re.search(r'\bfor (?:each|every)\b', low)
            for rx, c in COND_RES:
                m = rx.search(low)
                if m and fe and m.start() > fe.start() and not re.search(r'[,.;]', low[fe.start():m.start()]):
                    continue                       # v3: part of the count phrase ("for each unique Orb"), not a condition
                if m:
                    if c in ('drew_card_type', 'no_card_type_in_hand', 'all_hand_card_type'):
                        cond_filters = _filters_in(m.group(1))
                        cond = c
                        break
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
                if item_kind == 'power' and pid == item_id:
                    continue                # a power's text naming itself ("Gain N additional energy next turn")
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
            for m in re.finditer(r'(gains?|apply|applies) (' + lex.power_re.pattern[3:-3] + r') ' + NUM + r'(?!\w)', body):
                if any(a <= m.start() < b for a, b in taken):
                    continue
                c = Clause(trigger=trig, trig_filter=filt, freq=freq, freq_n=freq_n, cond=cond, cond_n=cond_n,
                           effect='apply_power', power=lex.power_titles.get(m.group(2), ''), source=2)
                r = _resolve_amount(m.group(3), vars_get, item_kind)
                if r:
                    c.amount, c.amount_upg, c.amount_kind, c.var = r
                c.scope = _scope(low, m.start(), m.group(1), item_kind, target_type)
                made.append((m.start(), c))
                taken.append((m.start(), m.end()))
            for m in re.finditer(r'start (?:each )?combat (' + lex.power_re.pattern[3:-3] + r')', low):
                c = Clause(trigger=trig, freq=freq, cond=cond, effect='apply_power', power=lex.power_titles.get(m.group(1), ''),
                           amount=1, amount_upg=1, amount_kind='flat', scope='self', source=2)
                made.append((m.start(), c))
                taken.append((m.start(), m.end()))
            # v3: "Double the enemy's Vulnerable": the status and whose it is
            for m in re.finditer(r"double (the enemy's|the target's|its|your|their|all enemies') (" + lex.power_re.pattern[3:-3] + r")\b", body):
                who = m.group(1)
                c = Clause(trigger=trig, trig_filter=filt, freq=freq, freq_n=freq_n, cond=cond, cond_n=cond_n,
                           effect='double', power=lex.power_titles.get(m.group(2), ''), amount=2, amount_upg=2,
                           amount_kind='times', source=2,
                           scope='self' if who == 'your' else 'all_enemies' if who.startswith('all') else
                           ('one_enemy' if item_kind in ('card', 'potion') or who != 'its' else 'self'))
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
                if x.get('need_trig') and trig != x['need_trig']:
                    continue
                if eff in ('exhaust', 'discard') and re.search(r'(?:is|are|was|be) ' + eff, body[max(0, m.start() - 12):m.end()]):
                    continue
                c = Clause(trigger=trig, trig_filter=filt, trig_n=trig_n, freq=freq, freq_n=freq_n, cond=cond,
                           cond_n=cond_n, effect=eff, source=2, scope=x.get('scope', 'none'), unknown=int(cond == 'unknown'))
                if eff == 'max_hp' and re.search(r'lose', body[max(0, m.start() - 6):m.start() + 5]):
                    continue
                if eff in ('restore', 'trigger_now', 'grant_kw', 'grow'):
                    word = next((g for g in m.groups() if g), '')
                    pid = lex.power_titles.get(word, '')
                    if eff == 'grant_kw':
                        c.effect = {'retain': 'retain', 'replay': 'replay'}.get(word, 'afflict')
                        c.amount, c.amount_upg, c.amount_kind = 1, 1, 'flat'
                        c.filters = _filters_in(low[m.end():]) or _filters_in(low[:m.start() + 30])
                    elif not pid:
                        continue
                    elif eff == 'restore':     # "return all stolen Dexterity to the player"
                        c.effect, c.power, c.amount, c.amount_upg, c.amount_kind = 'apply_power', pid, 1, 1, 'all'
                    elif eff == 'trigger_now':  # "Poison triggers immediately": the target loses HP = its Poison
                        c.effect, c.amount_kind, c.count_of = 'lose_hp', 'equal_to', 'poison_on_enemies'
                        c.scope = made[-1][1].scope if made else (out[-1].scope if out else 'one_enemy')
                    else:                      # "Increase Sandpit by 1"
                        c.effect, c.power = 'apply_power', pid
                        r = _resolve_amount(m.group(2), vars_get, item_kind)
                        if r:
                            c.amount, c.amount_upg, c.amount_kind, c.var = r
                    made.append((m.start(), c))
                    taken.append((m.start(), m.end()))
                    continue
                if eff in ('decay', 'strip'):
                    pname = next((g for g in m.groups() if g and not g.startswith('{') and not g.isdigit()), '')
                    pid = lex.power_titles.get(pname, '') if pname else ''
                    if not pid:
                        continue
                    if eff == 'decay':        # "then reduce Poison by 1": the status loses N stacks
                        c.effect, c.power = 'apply_power', pid
                        r = _resolve_amount(next((g for g in reversed(m.groups()) if g), None), vars_get, item_kind)
                        if r:
                            c.amount, c.amount_upg, c.amount_kind, c.var = -r[0], -r[1], r[2], r[3]
                        c.scope = 'self'
                    else:                     # "Remove all Artifact and Block from the enemy"
                        c.effect, c.power, c.amount_kind, c.scope = 'remove_power', pid, 'all', 'one_enemy'
                        made.append((m.start(), c))
                        c = Clause(trigger=trig, freq=freq, cond=cond, effect='block', scope='one_enemy', amount=-1,
                                   amount_upg=-1, amount_kind='all', source=2)
                    made.append((m.start() + 1, c))
                    taken.append((m.start(), m.end()))
                    continue
                tok = None
                if gi and m.groups():
                    tok = next((g for g in m.groups()[gi - 1:] if g and g != '%'), None)
                r = _resolve_amount(tok, vars_get, item_kind) if tok else None
                if r:
                    c.amount, c.amount_upg, c.amount_kind, c.var = r
                    if r[2] == 'flat' and r[0] == 0 and r[3]:
                        info['unresolved'].append(r[3])
                        c.unknown = 1               # the amount is a placeholder the defs do not resolve
                    if r[2] in ('flat', 'percent', 'per_stack'):
                        end = body.find(tok.lower() if tok.startswith('{') else tok, m.start()) + len(tok)
                        if body[end:end + 1] == '%':
                            c.amount_kind = 'percent_stack' if r[2] == 'per_stack' else 'percent'
                    if eff == 'heal' and m.lastindex and m.lastindex >= 2 and m.group(2) == '%':
                        c.amount_kind = 'percent'
                elif x.get('free'):
                    c.amount, c.amount_upg, c.amount_kind = 0, 0, 'flat'
                    c.var = 'free'
                elif x.get('amount_kind'):
                    c.amount_kind = x['amount_kind']
                    if x.get('default'):
                        c.amount = c.amount_upg = x['default']
                elif x.get('default'):
                    c.amount, c.amount_upg, c.amount_kind = x['default'], x['default'], 'flat'
                if x.get('neg'):
                    c.amount, c.amount_upg = -c.amount, -c.amount_upg
                if eff in ('damage_mod', 'block_mod', 'gold_mod', 'price_mod', 'hp_loss_mod') and c.amount_kind == 'none':
                    seg = body[max(0, m.start() - 40):m.end() + 40]
                    pm = re.search(r'(\{\w+\}|\d+)% (more|less|additional|off|discount)?', seg)
                    rm_ = re.search(r'reduced by (\{\w+\}|\d+)%', seg)
                    if rm_:                                               # v3: "prices are reduced by 20%"
                        r2 = _resolve_amount(rm_.group(1), vars_get, item_kind)
                        if r2:
                            c.amount, c.amount_upg, c.amount_kind, c.var = -r2[0], -r2[1], 'percent', r2[3]
                            pm = None
                    tm = re.search(r'\b(double|triple)\b', body[max(0, m.start() - 20):m.end() + 20])
                    if pm:
                        r2 = _resolve_amount(pm.group(1), vars_get, item_kind)
                        if r2:
                            sign = -1 if pm.group(2) == 'less' or (pm.group(2) in ('off', 'discount')) else 1
                            c.amount, c.amount_upg, c.var = sign * r2[0], sign * r2[1], r2[3]
                            c.amount_kind = 'percent_stack' if r2[2] == 'per_stack' else 'percent'
                    elif rm_:
                        pass
                    elif tm:
                        c.amount = c.amount_upg = 2 if tm.group(1) == 'double' else 3
                        c.amount_kind = 'times'
                    else:
                        am = re.search(r'(?:deals?|gains?|takes?) (?:an additional )?(\{\w+\}|\d+) (?:additional|more|less)', body[max(0, m.start() - 30):m.end() + 5])
                        if am:
                            r2 = _resolve_amount(am.group(1), vars_get, item_kind)
                            if r2:
                                c.amount, c.amount_upg, c.amount_kind, c.var = r2
                if eff == 'damage_mod' and re.search(r"\bblock\b", body[m.start():m.end() + 25]) \
                        and not re.search(r'\bdamage\b', body[m.start():m.end() + 25]):
                    c.effect = eff = 'block_mod'      # v3: "Permanently increase this card's Block by 3"
                if eff == 'damage_mod':               # v6: what is increased must be damage (or Block, above)
                    nm = re.match(r"(?:permanently )?increase (this card's|the) ([a-z][a-z ]*?) (?:of|by)\b",
                                  body[m.start():])
                    if nm and nm.group(2) not in ('damage', 'block'):
                        c.amount = c.amount_upg = 0
                        pid = lex.power_titles.get(nm.group(2), '')
                        if pid:                       # "increase this card's Aim by 2": the status this card gives
                            c.effect = eff = 'power_mod'
                            c.power = pid
                            r2 = _resolve_amount(tok, vars_get, item_kind) if tok else None
                            if r2:
                                c.amount, c.amount_upg, c.amount_kind, c.var = r2
                            if nm.group(1) == "this card's":
                                c.scope = 'this_card'
                            elif lex.card_re is not None:   # "the Aim of this Show Off": that card
                                cm = lex.card_re.search(body[m.start() + nm.end():m.end() + 10])
                                if cm:
                                    c.card = lex.card_titles.get(cm.group(1), '')
                        else:                         # an increased quantity the rules do not know: unknown, no guess
                            c.effect = eff = 'unknown'
                            c.amount_kind, c.var, c.unknown = 'none', '', 1
                if eff == 'damage' and 'additional' in body[m.start():m.end()] and not re.match(r'\s*deals?\b', low[:m.start() + 6]) \
                        and (trig != default_trig or not low.startswith('deal')):
                    c.effect = eff = 'damage_mod'
                    c.scope = 'none'
                    for w in re.findall(r'[a-z]+', low[:m.start()]):
                        if w in FILTER_WORDS and c.trig_filter == 'any':
                            c.trig_filter = FILTER_WORDS[w]
                if eff == 'kill':
                    c.scope = 'all_enemies' if 'enemies' in body[m.start():m.end()] else 'one_enemy'
                if eff == 'self_damage' and re.search(r'enem(?:y|ies)', low[max(0, m.start() - 25):m.start()]):
                    c.effect = eff = 'damage'          # "the enemy takes N damage": damage to it, not to yourself
                if eff == 'lose_hp' and re.search(r'enem(?:y|ies)', low[max(0, m.start() - 25):m.start()]):
                    c.scope = 'all_enemies' if 'all enemies' in low[max(0, m.start() - 25):m.start()] else 'one_enemy'
                if eff == 'damage' and x.get('scope') != 'all_enemies':
                    c.scope = _scope(low, m.start(), 'deal', item_kind, target_type)
                    tail = low[m.end():m.end() + 40]
                    if re.match(r'\s*twice', tail):
                        c.repeat = c.repeat_upg = 2
                    rm = re.match(r'(?: to [\w ]+?)?\s*(\{\w+\}|\d+|x) times', tail)
                    if rm:
                        rr = _resolve_amount(rm.group(1), vars_get, item_kind)
                        if rr and rr[2] == 'flat':
                            c.repeat, c.repeat_upg = int(rr[0]), int(rr[1])
                        elif rr and rr[2] == 'x_cost':
                            c.repeat = c.repeat_upg = -1
                if eff == 'damage_mod' and not x.get('scope'):
                    c.scope = 'all_enemies' if 'enem' in low else 'self'
                    if item_kind in ('card', 'potion') and re.search(r"\benemy(?:'s)?\b", low) \
                            and not re.search(r'\benemies\b', low) and target_type in ('AnyEnemy', ''):
                        c.scope = 'one_enemy'      # v3: "Enemy's attacks deal 30% less damage" (Beetle Juice): the target
                if eff == 'create_card':
                    pile = m.group(1) if m.groups() and m.group(1) else x.get('pile', '')
                    if pile not in ('hand', 'draw pile', 'discard pile', 'deck'):
                        pm2 = re.search(r'(?:into|to|on top of) your (hand|draw pile|discard pile|deck)', low[m.start():])
                        pile = pm2.group(1) if pm2 else ''
                    c.pile = {'hand': 'hand', 'draw pile': 'draw', 'discard pile': 'discard', 'deck': 'deck'}.get(pile, 'none')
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
                    # "add 2 random Curses and 3 Apparitions to your Deck": one clause per counted part
                    span = body[m.start():m.end()]
                    parts = re.findall(r'(\{\w+\}|\d+|an?|one) (?:random |additional )?([a-z\'][\w\' ]*?)(?= and | to | into |,|$)', span)
                    if len(parts) >= 2 and ' and ' in span and lex.card_re is not None:
                        for tok2, name in parts[1:]:
                            cm2 = lex.card_re.search(name)
                            r3 = _resolve_amount(tok2, vars_get, item_kind)
                            if not r3 or not (cm2 or 'curse' in name):
                                continue
                            c2 = Clause(**{f: getattr(c, f) for f in c.__dataclass_fields__})
                            c2.amount, c2.amount_upg, c2.amount_kind, c2.var = r3
                            c2.card = lex.card_titles.get(cm2.group(1), '') if cm2 else ''
                            c2.effect = 'create_card' if c2.card else 'add_curse'
                            made.append((m.start() + 1, c2))
                        first = parts[0]
                        r3 = _resolve_amount(first[0], vars_get, item_kind)
                        if r3:
                            c.amount, c.amount_upg, c.amount_kind, c.var = r3
                        cm1 = lex.card_re.search(first[1])
                        c.card = lex.card_titles.get(cm1.group(1), '') if cm1 else ''
                        c.effect = 'create_card' if c.card or 'curse' not in first[1] else 'add_curse'
                    if c.pile == 'deck' and trig == 'on_play' and item_kind == 'card':
                        pass
                if eff in ('upgrade', 'transform', 'enchant', 'exhaust', 'discard', 'remove_card', 'retain') and c.amount_kind == 'none':
                    am = re.match(r'\s*(?:up to )?(\{\w+\}|\d+|an?|one|all|your hand)(?!\w)', body[m.end():m.end() + 20])
                    if am:
                        if am.group(1) in ('all', 'your hand'):
                            c.amount, c.amount_upg, c.amount_kind = 1, 1, 'all'
                        else:
                            r2 = _resolve_amount(am.group(1), vars_get, item_kind)
                            if r2:
                                c.amount, c.amount_upg, c.amount_kind, c.var = r2
                if eff == 'select_to_hand' and c.amount_kind in ('none', 'flat'):
                    am = re.search(r'choose (\{\w+\}|\d+) cards?\b', body)      # v3: "choose {Amount} cards from it"
                    r2 = _resolve_amount(am.group(1), vars_get, item_kind) if am else None
                    if r2:
                        c.amount, c.amount_upg, c.amount_kind, c.var = r2
                if eff in ('select_to_hand', 'card_reward', 'gain_potion', 'gain_relic', 'potion_slot', 'channel_orb', 'orb_slot') \
                        and not (eff == 'select_to_hand' and c.var == 'Amount'):
                    win = body[max(0, m.start() - 20):m.end() + 20]
                    near = re.search(r'(\{\w+\}|\d+) (?:[\w-]+ ){0,2}(?:relics?|potions?|card rewards?|orb slots?|potion slots?)\b', win)
                    nums = [near.group(1)] if near else re.findall(r'(\{\w+\}|\d+)(?!\w)', win)
                    am = re.match(r'(.*)', nums[0]) if nums else None
                    if am:
                        r2 = _resolve_amount(am.group(1), vars_get, item_kind)
                        if r2:
                            c.amount, c.amount_upg, c.amount_kind, c.var = r2
                made.append((m.start(), c))
                taken.append((m.start(), m.end()))
        made.sort(key=lambda p: p[0])
        for _p, c in made:
            if cond_filters and not c.filters:
                c.filters = cond_filters
        if info.get('choice') and made:            # "Choose 3 Attacks in your Deck. Enchant them ...": the chosen count
            amt, fl = info.pop('choice')
            for _p, c in made:
                if c.effect in ('enchant', 'upgrade', 'transform', 'cost_change', 'create_card', 'exhaust', 'discard') \
                        and (c.amount_kind == 'none' or (c.amount == 1 and amt and amt[0] > 1 and 'them' in low)):
                    if amt:
                        c.amount, c.amount_upg, c.amount_kind = amt[0], amt[1], amt[2]
                    if fl and not c.filters:
                        c.filters = fl
                    if fl and not c.obj:
                        c.obj = fl
                elif c.effect in ('create_card', 'cost_change') and fl and not c.obj:
                    c.obj = fl                     # v4: "Choose an Attack or Power card. Add a copy of that card"
                if c.effect in ('cost_change', 'retain', 'afflict') and c.pile == 'none' and info.get('choice_pile'):
                    c.pile = info['choice_pile']   # v4: "Choose a card in your Hand. It is free to play"
            info.pop('choice_pile', None)
        made = _post_sentence(made, low, body, trig, filt, tmatch, item_kind, card_type, default_trig, vars_get, lex)
        if made:
            info['covered'] += 1
        elif cond not in ('none', 'other') and (len(sents) == 1 or re.match(
                r'^(?:can only be played|this card can only|only playable|no longer works|while |if this is in your hand)', low)):
            info['covered'] += 1                          # a restriction on the whole item ("Can only be played if ...")
            info.setdefault('item_conds', []).append((cond, cond_n, cond_filters))
        elif cond not in ('none', 'other'):
            # v3: a rider sentence with a condition and an effect no rule decodes ("If the enemy is Vulnerable, hits
            # twice."): its own unknown clause carrying the condition; it never makes the other clauses conditional
            made = [(0, Clause(trigger=trig if (tmatch or item_kind in ('card', 'potion')) else 'unknown', trig_n=trig_n,
                               freq=freq, freq_n=freq_n, cond=cond, cond_n=cond_n, effect='unknown', source=2,
                               unknown=1, filters=cond_filters))]
            info['unknown'].append(s)
        elif re.match(r'^repeat this effect', low) and out:
            c2 = Clause(**{f: getattr(out[-1], f) for f in out[-1].__dataclass_fields__})   # once more per counted event
            c2.amount_kind, c2.freq, c2.freq_n = 'per_count', 'none', 0
            c2.count_of = next((cnt for rx, cnt in COUNT_RES if rx.search(low)), 'other')
            made = [(0, c2)]
            info['covered'] += 1
        elif re.match(r'^lasts for (\{\w+\}|\d+) turns', low):
            info.setdefault('item_freqs', []).append((freq, freq_n))    # a duration sentence: applies to the item
            info['covered'] += 1
        elif re.match(r'^choose (?:a|an|another|\d+|\{\w+\}) [\w ]*?(?:cards?|attacks?|skills?|powers?)(?: in your (?:hand|deck))?\.?$', low):
            info['covered'] += 1                          # a selection preface: the next sentence says what happens
            cm = re.match(r'^choose (\d+|\{\w+\})', low)
            info['choice'] = (_resolve_amount(cm.group(1), vars_get, item_kind) if cm else None, _filters_in(low))
            pm_ = re.search(r'in your (hand|draw pile|discard pile|deck)', low)
            if pm_:
                info['choice_pile'] = {'hand': 'hand', 'draw pile': 'draw', 'discard pile': 'discard', 'deck': 'deck'}[pm_.group(1)]
            continue
        elif re.match(r'^extinguishes after (\{\w+\}|\d+) combats', low):
            info.setdefault('item_freqs', []).append(('next_n_combats', freq_n))
            info['covered'] += 1
        elif re.match(r"^(?:it's a|does nothing|poor imitation|get farther away|use targeting)", low):
            info['covered'] += 1                          # flavour / instructions, nothing to decode
        else:
            # a sentence no rule decodes: an explicit unknown marker (its trigger when one was read), never a guess
            made = [(0, Clause(trigger=trig if tmatch else 'unknown', trig_n=trig_n,
                               freq=freq if tmatch or freq not in ('one_shot',) else 'none', freq_n=freq_n,
                               cond=cond, cond_n=cond_n, effect='unknown', source=2, unknown=1))]
            info['unknown'].append(s)
        for _p, c in made:
            c.sent = si                            # v4: the sentence a clause came from (IfUpgraded pairing)
        out.extend(c for _p, c in made)
    for cond, cond_n, cfl in info.get('item_conds', []):
        for c in out:
            if c.cond == 'none':
                c.cond, c.cond_n = cond, cond_n
                if cfl and not c.filters:
                    c.filters = cfl
    for c in out:
        if c.cond == 'unknown':
            c.unknown = 1
    for fq, fq_n in info.get('item_freqs', []):
        for c in out:
            if c.freq == 'none' and c.effect != 'unknown' and c.trigger not in ('rest_site', 'shop', 'map', 'rewards',
                                                                                 'pickup'):
                c.freq, c.freq_n = fq, fq_n
    if variant == 'base':
        rules_v4.upgrade_alternatives(out, template, base, upg, item_kind, lex, vars_get, target_type, card_type,
                                      item_id, text_clauses)
    return out, info


# what "for each X" / "equal to (the number of) X" counts: (phrase regex, COUNTS member)
COUNT_RULES = [
    # v3
    (r'cards? exhausted this combat', 'cards_exhausted_this_combat'),
    (r'ethereal cards? played this combat', 'ethereal_cards_played_this_combat'),
    (r'unique orbs?', 'unique_orbs'),
    (r'(?:each|every) other card in your hand', 'other_cards_in_hand'),
    (r'(?:each|every) skill in your hand', 'skills_in_hand'),
    (r'(?:each|every) attack in your hand', 'attacks_in_hand'),
    (r'(?:each|every) card in your hand|cards? in your hand', 'cards_in_hand'),
    (r'attacks? (?:already )?played this turn', 'attacks_played_this_turn'),
    (r'skills? played this turn', 'skills_played_this_turn'),
    (r'cards? played this turn', 'cards_played_this_turn'),
    (r'cards? played this combat', 'cards_played_this_combat'),
    (r'(?:card|cards) discarded this turn', 'cards_discarded_this_turn'),
    (r'cards? drawn this combat', 'cards_drawn_this_combat'),
    (r'cards? in your draw pile', 'cards_in_draw_pile'),
    (r'cards? in your discard pile', 'cards_in_discard_pile'),
    (r'cards? in your exhaust pile', 'cards_in_exhaust_pile'),
    (r"enemy's doom|doom on the enemy", 'doom_on_enemy'),
    (r'cards? in your deck', 'cards_in_deck'),
    (r'your (?:current )?block', 'current_block'),
    (r'poison on all enemies|poison on the enemy', 'poison_on_enemies'),
    (r'unique debuff', 'debuffs_on_enemy'),
    (r'enemy killed|enemies killed', 'enemies_killed'),
    (r'the turn number', 'turn_number'),
    (r'damage dealt', 'damage_dealt'),
    (r'orb slots?', 'orb_slots'),
    (r'card discarded|cards discarded|discard your hand,? then draw that many|then draw that many', 'cards_discarded'),
]
COUNT_RES = [(re.compile(p), c) for p, c in COUNT_RULES]

# Power cards: a sentence without a trigger phrase describes the power (a standing modifier) unless its effect is an
# immediate gain ("Gain 1 Dexterity.", "Add 4 Shivs")
IMMEDIATE = {'damage', 'block', 'draw', 'energy', 'stars', 'heal', 'max_hp', 'lose_hp', 'gold', 'apply_power',
             'create_card', 'channel_orb', 'summon', 'forge', 'discard', 'exhaust', 'upgrade', 'transform'}
TYPE_WORDS = {'attack': 'attack', 'attacks': 'attack', 'skill': 'skill', 'skills': 'skill', 'power': 'power',
              'powers': 'power', 'shiv': 'shiv', 'shivs': 'shiv', 'defend': 'defend', 'defends': 'defend',
              'strike': 'strike', 'strikes': 'strike', 'upgraded': 'upgraded', 'enchanted': 'enchanted',
              'status': 'status', 'curse': 'curse', 'curses': 'curse', 'ethereal': 'ethereal', 'rare': 'rare',
              'colorless': 'colorless',
              # v3
              'nonattack': 'non_attack', 'zerocost': 'zero_cost', 'common': 'common', 'uncommon': 'uncommon'}


def _filters_in(text):
    """Every card-type word of a filter phrase ("an Attack or Skill", "an Attack, Skill, and Power")."""
    out = []
    text = re.sub(r'\{[^{}]*\}', ' ', text)                             # v3: a placeholder ({Power}) is no type word
    text = re.sub(r'\bnon-(attack|skill|power)', r'non\1', text)        # v3: "non-Attack" is not "Attack"
    text = re.sub(r'\b0 ?energy\b', ' zerocost ', text)                  # v3: "0energy cards"
    for w in re.findall(r"[a-z]+", text):
        f = TYPE_WORDS.get(w)
        if f and f not in out:
            out.append(f)
    return tuple(out)


def _post_sentence(made, low, body, trig, filt, tmatch, item_kind, card_type, default_trig, vars_get, lex):
    """Sentence-level fixes after the phrase rules: multi-value filters, counts, 'them', scopes, duplicates."""
    out = []
    # multi-value trigger filter: the words of the trigger phrase and the 40 characters after it
    if tmatch is not None and trig in ('card_played', 'card_exhausted', 'card_discarded', 'card_drawn', 'card_gained',
                                       'card_created'):
        win = low[tmatch.start():tmatch.end() + 40]
        win = re.split(r',(?! skill| power| and)| gain| deal| draw| add| upgrade| it | is | are ', win)[0]
        fl = _filters_in(win)
        if len(fl) > 1 or (fl and filt == 'any'):
            for _p, c in made:
                c.filters = fl
                c.trig_filter = fl[0] if fl[0] in ('attack', 'skill', 'power', 'status', 'curse', 'shiv', 'strike',
                                                   'defend', 'upgraded', 'enchanted', 'ethereal', 'rare',
                                                   'colorless') else c.trig_filter
    # "a card that gains Block" / "a card that Debuffs an enemy": filters named by what the card does
    if re.search(r'cards? that gains? block', low):
        for _p, c in made:
            c.filters = tuple(dict.fromkeys(tuple(c.filters) + ('block_card',)))
    if re.search(r'cards? that debuffs?', low):
        for _p, c in made:
            c.filters = tuple(dict.fromkeys(tuple(c.filters) + ('debuff_card',)))
    # "Apply 3 Weak and Vulnerable": the second status takes the first one's amount and target
    if lex.power_re is not None:
        names = lex.power_re.pattern[3:-3]
        for mm in re.finditer(r'(' + names + r') and (' + names + r')\b(?! ?\d)', body):
            p1, p2 = lex.power_titles.get(mm.group(1)), lex.power_titles.get(mm.group(2))
            src = next((c for _p, c in made if c.effect == 'apply_power' and c.power == p1), None)
            if src is not None and p2 and not any(c.power == p2 for _p, c in made):
                c2 = Clause(**{f: getattr(src, f) for f in src.__dataclass_fields__})
                c2.power = p2
                made.append((mm.start(2), c2))
        made.sort(key=lambda p: p[0])
    # "obtain 2 Common cards, 2 Uncommon cards, and 1 Rare card": one clause, the summed count
    listed = re.findall(r'(\d+) [a-z]+ cards?\b', low)
    if len(listed) > 1 and re.search(r'(?:obtain|add) \d+ [a-z]+ cards?,', low):
        for _p, c in made:
            if c.effect == 'create_card' and not c.card:
                c.amount = c.amount_upg = sum(int(n) for n in listed)
                c.amount_kind = 'flat'
                break
    # "<a named creature> gains N Block": the holder's ally, not the holder (Rampart)
    if item_kind == 'power':
        nm = re.search(r"(?:^|, )([a-z][a-z' ]+?) gains\b", low)
        if nm and nm.group(1).strip() not in ('this creature', 'it', 'you', 'this enemy'):
            for _p, c in made:
                if c.effect in ('block', 'apply_power', 'heal') and c.scope in ('self', 'none'):
                    c.scope = 'ally'
    seen_create = False
    prev = None
    for pos, c in made:
        e = c.effect
        # one choice / one add per sentence: "Choose 1 of 3 ... to add into your Hand" is one card
        if e == 'create_card' and not c.card:
            if seen_create:
                continue
            seen_create = True
            # "Add an additional Strike and Defend": two cards
            if c.amount == 1 and c.amount_kind == 'flat' and re.search(r'(?:add|obtain) an? (?:additional )?\w+ and \w+ to', low):
                c.amount = c.amount_upg = 2
        # "Transform 3 cards, then Upgrade them" / "Enchant them": same count as the previous clause
        if e in ('upgrade', 'enchant', 'exhaust', 'discard', 'retain', 'cost_change') and prev is not None \
                and re.search(r'\b' + e[:5] + r'\w* them\b', low) and prev.amount_kind != 'none':
            c.amount, c.amount_upg, c.amount_kind = prev.amount, prev.amount_upg, prev.amount_kind
        # "1 of your Strikes and 1 of your Defends"
        if e in ('upgrade', 'transform') and re.search(r'(\d+) of your \w+ and (\d+) of your', low):
            mm = re.search(r'(\d+) of your \w+ and (\d+) of your', low)
            c.amount = c.amount_upg = int(mm.group(1)) + int(mm.group(2))
            c.amount_kind = 'flat'
        # counts of per_count / equal_to amounts (and "for each" frequencies)
        if c.amount_kind in ('per_count', 'equal_to') or c.freq == 'per_count':
            tail = low[max(0, pos - 10):]
            m = re.search(r'(?:for each|for every|equal to|that many)(.*)', tail) or re.search(r'(?:for each|for every|equal to)(.*)', low)
            for seg in ((m.group(0) if m else low), low):
                for rx, cnt in COUNT_RES:
                    if rx.search(seg):
                        c.count_of = cnt
                        break
                if c.count_of != 'none':
                    break
            if c.freq == 'per_count':
                c.freq = 'none'
                if c.amount_kind in ('flat', 'none'):
                    c.amount_kind = 'per_count'
            if c.amount_kind == 'per_count' and c.amount == 0 and c.amount_upg == 0:
                c.amount = c.amount_upg = 1
        # "Enemy loses N Strength" / "Stun the enemy" / "this enemy loses N HP": the target, not the holder
        if c.scope in ('self', 'none') and e in ('apply_power', 'stun', 'lose_hp'):
            before = low[max(0, pos - 20):pos + 12]
            if (re.search(r'\b(?:the )?enemy(?:\'s)? (?:loses|lose)\b|stun the enemy', before)
                    or (re.search(r'\b(?:an|the) enemy\b', low[:pos]) and re.search(r'\b(?:it|they) loses?\b', before))) \
                    and 'all enemies' not in before:
                if item_kind in ('card', 'potion') or re.search(r'\byou attack (?:an|the) enemy\b', low):
                    c.scope = 'one_enemy'           # (v3: "Whenever you attack an enemy, it loses ...": that enemy)
        if e == 'stun' and c.scope == 'none':
            c.scope = 'one_enemy' if re.search(r'stun the enemy|stun (?:an|the target)', low) else 'self'
        # Power cards: standing modifiers are passive
        if item_kind == 'card' and card_type == 'Power' and c.trigger == default_trig and e not in IMMEDIATE:
            c.trigger = 'passive'
        # filters of modifiers / grants: "Shivs gain Retain", "Powers cost 1 less", "the next N Skills"
        if not c.filters and c.trigger in ('passive', 'on_play', 'pickup', 'combat_start') and e in (
                'retain', 'cost_change', 'autoplay', 'damage_mod', 'block_mod', 'hit_all', 'replay', 'afflict',
                'play_restriction', 'select_to_hand', 'upgrade', 'enchant'):
            lead = re.match(r'^(?:the (?:next|first) (?:\{\w+\} |\d+ )?)?((?:\w+ )?(?:attacks?|skills?|powers?|shivs?|strikes?|defends?|cards containing "strike")(?: or (?:attacks?|skills?|powers?))?)\b', low)
            seg = lead.group(1) if lead else ''
            if not seg:
                lm = re.search(r'(?:your next|the next|add \w+ to an?|choose an?|a random|all|only play) (?:\{\w+\} |\d+ )?((?:\w+ )?(?:attacks?|skills?|powers?|shivs?)(?: or (?:attacks?|skills?|powers?))?)\b', low)
                seg = lm.group(1) if lm else ''
            if not seg:
                lm2 = re.search(r'from (\w+) cards|cards containing "?(strike)|play every (\w+)', low)
                seg = next((g for g in lm2.groups() if g), '') if lm2 else ''
            fl = _filters_in(seg.replace('cards containing "strike"', 'strike'))
            if fl:
                c.filters = fl
                if c.trig_filter == 'any':
                    c.trig_filter = fl[0]
            nm = re.search(r'(?:your |the )next (\{\w+\}|\d+) ', low)
            if nm and c.amount_kind == 'none' and e in ('autoplay', 'cost_change'):
                r = _resolve_amount(nm.group(1), vars_get, item_kind)
                if r:
                    c.amount, c.amount_upg, c.amount_kind, c.var = r
        if e == 'autoplay' and c.amount_kind == 'none' and re.search(r'\bplay every\b', low):
            c.amount, c.amount_upg, c.amount_kind = 1, 1, 'all'
        if e == 'autoplay' and c.amount_kind == 'none':
            am = re.search(r'play (?:the top )?(\{\w+\}|\d+) ', low)
            if am:
                r = _resolve_amount(am.group(1), vars_get, item_kind)
                if r:
                    c.amount, c.amount_upg, c.amount_kind, c.var = r
        out.append((pos, c))
        prev = c
    _v3_fields(out, low, trig, item_kind, vars_get, lex)
    rules_v4.sentence_fields(out, low, trig, item_kind, vars_get, lex, _resolve_amount)
    return out


# ------------------------------------------------------------------------------------------------ v3 fields

# effects whose object is a card (or cards): obj_mask names its type / filter
OBJ_EFFECTS = {'create_card', 'select_to_hand', 'upgrade', 'transform', 'enchant', 'exhaust', 'discard', 'retain',
               'autoplay', 'remove_card', 'afflict', 'replay', 'shuffle_into_draw', 'card_reward', 'add_curse',
               'cost_change', 'reward_mod'}
# effects that last (a duration phrase in their sentence applies to them); one-shot effects (damage, block, draw, ...)
DURABLE = {'apply_power', 'cost_change', 'damage_mod', 'block_mod', 'draw_mod', 'energy_mod', 'afflict', 'retain',
           'play_restriction', 'hit_all', 'x_mod', 'power_mod', 'upgrade', 'replay', 'hp_loss_mod', 'retain_block',
           'double', 'unknown'}
ORB_WORDS = {'lightning': 'LIGHTNING_ORB', 'frost': 'FROST_ORB', 'dark': 'DARK_ORB', 'plasma': 'PLASMA_ORB',
             'glass': 'GLASS_ORB'}


def _strip_counts(low: str, keep_triggers: bool = False) -> str:
    """The sentence without its count phrases ("for each card played this turn"), condition phrases ("if you have
    Exhausted a card this turn") and, unless keep_triggers, trigger phrases ("whenever you play a card this turn":
    there "this turn" limits the trigger, a frequency, not a duration)."""
    core = re.sub(r'\bfor (?:each|every)\b[^,.;]*', ' ', low)
    core = re.sub(r'\b(?:if|only if)\b[^,.;]*', ' ', core)
    if not keep_triggers:
        core = re.sub(r'\b(?:whenever|when|the first time|every time|each time)\b[^,.;]*', ' ', core)
    core = re.sub(r"\b(?:cards?|attacks?|skills?|powers?|orbs?|lightning|statuse?s?|a card)\s+(?:already\s+)?"
                  r"(?:played|exhausted|drawn|created|discarded|channeled)\b[^,.;]*?\bthis (?:turn|combat)\b", ' ', core)
    return core


def duration_of(low: str):
    """(DURATIONS member, N) stated by a sentence for its lasting effects; count phrases ("for each card played this
    turn") and condition / trigger phrases ("if you have Exhausted a card this turn") are not durations."""
    core = _strip_counts(low)
    core = re.sub(r',? then [^.;]*', ' ', core)     # "Doubles Block ..., then goes to sleep for 2 turns": another clause
    if re.search(r'until (?:it is |they are )?played', core):
        return 'until_played', 0
    if re.search(r'\b(?:this|that) turn\b|until the end of (?:this|your) turn|until end of turn', core):
        return 'this_turn', 0
    if re.search(r'\bthis combat\b|(?:rest|remainder) of (?:the |this )?combat|until the end of combat', core):
        return 'this_combat', 0
    m = re.search(r'for (?:the next )?(\d+|\{\w+\}) turns', core)
    if m:
        return 'n_turns', (int(m.group(1)) if m.group(1).isdigit() else m.group(1))
    if re.search(r'\bpermanently\b', core):
        return 'permanent', 0
    if re.search(r'\buntil\b(?! your hand is full| you draw)', core):
        return 'until_other', 0
    return 'none', 0


def _v3_fields(made, low, trig, item_kind, vars_get, lex=None):
    """Per-clause v3 columns read from the clause's sentence: object type, orb, enchantment, duration, self-cost."""
    dur, dur_n = duration_of(low)
    if isinstance(dur_n, str):                      # a placeholder ("for the next {Repeat} turns")
        r = _resolve_amount(dur_n, vars_get, item_kind)
        dur_n = int(r[0]) if r and r[2] == 'flat' else 0
    self_cost = item_kind == 'card' and re.match(r"^(?:this card )?costs? ", low)
    for pos, c in made:
        e = c.effect
        if e == 'create_card' and c.card and not c.obj and re.search(r'\bupgraded\b', low[pos:pos + 40]):
            c.obj = ('upgraded',)                  # v3: "Add 3 Upgraded Shivs": the specific card, upgraded
        if e == 'create_card' and not c.enchant:
            for w in re.findall(r"[a-z']+", re.split(r' (?:into|to|on)\b|[.,;]', low[pos:])[0]):
                if w.replace("'", '').upper() in ENCHANT_NAMES:
                    c.enchant = w.replace("'", '').upper()     # v3: "Add 2 Inky Shivs": created enchanted
        if e in OBJ_EFFECTS and not c.obj and not c.card:
            src = low[pos:].replace('up to ', 'upto ')
            if re.match(r'(?:is|are) ', src) or re.match(r'.*\b(?:is|are) $', low[max(0, pos - 4):pos]):
                src = re.split(r'[,.;]', low[:pos])[-1]      # passive voice: the object is the subject before the verb
            seg = re.split(r' (?:into|to|in|on|from|with|then|until|for|that|which|it|they|gains?|are|is)\b|[.;]'
                           r'| and(?! (?:[\w-]+ ){0,3}(?:attacks?|skills?|powers?|defends?|strikes?|common|uncommon|rare)\b)'
                           r'|,(?! (?:and )?(?:\d+ )?(?:attacks?|skills?|powers?|common|uncommon|rare)\b)', src)[0]
            if e == 'cost_change' and re.search(r'\bcosts?\b', seg):
                seg = ''                           # "Powers cost 1 less": the modifier filter (filter_mask) names them
            fl = tuple(f for f in _filters_in(seg) if not (e == 'upgrade' and f == 'upgraded')
                       and not (e == 'enchant' and f == 'enchanted'))
            if re.search(r'\brandom(?! enem)\b', seg):
                fl = fl + ('random',)
            c.obj = fl
            types = [f for f in fl if f in ('attack', 'skill', 'power')]
            if e == 'create_card' and len(types) > 1 and c.amount_kind == 'flat' and c.amount == 1 \
                    and re.search(r'\ban? (?:random )?(?:attack|skill|power), ', seg):
                c.amount = c.amount_upg = len(types)  # v3: "Add a random Attack, Skill, and Power": one of each
        if e == 'upgrade' and re.search(r'upgrade your starting hand|\bhand you draw\b[^.]*\bis upgraded', low):
            c.amount, c.amount_upg, c.amount_kind, c.pile = 1, 1, 'all', 'hand'   # v3: every card of that hand
        if e == 'add_curse' and not c.card and lex is not None and lex.card_re is not None:
            cm = lex.card_re.search(low[pos:pos + 40])               # v3: "receive Greed": the named curse
            if cm and lex.card_titles.get(cm.group(1)):
                c.card = lex.card_titles[cm.group(1)]
        if e == 'create_card' and re.search(r'packs? of cards', low[pos:pos + 60]):
            c.amount, c.amount_upg, c.amount_kind, c.unknown = 0, 0, 'none', 1   # v3: a pack is several cards, how many
        if e in ('damage_mod', 'block_mod') and not c.orb:                     # the text does not say
            om = re.match(r'(lightning|frost|dark|plasma|glass)\b', low)
            if om:
                c.orb = ORB_WORDS[om.group(1)]       # v3: "Lightning deals 1 additional damage"
        if e in OBJ_EFFECTS and e != 'create_card' and c.pile == 'none':
            pm = re.search(r'(?:in|from|on top of|of) your (hand|draw pile|discard pile|deck|exhaust pile)', low[pos:pos + 90])
            if not pm and len(re.findall(r'(?:in|from|on top of|of) your (?:hand|draw pile|discard pile|deck|exhaust pile)', low)) == 1:
                pm = re.search(r'(?:in|from|on top of|of) your (hand|draw pile|discard pile|deck|exhaust pile)', low)
            if pm:                                 # v3: the pile the object cards come from ("in your Draw Pile")
                c.pile = {'hand': 'hand', 'draw pile': 'draw', 'discard pile': 'discard', 'deck': 'deck',
                          'exhaust pile': 'exhaust'}[pm.group(1)]
        if e in ('channel_orb', 'evoke_orb') and not c.orb:
            om = re.match(r"\s*\w+\s*(?:(?:\{\w+\}|\d+|an?|one|x\+1|x) )?(random )?(lightning|frost|dark|plasma|glass|orbs?)?", low[pos:])
            if om and om.group(2) in ORB_WORDS:
                c.orb = ORB_WORDS[om.group(2)]
            elif om and om.group(1):
                c.obj = tuple(dict.fromkeys(tuple(c.obj) + ('random',)))
            rm = re.search(r'(\{\w+\}|\d+) times', low[pos:])
            if rm and not c.repeat:
                r = _resolve_amount(rm.group(1), vars_get, item_kind)
                if r and r[2] == 'flat' and r[0]:
                    c.repeat, c.repeat_upg = int(r[0]), int(r[1])
        if c.cond == 'orb' and not c.orb:
            om = re.search(r'\b(lightning|frost|dark|plasma|glass)\b', low)
            c.orb = ORB_WORDS[om.group(1)] if om else '?'
        if e == 'enchant' and not c.enchant:
            em = re.search(r"\bwith ([a-z][a-z' ]*?)(?: \{\w+\}| \d+)?(?:[.,]|$| and )", low[pos:])
            if em:
                name = em.group(1).replace("'", '').strip().upper().replace(' ', '_')
                c.enchant = name if name in ENCHANT_NAMES else '?'
        if e in ('cost_change', 'damage_mod', 'block_mod') and re.search(
                r"this card's|\bits (?:cost|damage|block)\b|this card costs|(?:cost|damage|block) of this card", low):
            c.scope = 'this_card'
        if e == 'select_to_hand' and re.search(r'\breturn this(?: card)? to your hand', low):
            c.scope = 'this_card'                  # v3: "return this to your Hand" (Bolas)
        if e in ('damage_mod', 'block_mod', 'cost_change') and not c.card and lex is not None and lex.card_re is not None:
            am = re.search(r'\ball (.+?) cards\b', low)  # v3: "Increase the damage of ALL Maul cards": that card id
            cm = lex.card_re.fullmatch(am.group(1)) if am else None
            if cm and lex.card_titles.get(cm.group(1)):
                c.card = lex.card_titles[cm.group(1)]
        if e in ('damage', 'apply_power') and not c.repeat:
            rm = re.search(r'(\{\w+\}|\d+) times\b', low[pos:])
            if rm and not re.search(r'\bfor each|\bthe next|\bfirst', low[pos:rm.start() + pos]):
                r = _resolve_amount(rm.group(1), vars_get, item_kind)
                if r and r[2] == 'flat' and r[0] > 1:
                    c.repeat, c.repeat_upg = int(r[0]), int(r[1])     # v3: "Apply 3 Poison to a random enemy 3/4 times"
        if e == 'cost_change' and self_cost:
            c.scope, c.trigger = 'this_card', 'passive'   # "Costs 1 less energy for each ...": a property of the card in hand
        sm = re.search(r'\b(?:increase|reduce|lower|set)\b[^.;]*?\bto (\{\w+\}|\d+)(?![\d%])', low) \
            or re.search(r'only loses? (\{\w+\}|\d+) hp instead', low)
        if e in ('damage_mod', 'hp_loss_mod', 'cost_change') and sm:
            r = _resolve_amount(sm.group(1), vars_get, item_kind)
            if r and r[2] == 'flat':               # v3: the value becomes N, it does not change by N (The Boot)
                c.amount, c.amount_upg, c.amount_kind = r[0], r[1], 'set_to'
        if dur != 'none' and e in DURABLE and c.duration == 'none':
            c.duration, c.duration_n = dur, dur_n
            if c.freq == 'this_turn' and dur == 'this_turn':
                pass                                  # v2 already said it as a frequency; both kept (append-only)


ENCHANT_NAMES = set(ENCHANT_IDS[2:])


def _scope(low, pos, verb, item_kind, target_type):
    after = low[pos:pos + 120]
    before = low[max(0, pos - 40):pos]
    if re.match(r'[^.]*?\bto (?:yourself|itself|this creature)\b', after):
        return 'self'
    # v3: the scope words of a later clause ("gain 2 Strength and ALL enemies gain 1 Strength") are not this one's
    after = re.split(r'\band (?:you |all enemies |enemies |the enemy |it )?(?:gains?|loses?)\b|[.;]', after[1:])[0]
    if verb.startswith(('gain', 'lose', 'have', 'has')):
        before = re.split(r',|\band\b|[.;]', before)[-1]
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
