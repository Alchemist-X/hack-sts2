"""Code view: clauses read from a sim definition (overridden hooks -> trigger, issued commands -> effect)."""
from __future__ import annotations

import re

from csharp_scan import CodeBase, ClassDef, match_close, split_args
from descriptor import Clause

# ------------------------------------------------------------------------------------------------ dynamic vars

VAR_DEFAULT = {
    'DamageVar': 'Damage', 'BlockVar': 'Block', 'CardsVar': 'Cards', 'EnergyVar': 'Energy', 'HealVar': 'Heal',
    'MaxHpVar': 'MaxHp', 'GoldVar': 'Gold', 'HpLossVar': 'HpLoss', 'StarsVar': 'Stars', 'SummonVar': 'Summon',
    'RepeatVar': 'Repeat', 'ForgeVar': 'Forge', 'OstyDamageVar': 'OstyDamage', 'ExtraDamageVar': 'ExtraDamage',
    'CalculationBaseVar': 'CalculationBase', 'CalculationExtraVar': 'CalculationExtra',
    'CalculatedDamageVar': 'CalculatedDamage', 'CalculatedBlockVar': 'CalculatedBlock', 'IfUpgradedVar': 'IfUpgraded',
}
ACCESSOR = {'Dexterity': 'DexterityPower', 'Doom': 'DoomPower', 'Poison': 'PoisonPower', 'Strength': 'StrengthPower',
            'Vulnerable': 'VulnerablePower', 'Weak': 'WeakPower'}
VAR_NEW_RE = re.compile(r'new\s+(\w+Var)(?:<(\w+)>)?\s*\(')


class VarTable:
    def __init__(self):
        self.base: dict[str, float] = {}
        self.upg: dict[str, float] = {}
        self.order: list[str] = []

    def add(self, name, value):
        if name not in self.base:
            self.order.append(name)
        self.base[name] = value
        self.upg.setdefault(name, value)

    def get(self, name):
        if name in self.base:
            return self.base[name], self.upg.get(name, self.base[name])
        return None


def _section(text: str, marker_re: str) -> str:
    m = re.search(marker_re, text)
    if not m:
        return ''
    i = m.end()
    rest = text[i:]
    m2 = re.match(r'\s*(=>|\{)', rest)
    if not m2:
        return ''
    if m2.group(1) == '=>':
        # expression body: up to the ';' that closes the expression (braces balanced)
        depth, j = 0, i + m2.end()
        while j < len(text):
            c = text[j]
            if c in '({[':
                depth += 1
            elif c in ')}]':
                depth -= 1
            elif c == ';' and depth <= 0:
                break
            j += 1
        return text[i + m2.end():j]
    start = i + m2.start(1)
    end = match_close(text, start)
    return text[start:end + 1]


def read_vars(cb: CodeBase, cd: ClassDef) -> VarTable:
    vt = VarTable()
    for c in reversed(cb.chain(cd)):
        sec = _section(c.text, r'\bCanonicalVars\b')
        for m in VAR_NEW_RE.finditer(sec):
            cls, gen = m.group(1), m.group(2)
            close = match_close(sec, m.end() - 1, '(', ')')
            args = split_args(sec[m.end():close])
            name, val = None, None
            if cls == 'PowerVar':
                if len(args) >= 2 and isinstance(cb.const(cd, args[0]), str):
                    name, val = cb.const(cd, args[0]), cb.const(cd, args[1])
                else:
                    name, val = gen, cb.const(cd, args[0]) if args else None
            elif cls in ('DynamicVar', 'IntVar', 'BoolVar', 'StringVar') or (args and isinstance(cb.const(cd, args[0]), str)):
                if args:
                    name = cb.const(cd, args[0])
                    val = cb.const(cd, args[1]) if len(args) > 1 else 0
            else:
                name = VAR_DEFAULT.get(cls, cls[:-3])
                val = cb.const(cd, args[0]) if args else 0
            if isinstance(name, str):
                if not isinstance(val, (int, float)) and len(args) > 1 and re.match(r'^[A-Z]\w*$', args[1].strip()):
                    # a property backed by an initialised field: `private int _combatsLeft = 1;`
                    prop = args[1].strip()
                    fm = re.search(r'\b_' + prop[0].lower() + prop[1:] + r'\s*=\s*(-?\d+(?:\.\d+)?)m?\s*;', cd.text)
                    if fm:
                        val = float(fm.group(1)) if '.' in fm.group(1) else int(fm.group(1))
                if not isinstance(val, (int, float)):
                    val = 0
                vt.add(name, val)
    up = cd_methods_body(cb, cd, 'OnUpgrade')
    upg_lines = up
    for m in re.finditer(r'Vars(?:\.(\w+)|\[([^\]]+)\])\.UpgradeValueBy\(([^)]*)\)', up):
        name = var_name(cb, cd, m.group(1), m.group(2))
        delta = cb.const(cd, m.group(3).strip())
        if name in vt.base and isinstance(delta, (int, float)):
            vt.upg[name] = vt.base[name] + delta
    for m in re.finditer(r'Vars(?:\.(\w+)|\[([^\]]+)\])\.(?:BaseValue|SetBaseValue)\s*(?:=|\()\s*([^;)]*)', up):
        name = var_name(cb, cd, m.group(1), m.group(2))
        v = cb.const(cd, m.group(3).strip())
        if name in vt.base and isinstance(v, (int, float)):
            vt.upg[name] = v
    # a calculated amount ({CalculatedDamage}, {CalculatedBlock}) is shown as its base before the multiplier applies
    if 'CalculationBase' in vt.base:
        for n in list(vt.base):
            if n.startswith('Calculated') and not vt.base[n]:
                vt.base[n], vt.upg[n] = vt.base['CalculationBase'], vt.upg['CalculationBase']
    return vt


def var_name(cb, cd, accessor, index):
    if accessor:
        return ACCESSOR.get(accessor, accessor)
    v = cb.const(cd, index.strip())
    return v if isinstance(v, str) else index.strip().strip('"')


def cd_methods_body(cb, cd, name):
    ms = cb.all_methods(cd).get(name, [])
    return '\n'.join(m.body for m in ms)


# ------------------------------------------------------------------------------------------------ hooks

SKIP_HOOKS = {
    'OnUpgrade', 'WriteCanonical', 'WriteExtraCanonical', 'CopyMutableReferenceState', 'DeepClone', 'CloneFor',
    'CreateExtraState', 'CreateListener', 'IsAllowed', 'IsAllowedAtNeow', 'GetScaledAmountForMultiplayer',
    'ShouldPowerBeRemovedAfterOwnerDeath', 'ShouldCreatureBeRemovedFromCombatAfterDeath', 'ShouldPowerBeRemovedOnDeath',
    'GetTargetType', 'GetCardType', 'GetGainsBlock', 'AfterCloned', 'AfterCreated', 'AfterRemoved', 'ModifyExtraRestSiteHealText',
    'AfterDowngraded', 'GetResultLocationForCardPlay', 'ShouldFlush', 'AfterFlush', 'AfterModifyingBlockAmount',
    'AfterModifyingCardPlayCount', 'AfterModifyingCardPlayResultLocation', 'AfterModifyingCardRewardOptions',
    'AfterModifyingHandDraw', 'AfterModifyingHpLostAfterOsty', 'AfterModifyingOrbPassiveTriggerCount',
    'AfterModifyingPowerAmountGiven', 'AfterModifyingPowerAmountReceived', 'AfterModifyingRewards',
    'ShouldOwnerDeathTriggerFatal', 'AfterTakingExtraTurn', 'AfterPreventingBlockClear', 'AfterPreventingDeath',
}

HOOK_TRIGGER = {
    'OnPlay': 'on_play', 'OnUse': 'on_play',
    'AfterSideTurnStart': 'turn_start', 'BeforeSideTurnStart': 'turn_start', 'AfterPlayerTurnStart': 'turn_start',
    'AfterPlayerTurnStartLate': 'turn_start', 'AfterEnergyReset': 'turn_start', 'AfterEnergyResetLate': 'turn_start',
    'BeforeHandDraw': 'turn_start', 'AfterSideTurnStartLate': 'turn_start',
    'AfterAutoPrePlayPhaseEntered': 'turn_start', 'AfterAutoPrePlayPhaseEnteredEarly': 'turn_start',
    'AfterAutoPrePlayPhaseEnteredLate': 'turn_start', 'AfterAutoPostPlayPhaseEntered': 'turn_end',
    'BeforeCombatStart': 'combat_start', 'BeforeCombatStartLate': 'combat_start',
    'AfterSideTurnEnd': 'turn_end', 'BeforeSideTurnEnd': 'turn_end', 'BeforeSideTurnEndEarly': 'turn_end',
    'BeforeSideTurnEndVeryEarly': 'turn_end', 'AfterSideTurnEndLate': 'turn_end', 'OnTurnEndInHand': 'turn_end_in_hand',
    'AfterCombatEnd': 'combat_end', 'AfterCombatVictory': 'combat_end', 'AfterCombatVictoryEarly': 'combat_end',
    'AfterCardPlayed': 'card_played', 'AfterCardPlayedLate': 'card_played', 'BeforeCardPlayed': 'card_played',
    'ModifyCardPlayCount': 'card_played', 'ModifyCardPlayResultLocation': 'card_played',
    'AfterCardDrawn': 'card_drawn', 'AfterCardDrawnEarly': 'card_drawn', 'AfterCardDiscarded': 'card_discarded',
    'AfterCardExhausted': 'card_exhausted', 'AfterShuffle': 'shuffle',
    'AfterDamageReceived': 'attacked', 'BeforeDamageReceived': 'attacked', 'AfterCurrentHpChanged': 'hp_lost',
    'AfterDamageGiven': 'attack_dealt', 'AfterAttack': 'attack_dealt', 'BeforeAttack': 'attack_dealt',
    'AfterDeath': 'enemy_killed', 'BeforeDeath': 'death_self', 'AfterDiedToDoom': 'enemy_killed',
    'AfterObtained': 'pickup', 'AfterPotionUsed': 'potion_used', 'BeforePotionUsed': 'potion_used',
    'AfterPotionProcured': 'potion_used', 'AfterPotionDiscarded': 'potion_used',
    'AfterRestSiteHeal': 'rest_site', 'TryModifyRestSiteOptions': 'rest_site', 'ModifyRestSiteHealAmount': 'rest_site',
    'TryModifyRestSiteHealRewards': 'rest_site', 'ShouldDisableRemainingRestSiteOptions': 'rest_site',
    'ModifyMerchantPrice': 'shop', 'ModifyMerchantCardCreationResults': 'shop', 'ShouldRefillMerchantEntry': 'shop',
    'AfterItemPurchased': 'shop',
    'TryModifyRewards': 'rewards', 'TryModifyRewardsLate': 'rewards', 'TryModifyCardRewardOptions': 'rewards',
    'TryModifyCardRewardOptionsLate': 'rewards', 'ModifyCardRewardCreationOptions': 'rewards',
    'ShouldForcePotionReward': 'rewards', 'TryModifyCardRewardAlternatives': 'rewards',
    'BeforeCombatRewardOffered': 'rewards', 'ShouldGenerateTreasure': 'rewards',
    'ModifyUnknownMapPointRoomTypes': 'map', 'ModifyGeneratedMap': 'map', 'ModifyGeneratedMapLate': 'map',
    'ShouldAllowFreeTravel': 'map', 'AfterMapGenerated': 'map', 'ModifyNextEvent': 'map',
    'AfterRoomEntered': 'room_entered', 'BeforeRoomEntered': 'room_entered',
    'TryModifyCardBeingAddedToDeck': 'card_gained', 'AfterCardChangedPiles': 'card_gained', 'BeforeCardRemoved': 'card_gained',
    'AfterGoldGained': 'gold_gained', 'ModifyGoldGained': 'gold_gained',
    'AfterPowerAmountChanged': 'power_applied', 'AfterApplied': 'on_play', 'BeforeApplied': 'on_play',
    'TryModifyPowerAmountReceived': 'power_applied', 'ModifyPowerAmountGivenAdditive': 'power_applied',
    'ModifyPowerAmountGivenMultiplicative': 'power_applied', 'BeforePowerAmountChanged': 'power_applied',
    'AfterBlockGained': 'block_event', 'AfterBlockBroken': 'block_event', 'AfterBlockCleared': 'block_event',
    'AfterStarsSpent': 'resource_spent', 'AfterEnergySpent': 'resource_spent', 'AfterStarsGained': 'resource_spent',
    'AfterOrbChanneled': 'orb_event', 'AfterOrbEvoked': 'orb_event',
    'AfterHandEmptied': 'hand_empty', 'ShouldDie': 'would_die', 'ShouldDieLate': 'would_die',
    'AfterCardEnteredCombat': 'card_created', 'AfterCardGeneratedForCombat': 'card_created',
    'AfterCreatureAddedToCombat': 'combat_start',
}

# hooks that are effects by themselves (return-value modifiers): effect, default scope
HOOK_EFFECT = {
    'ModifyMaxEnergy': ('energy_mod', 'self'), 'ModifyHandDraw': ('draw_mod', 'self'),
    'ModifyDamageAdditive': ('damage_mod', 'none'), 'ModifyDamageMultiplicative': ('damage_mod', 'none'),
    'ModifyDamageCap': ('hp_loss_mod', 'self'), 'ModifyUnblockedDamageTarget': ('damage_mod', 'none'),
    'ModifyBlockAdditive': ('block_mod', 'self'), 'ModifyBlockMultiplicative': ('block_mod', 'self'),
    'TryModifyEnergyCostInCombat': ('cost_change', 'cards'), 'TryModifyEnergyCostInCombatLate': ('cost_change', 'cards'),
    'TryModifyStarCost': ('cost_change', 'cards'), 'ModifyMerchantPrice': ('price_mod', 'none'),
    'ModifyRestSiteHealAmount': ('heal', 'self'), 'ModifyGoldGained': ('gold_mod', 'self'),
    'ShouldClearBlock': ('retain_block', 'self'), 'ModifyXValue': ('x_mod', 'cards'),
    'ModifyHpLostAfterOsty': ('hp_loss_mod', 'self'), 'ModifyHpLostAfterOstyLate': ('hp_loss_mod', 'self'),
    'ModifyHpLostBeforeOstyLate': ('hp_loss_mod', 'self'), 'ShouldTakeExtraTurn': ('extra_turn', 'self'),
    'ShouldPlayerResetEnergy': ('energy_mod', 'self'), 'ShouldDraw': ('play_restriction', 'self'),
    'ShouldPlay': ('play_restriction', 'cards'), 'ShouldAllowHitting': ('other', 'self'),
    'TryModifyRestSiteOptions': ('rest_mod', 'none'), 'ShouldDisableRemainingRestSiteOptions': ('rest_mod', 'none'),
    'TryModifyRestSiteHealRewards': ('rest_mod', 'none'),
    'TryModifyCardRewardOptions': ('reward_mod', 'none'), 'TryModifyCardRewardOptionsLate': ('reward_mod', 'none'),
    'ModifyCardRewardCreationOptions': ('reward_mod', 'none'), 'TryModifyRewards': ('reward_mod', 'none'),
    'TryModifyRewardsLate': ('reward_mod', 'none'), 'ShouldForcePotionReward': ('reward_mod', 'none'),
    'TryModifyCardRewardAlternatives': ('reward_mod', 'none'), 'ShouldGenerateTreasure': ('reward_mod', 'none'),
    'ModifyMerchantCardCreationResults': ('price_mod', 'none'), 'ShouldRefillMerchantEntry': ('price_mod', 'none'),
    'ModifyUnknownMapPointRoomTypes': ('map_mod', 'none'), 'ModifyGeneratedMap': ('map_mod', 'none'),
    'ModifyGeneratedMapLate': ('map_mod', 'none'), 'ShouldAllowFreeTravel': ('map_mod', 'none'),
    'ModifyNextEvent': ('map_mod', 'none'),
    'ModifyCardPlayCount': ('replay', 'cards'), 'ModifyCardPlayResultLocation': ('other', 'cards'),
    'ShouldDie': ('prevent_death', 'self'), 'ShouldDieLate': ('prevent_death', 'self'),
    'TryModifyPowerAmountReceived': ('power_mod', 'self'), 'ModifyPowerAmountGivenAdditive': ('power_mod', 'none'),
    'ModifyPowerAmountGivenMultiplicative': ('power_mod', 'none'), 'ModifyOrbValue': ('other', 'self'),
    'ModifyOrbPassiveTriggerCounts': ('other', 'self'), 'TryModifyKeywordsInCombat': ('other', 'cards'),
    'ShouldStopCombatFromEnding': ('other', 'self'), 'ShouldProcurePotion': ('other', 'self'),
    'ShouldPlayerResetEnergy_': ('energy_mod', 'self'),
}
PASSIVE_HOOKS = {h for h, (e, _s) in HOOK_EFFECT.items()} - {'ModifyRestSiteHealAmount'}

CMD_EFFECT = {
    ('PowerCmd', 'Apply'): 'apply_power', ('PowerCmd', 'ModifyAmount'): 'power_mod',
    ('DamageCmd', 'Attack'): 'damage', ('CreatureCmd', 'Damage'): 'damage', ('CreatureCmd', 'GainBlock'): 'block',
    ('CreatureCmd', 'Heal'): 'heal', ('CreatureCmd', 'GainMaxHp'): 'max_hp', ('CreatureCmd', 'LoseMaxHp'): 'lose_max_hp',
    ('CreatureCmd', 'Stun'): 'stun', ('CreatureCmd', 'StunWithMove'): 'stun', ('CreatureCmd', 'Kill'): 'kill',
    ('CreatureCmd', 'SetCurrentHp'): 'heal', ('CreatureCmd', 'LoseBlock'): 'other',
    ('CardPileCmd', 'Draw'): 'draw', ('CardPileCmd', 'DrawCards'): 'draw',
    ('CardPileCmd', 'Add'): 'create_card', ('CardPileCmd', 'AddGeneratedCardToCombat'): 'create_card',
    ('CardPileCmd', 'AddGeneratedCardsToCombat'): 'create_card', ('CardPileCmd', 'AddToCombatAndPreview'): 'create_card',
    ('CardPileCmd', 'AddCurseToDeck'): 'add_curse', ('CardPileCmd', 'RemoveFromDeck'): 'remove_card',
    ('CardPileCmd', 'Shuffle'): 'shuffle_into_draw', ('CardPileCmd', 'AutoPlayFromDrawPile'): 'autoplay',
    ('CardPileCmd', 'Exhaust'): 'exhaust', ('CardPileCmd', 'Discard'): 'discard',
    ('CardCmd', 'Upgrade'): 'upgrade', ('CardCmd', 'Transform'): 'transform', ('CardCmd', 'TransformTo'): 'transform',
    ('CardCmd', 'TransformToRandom'): 'transform', ('CardCmd', 'TransformDeckCardTo'): 'transform',
    ('CardCmd', 'Enchant'): 'enchant', ('CardCmd', 'Afflict'): 'afflict', ('CardCmd', 'AfflictAndPreview'): 'afflict',
    ('CardCmd', 'Exhaust'): 'exhaust', ('CardCmd', 'Discard'): 'discard', ('CardCmd', 'DiscardAndDraw'): 'discard',
    ('CardCmd', 'AutoPlay'): 'autoplay', ('CardCmd', 'ApplySingleTurnRetain'): 'retain',
    ('CardCmd', 'ApplyKeyword'): 'other', ('CardCmd', 'Downgrade'): 'other',
    ('PlayerCmd', 'GainEnergy'): 'energy', ('EnergyCmd', 'GainEnergy'): 'energy', ('PlayerCmd', 'GainStars'): 'stars',
    ('PlayerCmd', 'GainGold'): 'gold', ('PlayerCmd', 'LoseGold'): 'lose_gold', ('PlayerCmd', 'LoseEnergy'): 'lose_energy',
    ('PlayerCmd', 'GainMaxPotionCount'): 'potion_slot', ('PlayerCmd', 'EndTurn'): 'end_turn',
    ('PlayerCmd', 'AddPet'): 'summon',
    ('OrbCmd', 'Channel'): 'channel_orb', ('OrbCmd', 'EvokeNext'): 'evoke_orb', ('OrbCmd', 'EvokeLast'): 'evoke_orb',
    ('OrbCmd', 'AddSlots'): 'orb_slot', ('OrbCmd', 'RemoveSlots'): 'orb_slot', ('OrbCmd', 'Passive'): 'other',
    ('OstyCmd', 'Summon'): 'summon', ('ForgeCmd', 'Forge'): 'forge',
    ('PotionCmd', 'TryToProcure'): 'gain_potion', ('RelicCmd', 'Obtain'): 'gain_relic', ('RelicCmd', 'Replace'): 'other',
    ('RewardsCmd', 'OfferCustom'): 'card_reward', ('CreatureCmd', 'Escape'): 'other',
}
# the arg index (after cs) of the creature target and of the amount, per command
CMD_ARGS = {
    ('PowerCmd', 'Apply'): (1, 2), ('CreatureCmd', 'Damage'): (1, 2), ('CreatureCmd', 'GainBlock'): (1, 2),
    ('CreatureCmd', 'Heal'): (1, 2), ('CreatureCmd', 'GainMaxHp'): (1, 2), ('CreatureCmd', 'LoseMaxHp'): (1, 2),
    ('CardPileCmd', 'Draw'): (2, 1), ('CardPileCmd', 'DrawCards'): (2, 1), ('PlayerCmd', 'GainEnergy'): (2, 1),
    ('EnergyCmd', 'GainEnergy'): (2, 1), ('PlayerCmd', 'GainStars'): (2, 1), ('PlayerCmd', 'GainGold'): (2, 1),
    ('PlayerCmd', 'LoseGold'): (2, 1), ('PlayerCmd', 'LoseEnergy'): (2, 1), ('DamageCmd', 'Attack'): (None, 1),
    ('OstyCmd', 'Summon'): (None, 2), ('ForgeCmd', 'Forge'): (None, 1), ('OrbCmd', 'AddSlots'): (None, 2),
}
CMD_RE = re.compile(r'\b(\w+Cmd)\.(\w+)(?:<([\w.]+)>)?\s*\(')
PILE_RE = re.compile(r'PileType\.(\w+)')
PILE_MAP = {'Hand': 'hand', 'Draw': 'draw', 'Discard': 'discard', 'Deck': 'deck', 'Exhaust': 'exhaust'}
CARDTYPE_RE = re.compile(r'(?:Type|CardType)\s*(==|!=)\s*CardType\.(\w+)')


def expand_body(cb: CodeBase, cd: ClassDef, body: str, methods: dict, depth: int = 0) -> str:
    """Inline the class's own non-hook helper methods called from body (2 levels)."""
    if depth >= 2:
        return body
    out = body
    for name, ms in methods.items():
        if any(m.is_override for m in ms) or name == cd.name:
            continue
        if re.search(r'(?<![\w.])' + re.escape(name) + r'\s*\(', body):
            for m in ms:
                out += '\n/*inl ' + name + '*/\n' + expand_body(cb, cd, m.body, methods, depth + 1)
    return out


def classify_target(expr: str, body: str, item_kind: str, target_type: str) -> str:
    e = expr.strip()
    if not e:
        return 'none'
    low = e.lower()
    if 'opponent' in low and 'random' in low:
        return 'random_enemy'
    # identifier assigned from a random pick / iterated over a list of enemies
    ident = re.match(r'^(\w+)(\[\w+\])?$', e)
    if ident:
        name = ident.group(1)
        if ident.group(2):
            src = name
            if re.search(r'GetHittableEnemies\(\s*' + re.escape(src) + r'\b|' + re.escape(src) + r'\s*=\s*[^;]*(Monsters|Enemies|Opponents|Hittable)', body, re.I) \
                    or re.search(r'(hittable|enemies|monsters|opponents)', src, re.I):
                return 'all_enemies'
        asg = re.search(r'\b' + re.escape(name) + r'\s*=\s*([^;]+);', body)
        if asg:
            rhs = asg.group(1)
            if 'NextItem' in rhs or 'Random' in rhs:
                return 'random_enemy' if not re.search(r'card', rhs, re.I) else 'cards'
            if re.search(r'\bOwner\b|Player\b|owner\b', rhs):
                return 'self'
        # v3: a list filled from the opponents (Brimstone: `targets.Add(opponents[i])`, opponents = GetOpponentsOf)
        add = re.search(re.escape(name) + r'\.Add\(\s*(\w+)', body)
        if add and re.search(r'\b' + re.escape(add.group(1)) + r'\s*=\s*[^;]*(?:Opponents|Enemies|Hittable)', body):
            return 'all_enemies'
        fe = re.search(r'foreach\s*\(\s*(?:var|\w+)\s+' + re.escape(name) + r'\s+in\s+([^)]+)\)', body)
        if fe:
            src = fe.group(1)
            if re.search(r'(hittable|enemies|monsters|opponents)', src, re.I):
                return 'all_enemies'
            if re.search(r'(creatures|allies|players)', src, re.I):
                return 'everyone'
    if re.search(r'\b(target|Target)\b', e):
        if item_kind == 'card' and target_type in ('AllEnemies',):
            return 'all_enemies'
        if item_kind in ('card', 'potion'):
            return 'one_enemy' if target_type in ('AnyEnemy', '') else ('self' if target_type in ('Self', 'AnyPlayer') else 'ally')
        return 'one_enemy'
    if re.search(r'(dealer|attacker|source|applier)', e, re.I) and item_kind in ('power', 'relic'):
        return 'attacker'
    if re.search(r'\bOwner\b|\bowner\b|Player|player|Creature\b|\bme\b|\bself\b', e):
        return 'self'
    if re.search(r'(hittable|enemies|monsters|opponents)', e, re.I):
        return 'all_enemies'
    return 'none'


def amount_of(cb, cd, expr: str, vt: VarTable, item_kind: str):
    """(base, upgraded, kind, var) for an amount expression."""
    e = (expr or '').strip()
    if not e:
        return 0, 0, 'none', ''
    m = re.search(r'Vars(?:\.(\w+)|\[([^\]]+)\])', e)
    if m and m.group(1) not in ('Damage',) or (m and m.group(1) == 'Damage'):
        name = var_name(cb, cd, m.group(1), m.group(2)) if m else ''
        got = vt.get(name)
        if got:
            sign = -1 if re.match(r'^\s*-', e) else 1
            kind = 'percent' if 'Percent' in name or '/ 100' in e else 'flat'
            return sign * got[0], sign * got[1], kind, name
        return 0, 0, 'flat', name
    if re.search(r'\bAmount\b', e) and item_kind == 'power':
        s = -1 if re.match(r'^\s*-', e) or re.search(r'-\s*Sign\s*\*', e) else 1
        return s, s, 'per_stack', 'Amount'
    v = cb.const(cd, e.lstrip('(').rstrip(')'))
    if isinstance(v, (int, float)):
        return v, v, 'flat', ''
    if re.search(r'XValue|xValue|ResolveEnergyXValue', e):
        return 1, 1, 'x_cost', ''
    return 0, 0, 'per_count', ''


def _unblockable(cd, amt: str, args: str) -> bool:
    """Is a self-damage call HP loss (Unblockable props, or an HpLoss var)?"""
    if 'Unblockable' in args or 'HpLoss' in amt:
        return True
    for ident in re.findall(r'\b([A-Z]\w*Props?)\b', args):
        if re.search(r'\b' + ident + r'\s*=\s*[^;]*Unblockable', cd.text):
            return True
    vm = re.search(r'Vars\.(\w+)', amt)
    if vm:
        decl = re.search(r'new\s+' + vm.group(1) + r'Var\s*\(([^;]*?)\)\s*[,}\n]', cd.text)
        if decl and 'Unblockable' in decl.group(1):
            return True
    return False


def enclosing_loop_count(body: str, pos: int, cb, cd, vt):
    """If the call at pos sits inside `for (...; i < EXPR; ...) { }`, the var / value EXPR names."""
    best = None
    for m in re.finditer(r'\bfor\s*\(\s*int\s+\w+\s*=\s*0\s*;\s*\w+\s*<\s*([^;]+);[^)]*\)', body):
        bstart = body.find('{', m.end())
        if bstart < 0:
            continue
        if body[m.end():bstart].strip():
            # single-statement loop body
            end = body.find(';', m.end())
            if m.end() <= pos <= end:
                best = m.group(1)
            continue
        bend = match_close(body, bstart)
        if bstart < pos < bend:
            best = m.group(1)
    if best is None:
        return None
    if re.search(r'\.Count\b', best) and not re.search(r'Vars', best):
        return None
    return amount_of(cb, cd, best, vt, 'card')


def power_of_apply(cb, cd, generic, args):
    if generic:
        g = generic.split('.')[-1]
        pid = cb.global_consts.get(f'{g}.PowerId')
        if isinstance(pid, str):
            return pid, 0
        return _guess_power_id(g), 0
    if args:
        v = cb.const(cd, args[0])
        if isinstance(v, str) and v.endswith('_POWER'):
            return v, 1
        m = re.search(r'PowerRegistry\.Create\(\s*([^)]+)\)', args[0]) or re.search(r'Create<(\w+)>', args[0])
        if m:
            v = cb.const(cd, m.group(1))
            if isinstance(v, str):
                return v, 1
            pid = cb.global_consts.get(f'{m.group(1)}.PowerId')
            if isinstance(pid, str):
                return pid, 1
        return '', 1
    return '', 0


def _guess_power_id(cls):
    return re.sub(r'(?<!^)(?=[A-Z])', '_', cls).upper()


def code_clauses(cb: CodeBase, cd: ClassDef, item_kind: str, vt: VarTable, target_type: str = '') -> tuple[list[Clause], set]:
    methods = cb.all_methods(cd)
    clauses: list[Clause] = []
    hooks_seen = set()
    for hname, ms in methods.items():
        if hname in SKIP_HOOKS or not any(m.is_override for m in ms):
            continue
        if hname not in HOOK_TRIGGER and hname not in HOOK_EFFECT:
            continue
        hooks_seen.add(hname)
        body = '\n'.join(m.body for m in ms if m.is_override)
        body = expand_body(cb, cd, body, methods)
        trig = HOOK_TRIGGER.get(hname, 'passive')
        if hname in PASSIVE_HOOKS and hname not in ('ModifyCardPlayCount',):
            trig = HOOK_TRIGGER.get(hname, 'passive') if HOOK_TRIGGER.get(hname) in ('shop', 'rewards', 'map', 'rest_site', 'gold_gained', 'would_die') else 'passive'
        trig, trig_n, cond = refine_trigger(hname, trig, body, item_kind)
        own_change = item_kind == 'power' and hname == 'AfterPowerAmountChanged' and re.search(
            r'ReferenceEquals\(\s*power\s*,\s*this\s*\)', body)
        if item_kind == 'power' and (hname in ('AfterApplied', 'BeforeApplied') or own_change):
            # the power's own application (or its own amount change): the holder gains / loses the stat now
            trig = 'on_play' if CMD_RE.search(body) else 'passive'
        filt = card_filter(body) if trig in ('card_played', 'card_exhausted', 'card_discarded', 'card_drawn', 'card_gained', 'card_created') else 'any'
        if item_kind == 'card' and trig == 'card_drawn' and re.search(r'ReferenceEquals\(\s*card\s*,\s*this|card\s*==\s*this|ReferenceEquals\(\s*\w+\s*,\s*Card\b', body):
            trig = 'on_draw_self'
        if item_kind == 'card' and trig == 'card_exhausted' and re.search(r'ReferenceEquals\(\s*card\s*,|== *Card\b', body):
            trig = 'on_exhaust_self'
        made = []
        for m in CMD_RE.finditer(body):
            cmd, meth, gen = m.group(1), m.group(2), m.group(3)
            eff = CMD_EFFECT.get((cmd, meth))
            if eff is None:
                continue
            close = match_close(body, m.end() - 1, '(', ')')
            args = split_args(body[m.end():close]) if close > 0 else []
            semi = body.find(';', close)
            tail = body[close:semi] if semi > 0 else ''
            args_wo_cs = args[1:] if args and args[0].strip() in ('cs', 'rs', 'combat', 'this.cs', 'state') else args
            c = Clause(trigger=trig, trig_n=trig_n, cond=cond, effect=eff, source=1, trig_filter=filt)
            upgrade_only = _upgrade_guarded(body, m.start())   # issued only by the upgraded card
            if (cmd, meth) == ('PowerCmd', 'Apply'):
                pid, shift = power_of_apply(cb, cd, gen, args_wo_cs)
                c.power = pid
                ti, ai = (1 + shift - 1, 1 + shift) if True else (None, None)
                tgt = args_wo_cs[ti] if len(args_wo_cs) > ti else ''
                amt = args_wo_cs[ai] if len(args_wo_cs) > ai else ''
                c.scope = classify_target(tgt, body, item_kind, target_type)
                if item_kind == 'power' and (hname in ('AfterApplied', 'BeforeApplied') or own_change) \
                        and tgt.strip() in ('target', 'Owner', 'owner'):
                    c.scope = 'self'
                c.amount, c.amount_upg, c.amount_kind, c.var = amount_of(cb, cd, amt, vt, item_kind)
                if item_kind == 'power' and c.amount_kind == 'per_count' and re.search(r'(?<![\w.])amount\b', amt):
                    c.amount, c.amount_upg, c.amount_kind = 1, 1, 'per_stack'   # the hook's applied amount = stacks
                if re.search(r'\bSign\b', amt):
                    sign = -1 if re.search(r'IsPositive\s*=>\s*false', cd.text) else 1
                    if re.match(r'^\s*-', amt):
                        sign = -sign
                    c.amount, c.amount_upg = sign * abs(c.amount), sign * abs(c.amount_upg)
            elif (cmd, meth) == ('DamageCmd', 'Attack'):
                amt = args_wo_cs[0] if args_wo_cs else ''
                c.amount, c.amount_upg, c.amount_kind, c.var = amount_of(cb, cd, amt, vt, item_kind)
                if '.TargetingAllOpponents' in tail:
                    c.scope = 'all_enemies'
                elif '.TargetingRandomOpponents' in tail:
                    c.scope = 'random_enemy'
                else:
                    tm = re.search(r'\.Targeting\(([^)]*)\)', tail)
                    c.scope = classify_target(tm.group(1) if tm else 'target', body, item_kind, target_type)
                hm = re.search(r'\.WithHitCount\(([^)]*)\)', tail)
                if hm:
                    hb = amount_of(cb, cd, hm.group(1), vt, item_kind)
                    c.repeat = int(hb[0]) if hb[2] == 'flat' else 0
                    c.repeat_upg = int(hb[1]) if hb[2] == 'flat' else 0
            elif (cmd, meth) in CMD_ARGS:
                ti, ai = CMD_ARGS[(cmd, meth)]
                tgt = args_wo_cs[ti - 1] if ti is not None and len(args_wo_cs) >= ti else ''
                amt = args_wo_cs[ai - 1] if len(args_wo_cs) >= ai else ''
                if ti is not None:
                    c.scope = classify_target(tgt, body, item_kind, target_type)
                else:
                    c.scope = 'self'
                if eff in ('draw', 'energy', 'stars', 'gold', 'lose_gold', 'lose_energy'):
                    c.scope = 'self'
                c.amount, c.amount_upg, c.amount_kind, c.var = amount_of(cb, cd, amt, vt, item_kind)
                if eff == 'damage' and c.scope == 'self':
                    # v3: damage to yourself is HP loss only when it is Unblockable (or an HpLoss var); otherwise Block
                    # absorbs it ("take 2 damage": Burn's DamageVar is Unpowered | Move)
                    c.effect = 'lose_hp' if _unblockable(cd, amt, ' '.join(args)) else 'self_damage'
            else:
                c.scope = 'cards' if eff in ('upgrade', 'transform', 'enchant', 'afflict', 'discard', 'exhaust', 'retain',
                                             'remove_card', 'autoplay', 'create_card', 'add_curse', 'shuffle_into_draw') else 'self'
            if eff == 'create_card':
                pm = PILE_RE.search(' '.join(args))
                c.pile = PILE_MAP.get(pm.group(1), 'none') if pm else 'none'
                created = re.search(r'CreateCard\(\s*([\w.]+)', body[max(0, m.start() - 600):m.start()] + ' '.join(args))
                if created:
                    v = cb.const(cd, created.group(1))
                    if isinstance(v, str):
                        c.card = v
                if (cmd, meth) == ('CardPileCmd', 'Add') and not re.search(r'CreateCard|Clone|Create\(|cs\.CreateCard|new CardInstance', body):
                    c.effect = 'select_to_hand' if c.pile in ('hand', 'draw') else 'other'
            loop = enclosing_loop_count(body, m.start(), cb, cd, vt)
            if loop and c.amount_kind in ('none', 'per_count') and eff in ('create_card', 'channel_orb', 'upgrade', 'transform', 'gain_potion', 'gain_relic', 'card_reward', 'add_curse', 'remove_card', 'autoplay', 'exhaust', 'discard'):
                c.amount, c.amount_upg, c.amount_kind, c.var = loop
            elif loop and loop[2] == 'flat' and eff in ('damage', 'apply_power') and loop[0] > 1:
                c.repeat = c.repeat_upg = int(loop[0])
            if c.amount_kind == 'none' and eff in ('create_card', 'upgrade', 'transform', 'channel_orb', 'gain_potion', 'gain_relic', 'card_reward', 'add_curse', 'remove_card'):
                c.amount, c.amount_upg, c.amount_kind = 1, 1, 'flat'
            if upgrade_only:
                c.var = 'upgrade_only'
            made.append(c)
        if hname in HOOK_EFFECT and not made:
            eff, scope = HOOK_EFFECT[hname]
            c = Clause(trigger=trig if trig != 'passive' or hname in PASSIVE_HOOKS else trig, trig_n=trig_n, cond=cond,
                       effect=eff, scope=scope, source=1, trig_filter=filt)
            m = re.search(r'Vars(?:\.(\w+)|\[([^\]]+)\])', body)
            if m:
                c.amount, c.amount_upg, c.amount_kind, c.var = amount_of(cb, cd, m.group(0), vt, item_kind)
            elif item_kind == 'power' and re.search(r'\bAmount\b', body):
                c.amount, c.amount_upg, c.amount_kind = 1, 1, 'per_stack'
                if hname.endswith('Multiplicative') and re.search(r'\breturn\s+(?:\(decimal\)\s*)?Amount\s*;', body):
                    c.amount_kind = 'times_per_stack'   # v6: the hook's factor IS the stacks (x Amount, not + Amount)
            if eff == 'heal' and hname == 'ModifyRestSiteHealAmount':
                c.trigger = 'rest_site'
            made.append(c)
        clauses.extend(made)
    return dedupe(clauses), hooks_seen


def _upgrade_guarded(body: str, pos: int) -> bool:
    """True when the command at pos sits inside an `if (... IsUpgraded ...)` block (single statement or braces)."""
    for m in re.finditer(r'\bif\s*\(([^)]*IsUpgraded[^)]*)\)', body):
        if '!' in m.group(1):
            continue
        j = m.end()
        rest = body[j:]
        k = len(rest) - len(rest.lstrip())
        if rest[k:k + 1] == '{':
            end = match_close(body, j + k)
            if j + k < pos < end:
                return True
        else:
            end = body.find(';', j)
            if j <= pos <= end:
                return True
    return False


def refine_trigger(hname, trig, body, item_kind):
    trig_n, cond = 0, 'none'
    if trig == 'turn_start':
        m = re.search(r'(?:TurnNumber|RoundNumber|Round)\s*(==|<=|<)\s*(\d+)', body)
        if m:
            n = int(m.group(2)) - (1 if m.group(1) == '<' else 0)
            if n <= 1:
                trig = 'combat_start'
            else:
                trig_n = n
    if trig == 'room_entered':
        if re.search(r'is\s+(?:not\s+)?CombatRoom|CombatRoom\b|IsCombat', body):
            trig = 'combat_start'
        elif 'RestSiteRoom' in body:
            trig = 'rest_site'
        elif 'MerchantRoom' in body:
            trig = 'shop'
        elif re.search(r'EventRoom|Unknown', body):
            trig = 'map'
    if re.search(r'IsElite|RoomType\.Elite|\.Elite\b', body):
        cond = 'elite_combat'
    elif re.search(r'IsBoss|RoomType\.Boss', body):
        cond = 'boss_combat'
    if trig == 'attacked' and re.search(r'UnblockedDamage|unblocked', body):
        trig = 'hp_lost'
    if trig == 'enemy_killed' and item_kind == 'power' and re.search(r'ReferenceEquals\(\s*(?:creature|target|dead)\w*\s*,\s*Owner\)', body):
        trig = 'death_self'
    return trig, trig_n, cond


def card_filter(body):
    for m in CARDTYPE_RE.finditer(body):
        op, t = m.group(1), m.group(2).lower()
        if op == '!=' and re.search(r'!=\s*CardType\.' + m.group(2) + r'[^;{]*\)\s*(\{\s*)?return', body):
            return t if t in ('attack', 'skill', 'power', 'status', 'curse') else 'any'
        if op == '==':
            return t if t in ('attack', 'skill', 'power', 'status', 'curse') else 'any'
    if re.search(r'SHIV|IsShiv|ShivId', body):
        return 'shiv'
    return 'any'


def dedupe(cl):
    out, seen = [], {}
    for c in cl:
        k = (c.trigger, c.effect, c.power, c.card, c.scope, c.amount, c.trig_filter)
        k2 = (c.trigger, c.effect, c.power, c.card, c.scope, c.trig_filter)
        if k in seen:
            continue
        if k2 in seen and c.effect == 'apply_power':
            # the same status change issued from two hooks (BeforeApplied + its own AfterPowerAmountChanged):
            # one clause, preferring a stack-scaled amount
            prev = seen[k2]
            if prev.amount_kind != 'per_stack' and c.amount_kind == 'per_stack':
                out[out.index(prev)] = c
                seen[k2] = c
            continue
        seen[k] = c
        seen[k2] = c
        out.append(c)
    return out


def keywords_of(cb: CodeBase, cd: ClassDef) -> set:
    """The card's printed (canonical) keywords: the `Keywords = ...` / `CanonicalKeywords => ...` declaration only.

    A `CardKeyword.X` elsewhere in the class is a check (`HasKeyword(CardKeyword.Unplayable)` in Beat Down) or an
    upgrade change, not a keyword of the base card."""
    return keywords_both(cb, cd)[0]


def keywords_both(cb: CodeBase, cd: ClassDef):
    """(base keywords, upgraded keywords): base from the canonical declaration; upgraded applies OnUpgrade's
    AddKeyword / RemoveKeyword."""
    base = set()
    for c in cb.chain(cd):
        for marker in (r'\bKeywords\s*=(?!>)', r'\bCanonicalKeywords\s*=>'):
            m = re.search(marker, c.text)
            if not m:
                continue
            end = c.text.find(';', m.end())
            decl = c.text[m.end():end if end > 0 else len(c.text)]
            base |= {k.lower() for k in re.findall(r'CardKeyword\.(\w+)', decl)}
        if base:
            break
    upg = set(base)
    up = cd_methods_body(cb, cd, 'OnUpgrade')
    upg |= {k.lower() for k in re.findall(r'AddKeyword\(\s*CardKeyword\.(\w+)', up)}
    upg -= {k.lower() for k in re.findall(r'RemoveKeyword\(\s*CardKeyword\.(\w+)', up)}
    return base, upg
