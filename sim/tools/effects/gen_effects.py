#!/usr/bin/env python3
"""Generate effect / trigger descriptor tables for cards, relics, potions and powers.

    python3 sim/tools/effects/gen_effects.py --version v0.111.0            # writes sim/tools/effects/out/v0.111.0/
    python3 sim/tools/effects/gen_effects.py --version v0.113.0 --out DIR  # after a game-version port

Inputs (all read-only): sim/Sts2Sim.Core (definitions; also the id vocabularies, rebuilt exactly like
sim/Sts2Sim.Vec/Vocab.cs does), knowledge/source/<version>/{cards,relics,potions,powers}.jsonl (official text),
sim/tools/effects/overrides.json (reviewed hand fixes). Optional --schema schema.json (a dump of the vec binding's
schema) checks the rebuilt vocabularies against the binding's. Standard library only; deterministic output.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import random
import re
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from csharp_scan import CodeBase  # noqa: E402
from code_effects import VarTable, code_clauses, keywords_both, keywords_of, read_vars  # noqa: E402
from descriptor import (AMOUNT_KINDS, CARD_FILTERS, CLAUSE_FIELDS, CLAUSE_FIELDS_V2, CONDITIONS, COUNTS,  # noqa: E402
                        DESCRIPTOR_VERSION, EFFECTS,
                        FAMILIES, FAMILY_OF_POWER, FREQS, KEYWORDS, MAX_CLAUSES, PARSE_STATUS, PILES, SCOPES, SLOTS,
                        TRIGGERS, Clause, ItemDesc, row_fields)
from descriptor import CLAUSE_FIELDS_V3, DURATIONS, ENCHANT_IDS, ORB_IDS, encode_clause_v3  # noqa: E402
from descriptor import CLAUSE_FIELDS_V4, ROOMS, encode_clause_v4  # noqa: E402
from text_effects import Lexicon, render_template, sentences, text_clauses  # noqa: E402
import rules_v3  # noqa: E402

REPO = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
KINDS = ['cards', 'relics', 'potions', 'powers']
ROOT_OF = {'cards': 'CardDef', 'relics': 'RelicModel', 'potions': 'PotionModel', 'powers': 'PowerModel'}
SINGULAR = {'cards': 'card', 'relics': 'relic', 'potions': 'potion', 'powers': 'power'}


# ------------------------------------------------------------------------------------------------ inputs

def load_jsonl(path):
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding='utf-8') as f:
        for line in f:
            if line.strip():
                d = json.loads(line)
                out[d['id']] = d
    return out


def vocab(ids):
    return ['', '?'] + sorted({i for i in ids if i and i != '?'})


def build_vocabs(cb: CodeBase, core: str):
    defs = {k: cb.concrete(ROOT_OF[k]) for k in KINDS}
    cat_path = os.path.join(core, 'Cards', 'Pools', 'CardCatalog.Data.cs')
    catalog = {}
    if os.path.exists(cat_path):
        for m in re.finditer(r'new\("(\w+)",\s*CardType\.(\w+),\s*CardRarity\.(\w+),\s*TargetType\.(\w+),\s*(-?\d+)',
                             open(cat_path, encoding='utf-8').read()):
            catalog[m.group(1)] = {'type': m.group(2), 'rarity': m.group(3), 'target': m.group(4), 'cost': int(m.group(5))}
    vocabs = {
        'cards': vocab(list(defs['cards']) + list(catalog)),
        'relics': vocab(defs['relics']), 'potions': vocab(defs['potions']), 'powers': vocab(defs['powers']),
    }
    return defs, catalog, vocabs


# ------------------------------------------------------------------------------------------------ per item

def text_of(kind, rec):
    if not rec:
        return ''
    loc = rec.get('localized', {}).get('eng', {})
    if kind == 'powers':
        return loc.get('smart_template') or loc.get('description_template') or ''
    return loc.get('description_template') or ''


def card_meta(cb, cd, catalog_entry):
    if cd is not None:
        m = re.search(r':\s*base\(\s*[^,]+,\s*([^,]+),\s*CardType\.(\w+),\s*CardRarity\.(\w+),\s*TargetType\.(\w+)', cd.text)
        if m:
            return {'type': m.group(2), 'rarity': m.group(3), 'target': m.group(4)}
    return catalog_entry or {}


def power_type(cd):
    if cd is None:
        return ''
    m = re.search(r'PowerType\s+Type\s*=>\s*(?:[^;]*?)PowerType\.(\w+)', cd.text)
    return m.group(1) if m else ''


# a code-only clause survives a text that exists only when the text names its effect (support words, lower case)
EFFECT_SUPPORT = {
    'damage': r'damage|\bdeal', 'block': r'block', 'draw': r'\bdraw', 'energy': r'energy', 'stars': r'star',
    'heal': r'\bheal', 'max_hp': r'max hp', 'lose_hp': r'\bhp\b|damage', 'lose_max_hp': r'max hp',
    'gold': r'gold', 'lose_gold': r'gold', 'remove_power': r'remove', 'create_card': r'\badd|create|obtain|shuffle',
    'upgrade': r'upgrade', 'transform': r'transform', 'remove_card': r'remove', 'enchant': r'enchant(?!ed)',
    'afflict': r'afflict|ethereal|downgrade|tainted|sly|bound', 'discard': r'discard', 'exhaust': r'exhaust',
    'retain': r'retain', 'select_to_hand': r'into your hand|on top|return', 'shuffle_into_draw': r'shuffle',
    'autoplay': r'\bplay', 'gain_potion': r'potion', 'potion_slot': r'potion slot', 'gain_relic': r'relic',
    'card_reward': r'card reward', 'cost_change': r'cost|free', 'channel_orb': r'channel', 'evoke_orb': r'evoke',
    'orb_slot': r'orb slot', 'summon': r'summon|accompan', 'forge': r'forge', 'stun': r'stun', 'kill': r'kill|dies',
    'damage_mod': r'damage', 'block_mod': r'block', 'draw_mod': r'draw', 'energy_mod': r'energy',
    'retain_block': r'block', 'extra_turn': r'extra turn', 'prevent_death': r'revive|instead|would die|reduced to 0',
    'price_mod': r'price|discount|merchant', 'reward_mod': r'reward|drop', 'rest_mod': r'rest site|\brest\b',
    'map_mod': r'map|path|\? room', 'gold_mod': r'gold', 'hp_loss_mod': r'lose|\bhp\b', 'replay': r'replay|extra time',
    'add_curse': r'curse', 'end_turn': r'end your turn', 'x_mod': r'\bx\b', 'lose_energy': r'energy',
    'double': r'double', 'play_restriction': r'cannot|can only|may not|no longer', 'hit_all': r'all enemies',
}
DECK_ONE_SHOT = {'transform', 'upgrade', 'remove_card', 'enchant', 'create_card', 'gain_relic', 'gold', 'max_hp',
                 'add_curse', 'card_reward', 'gain_potion', 'potion_slot', 'lose_max_hp', 'lose_hp'}


def supported(c, low_text, power_titles_of=None):
    """Does the item's text name this code clause's effect (and, for a status, the status)?"""
    if c.effect == 'apply_power' or c.effect == 'power_mod':
        title = (power_titles_of or {}).get(c.power, '')
        return bool(title) and title in low_text
    rx = EFFECT_SUPPORT.get(c.effect)
    return bool(rx and re.search(rx, low_text))


def merge(code: list, text: list, item: ItemDesc, keep=lambda c: False, partial_text=False, low_text='',
          power_titles_of=None):
    """Text is the player-readable truth for trigger / condition / frequency; code for effect, amounts and scope."""
    used = set()
    merged = []
    for t in text:
        best, best_score = None, -1
        for i, c in enumerate(code):
            if i in used or c.effect != t.effect:
                continue
            if c.effect == 'apply_power' and t.power and c.power and c.power != t.power:
                continue
            score = 2 if c.trigger == t.trigger else 1
            if score > best_score:
                best, best_score = i, score
        if best is None:
            merged.append(t)
            continue
        used.add(best)
        c = code[best]
        m = Clause(**{k: getattr(c, k) for k in c.__dataclass_fields__})
        m.source = c.source | t.source
        if t.trigger != c.trigger:
            if t.trigger == 'passive' and c.trigger == 'pickup':
                # a relic sentence without "Upon pickup": a one-time deck / resource change keeps the code's pickup
                # (Pandora's Box), a standing modifier is passive (Belt Buckle)
                m.trigger = 'pickup' if t.effect in DECK_ONE_SHOT else 'passive'
                if m.trigger == 'pickup':
                    m.freq = 'one_shot'
            elif t.trigger not in ('on_play', 'passive'):
                item.notes.append(f'trigger text={t.trigger} code={c.trigger}')
                m.trigger = t.trigger
        for f in ('freq', 'trig_filter'):
            dv = {'freq': 'none', 'cond': 'none', 'trig_filter': 'any'}[f]
            if getattr(t, f) != dv:
                setattr(m, f, getattr(t, f))
        m.cond, m.cond_n = t.cond, (t.cond_n or (m.cond_n if t.cond == c.cond else 0))   # conditions: what the text says
        if item.kind == 'power' and c.trigger == 'on_play' and t.trigger == 'passive' and t.effect != 'apply_power':
            m.trigger = 'passive'           # "While X is alive, ALL your cards are Ethereal": a standing state
        for f in ('freq_n', 'cond_n', 'trig_n'):
            if getattr(t, f) and not getattr(m, f):
                setattr(m, f, getattr(t, f))
        # the text's amount wins whenever the text resolved one (literal, placeholder, %, ALL, xN, "free"); the code
        # amount stays only where the text's placeholder is unresolved or the text names no amount
        t_resolved = t.amount_kind != 'none' and not (t.amount_kind == 'flat' and t.amount == 0 and t.var != 'free')
        if t_resolved or (t.amount_kind != 'none' and (m.amount_kind in ('none', 'per_count')
                                                       or (m.amount == 0 and m.amount_kind == 'flat'))):
            keep_code = (t.amount_kind == 'per_stack' and m.amount_kind == 'per_stack' and m.amount < 0 < t.amount) or (
                not t.var and t.amount_kind == m.amount_kind == 'flat' and t.amount == m.amount and m.amount_upg != m.amount)
            if not keep_code:   # (a literal "a copy" does not erase the code's upgraded count)
                m.amount, m.amount_upg, m.amount_kind, m.var = t.amount, t.amount_upg, t.amount_kind, t.var
        if t.count_of != 'none':
            m.count_of = t.count_of
        if t.filters:
            m.filters = t.filters
        if t.unknown:
            m.unknown = 1
        if m.scope == 'none' and t.scope != 'none':
            m.scope = t.scope
        if t.scope in ('all_enemies', 'random_enemy') and m.scope == 'one_enemy':
            m.scope = t.scope
        if (t.scope in ('one_enemy', 'all_enemies', 'random_enemy', 'ally') and m.scope == 'self'
                and t.effect in ('stun', 'apply_power', 'lose_hp', 'block', 'kill', 'double')) or t.scope == 'ally':
            m.scope = t.scope
        if not m.power and t.power:
            m.power = t.power
        if not m.card and t.card:
            m.card = t.card
        if m.pile == 'none' and t.pile != 'none':
            m.pile = t.pile
        if t.repeat and (not m.repeat or t.repeat < 0):
            m.repeat, m.repeat_upg = t.repeat, t.repeat_upg
        rules_v3.merge_text_v3(m, t)        # v3 columns (object type, orb, enchantment, duration, this-card scope)
        merged.append(m)
    text_trigs = {t.trigger for t in text}
    dropped_code = []
    for i, c in enumerate(code):
        if i in used:
            continue
        if c.var == 'upgrade_only':
            dropped_code.append(c)          # the upgraded card's extra: comes from the upgraded text, if it says so
        elif not low_text or keep(c):
            merged.append(c)                # no text at all (code is the only view) / a Power card's own power
        elif (partial_text and ('unknown' in text_trigs or c.trigger in text_trigs) and c.effect not in ('other',)
              and supported(c, low_text, power_titles_of)):
            merged.append(c)
        else:
            dropped_code.append(c)
    # an unknown marker whose sentence a surviving code clause explains is no longer needed
    code_only = [c for c in merged if c.source & 9 and not c.source & 2 and not keep(c)]   # (v3: a Power card's
    if code_only:                                                                          # own power explains nothing)
        merged = [c for c in merged if c.effect != 'unknown'] if sum(1 for c in merged if c.effect == 'unknown') <= len(
            code_only) else merged
    return merged, dropped_code


def dedupe_clauses(cl):
    """Drop a clause that repeats another one (same effect, target, status / card, amount and filters); of two that
    differ only in a generic passive / pickup trigger, keep the specific one."""
    out = []
    for c in cl:
        k = (c.effect, c.scope, c.power, c.card, c.pile, c.amount, c.amount_upg, c.amount_kind, c.trig_filter, c.cond)
        dup = None
        for o in out:
            ko = (o.effect, o.scope, o.power, o.card, o.pile, o.amount, o.amount_upg, o.amount_kind, o.trig_filter, o.cond)
            if ko == k and (o.trigger == c.trigger or 'passive' in (o.trigger, c.trigger)) and o.freq == c.freq:
                dup = o
                break
        if dup is None:
            out.append(c)
        elif dup.trigger == 'passive' and c.trigger != 'passive':
            out[out.index(dup)] = c
    return out


def apply_override(item: ItemDesc, ov: dict):
    if 'keywords' in ov:
        item.keywords = set(ov['keywords'])
    if 'clauses' in ov:
        cl = []
        for spec in ov['clauses']:
            c = Clause(source=4)
            for k, v in spec.items():
                setattr(c, k, v)
            if 'amount' in spec and 'amount_upg' not in spec:
                c.amount_upg = c.amount
            cl.append(c)
        if ov.get('mode', 'replace') == 'replace':
            item.clauses = cl
        else:
            item.clauses.extend(cl)
    if 'slots' in ov:
        item.slots = set(ov['slots'])
    if 'status' in ov:
        item.status = ov['status']
    elif item.clauses:
        item.status = 'full'
    item.notes.append('override: ' + ov.get('why', ''))


SLOT_OF_TRIGGER = {'rest_site': 'rest_site', 'shop': 'shop', 'rewards': 'rewards', 'map': 'map', 'room_entered': 'map',
                   'pickup': 'pickup', 'card_gained': 'rewards', 'gold_gained': 'rewards'}


def describe(kind, iid, cb, cd, rec, lex, catalog_entry, power_desc_cache):
    k1 = SINGULAR[kind]
    item = ItemDesc(kind=k1, id=iid, has_def=cd is not None)
    tmpl = text_of(kind, rec)
    item.has_text = bool(render_template(tmpl)[0])
    item.text = render_template(tmpl)[0]
    vt = read_vars(cb, cd) if cd is not None else VarTable()
    meta = card_meta(cb, cd, catalog_entry) if kind == 'cards' else {}
    target_type = meta.get('target', '')
    if kind == 'potions' and cd is not None:
        m = re.search(r'TargetType\s+TargetType\s*=>\s*TargetType\.(\w+)', cd.text)
        target_type = m.group(1) if m else ''
    code, hooks = (code_clauses(cb, cd, k1, vt, target_type) if cd is not None else ([], set()))
    # a Power card's text describes the power it applies: inherit that power's code clauses
    if kind == 'cards' and meta.get('type') == 'Power':
        for c in list(code):
            if c.effect == 'apply_power' and c.scope == 'self' and c.power in power_desc_cache and c.power not in FAMILY_OF_POWER:
                for pc in power_desc_cache[c.power]:
                    q = Clause(**{f: getattr(pc, f) for f in pc.__dataclass_fields__})
                    q.source = 8
                    if q.amount_kind == 'per_stack':
                        sign = -1 if pc.amount < 0 else 1
                        q.amount, q.amount_upg = sign * c.amount, sign * c.amount_upg
                        q.amount_kind = 'flat' if c.amount else 'per_stack'
                    code.append(q)
    lowmap = {k.lower(): k for k in vt.base}
    def get(name):
        r = vt.get(lowmap.get(name.lower(), name))
        if r is None and name.lower().startswith('calculated'):
            r = vt.get('CalculationBase')
        if r is None and cd is not None:          # a const of the def named like the placeholder (DamageIncrease)
            v = None
            for pat in (re.escape(name), 'Base' + re.escape(name), re.escape(name) + r'\w*', r'Base' + re.escape(name) + r'\w*'):
                cm = re.search(r'\bconst\s+\w+\s+(' + pat + r')\s*=', cd.text, re.I)
                if cm:
                    v = cb.const(cd, cm.group(1))
                    break
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                r = (v, v)
        return r
    text, info = text_clauses(tmpl, k1, lex, get, target_type, meta.get('type', ''), item_id=iid)
    item.code_view = code
    item.text_view = text
    is_power_card = kind == 'cards' and meta.get('type') == 'Power'
    merged, dropped = merge(code, text, item, keep=lambda c: is_power_card and c.trigger == 'on_play'
                            and c.effect == 'apply_power' and c.scope == 'self',
                            partial_text=info['covered'] < info['sentences'] or bool(info['unknown']),
                            low_text=item.text.lower(), power_titles_of=lex.title_of_power)
    # the upgraded text: an effect it names that the base text does not is an upgrade-only clause (base 0)
    if kind == 'cards' and tmpl and render_template(tmpl)[1] != render_template(tmpl)[0]:
        up_text, _ = text_clauses(tmpl, k1, lex, get, target_type, meta.get('type', ''), variant='upg', item_id=iid)
        have = {(c.trigger, c.effect, c.power, c.card) for c in merged}
        for u in up_text:
            if u.effect != 'unknown' and (u.trigger, u.effect, u.power, u.card) not in have:
                u.amount, u.amount_kind = 0, (u.amount_kind if u.amount_kind != 'none' else 'flat')
                if not u.amount_upg:
                    u.amount_upg = 1
                u.var = 'upgrade_only'
                merged.append(u)
                have.add((u.trigger, u.effect, u.power, u.card))
    item.clauses = dedupe_clauses(merged)
    if re.search(r'\{HasRider:|\{\w+:choose\([^)]*\|[^)]*\|[^)]*\):[^{}]*(?:Deal|Gain)', tmpl or ''):
        item.notes.append('variant text (a menu of alternatives): one unknown clause instead of the union')
        item.clauses = [Clause(trigger='on_play', effect='unknown', unknown=1, source=2)]
    item.clauses = rules_v3.post_rules(item, cb, cd, meta, code, tmpl)
    item.notes += [f'code-only dropped: {c.words()}' for c in dropped]
    if kind == 'cards':
        kb, ku = keywords_both(cb, cd) if cd is not None else (set(), set())
        item.keywords, item.keywords_upg = kb & set(KEYWORDS), ku & set(KEYWORDS)
        if 'sly' in item.keywords and not any(c.trigger == 'on_discard_self' for c in item.clauses):
            item.clauses.append(Clause(trigger='on_discard_self', cond='during_your_turn', effect='autoplay',
                                       scope='cards', source=1))
    # parse status
    unresolved = [c for c in item.clauses if c.amount_kind == 'flat' and c.amount == 0 and c.var not in ('free', '', 'upgrade_only')
                  and c.effect not in ('upgrade', 'transform', 'enchant', 'exhaust', 'discard', 'retain', 'other')]
    if not item.has_text and not item.clauses:
        item.status = 'empty'
    elif not item.clauses:
        item.status = 'unparsed'
    elif info['sentences'] and (info['covered'] < info['sentences'] or unresolved or info['unresolved']):
        item.status = 'partial'
        if info['covered'] < info['sentences']:
            item.notes.append(f"text sentences parsed {info['covered']}/{info['sentences']}")
        if info['unresolved']:
            item.notes.append('unresolved placeholders: ' + ','.join(sorted(set(info['unresolved']))))
    else:
        item.status = 'full'
    # slots (where the item matters)
    for c in item.clauses:
        s = SLOT_OF_TRIGGER.get(c.trigger)
        if s:
            item.slots.add(s)
        elif c.trigger not in ('none',):
            item.slots.add('combat')
        if c.effect in ('price_mod',):
            item.slots.add('shop')
        if c.effect in ('rest_mod',):
            item.slots.add('rest_site')
        if c.effect in ('reward_mod', 'card_reward') and c.trigger not in ('on_play',):
            item.slots.add('rewards')
        if c.effect == 'map_mod':
            item.slots.add('map')
    if re.search(r'\bevents?\b|\? rooms?', item.text.lower()):
        item.slots.add('events' if 'event' in item.text.lower() else 'map')
    for c in item.clauses:
        c.family = family_of(c.power, power_desc_cache.get('__types__', {}))
    return item, info, vt


def family_of(pid, types):
    if not pid:
        return 'none'
    if pid in FAMILY_OF_POWER:
        return FAMILY_OF_POWER[pid]
    t = types.get(pid, '')
    return 'other_debuff' if t == 'Debuff' else 'other_buff'


# ------------------------------------------------------------------------------------------------ encoding

def encode_item(item: ItemDesc, vocabs) -> list[int]:
    fields = row_fields()
    row = dict.fromkeys(fields, 0)
    row['has_def'] = int(item.has_def)
    row['has_text'] = int(item.has_text)
    row['parse_status'] = PARSE_STATUS.index(item.status)
    cl = item.clauses[:MAX_CLAUSES]
    row['n_clauses'] = len(cl)
    row['n_dropped'] = max(0, len(item.clauses) - MAX_CLAUSES)
    pidx = {n: i for i, n in enumerate(vocabs['powers'])}
    cidx = {n: i for i, n in enumerate(vocabs['cards'])}
    for k, c in enumerate(cl):
        p = f'c{k}.'
        row[p + 'trigger'] = TRIGGERS.index(c.trigger)
        row[p + 'trig_filter'] = CARD_FILTERS.index(c.trig_filter)
        row[p + 'trig_n'] = int(c.trig_n)
        row[p + 'freq'] = FREQS.index(c.freq)
        row[p + 'freq_n'] = int(c.freq_n)
        row[p + 'cond'] = CONDITIONS.index(c.cond)
        row[p + 'cond_n'] = int(c.cond_n)
        row[p + 'effect'] = EFFECTS.index(c.effect)
        row[p + 'scope'] = SCOPES.index(c.scope)
        row[p + 'power_id'] = pidx.get(c.power, 1) if c.power else 0
        row[p + 'family'] = FAMILIES.index(c.family)
        row[p + 'card_id'] = cidx.get(c.card, 1) if c.card else 0
        row[p + 'pile'] = PILES.index(c.pile)
        row[p + 'amount'] = int(round(c.amount))
        row[p + 'amount_upg'] = int(round(c.amount_upg))
        row[p + 'amount_kind'] = AMOUNT_KINDS.index(c.amount_kind)
        row[p + 'repeat'] = int(c.repeat)
        row[p + 'source'] = int(c.source)
        row[p + 'count_of'] = COUNTS.index(c.count_of)
        fl = [f for f in (c.filters or (c.trig_filter,)) if f != 'any']
        row[p + 'filter_mask'] = sum(1 << CARD_FILTERS.index(f) for f in set(fl))
        row[p + 'unknown'] = int(bool(c.unknown))
        encode_clause_v3(row, p, c)
        encode_clause_v4(row, p, c, pidx, cidx)
    for c in item.clauses:
        row['trig:' + c.trigger] = 1 if c.trigger != 'none' else 0
        if c.effect != 'none':
            row['eff:' + c.effect] = 1
        if c.cond != 'none':
            row['cond:' + c.cond] = 1
        if c.family != 'none':
            row['fam:' + c.family] = 1
        if c.scope != 'none':
            row['scope:' + c.scope] = 1
        if c.freq != 'none':
            row['freq:' + c.freq] = 1
    for s in item.slots:
        row['slot:' + s] = 1
    for kw in item.keywords:
        if 'kw:' + kw in row:
            row['kw:' + kw] = 1
    for kw in item.keywords_upg:
        if 'kw_upg:' + kw in row:
            row['kw_upg:' + kw] = 1
    row.pop('trig:none', None)
    return [row[f] for f in fields]


# ------------------------------------------------------------------------------------------------ text vectors

STOP = set('a an the of to your you and or in into for each is are it its this that with on at from by be as all '
           'any if than then can may no not more less'.split())


def text_tokens(plain: str) -> list[str]:
    s = plain.lower()
    s = re.sub(r'\{(\w+)[^}]*\}', lambda m: ' num ', s)
    s = re.sub(r'\d+', ' num ', s)
    words = [w for w in re.findall(r"[a-z?][a-z'?-]*", s) if w not in STOP]
    grams = list(words) + [a + '_' + b for a, b in zip(words, words[1:])]
    return grams


def hashed_projection(term: str, dim: int) -> list[float]:
    """A fixed pseudo-random Gaussian vector per term, seeded by the term's hash: version independent."""
    seed = int.from_bytes(hashlib.sha256(term.encode()).digest()[:8], 'little')
    rng = random.Random(seed)
    return [rng.gauss(0.0, 1.0) / math.sqrt(dim) for _ in range(dim)]


def text_vectors(plains: list[str], dim: int) -> list[list[float]]:
    out = []
    cache = {}
    for p in plains:
        toks = text_tokens(p)
        if not toks:
            out.append([0.0] * dim)
            continue
        tf = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        v = [0.0] * dim
        for t, n in sorted(tf.items()):
            w = 1.0 + math.log(n)
            pv = cache.get(t)
            if pv is None:
                pv = cache[t] = hashed_projection(t, dim)
            for i in range(dim):
                v[i] += w * pv[i]
        norm = math.sqrt(sum(x * x for x in v)) or 1.0
        out.append([round(x / norm, 5) for x in v])
    return out


# ------------------------------------------------------------------------------------------------ main

def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--version', default='v0.111.0', help='knowledge/source/<version>')
    ap.add_argument('--core', default=os.path.join(REPO, 'sim', 'Sts2Sim.Core'))
    ap.add_argument('--knowledge', default=os.path.join(REPO, 'knowledge', 'source'))
    ap.add_argument('--overrides', default=os.path.join(HERE, 'overrides.json'))
    ap.add_argument('--out', default=None, help='default sim/tools/effects/out/<version>')
    ap.add_argument('--schema', default=None, help='optional vec schema JSON: check the vocabularies against it')
    ap.add_argument('--text-dim', type=int, default=64)
    ap.add_argument('--report-sample', type=int, default=40)
    ap.add_argument('--seed', type=int, default=20261114)
    ap.add_argument('--explain', nargs='*', default=None, metavar='KIND:ID',
                    help='print the descriptors of these items in words (e.g. card:NEUTRALIZE relic:ANCHOR; '
                         'kind:* for all of a kind) and exit without writing tables')
    return ap.parse_args(argv)


def main(argv=None):
    args = parse_args(argv)
    results, vocabs = build(args)
    if args.explain is not None:
        for spec in args.explain:
            k, _, iid = spec.partition(':')
            kind = k if k in KINDS else k + 's'
            for it in results[kind]:
                if iid in ('*', it.id):
                    print(explain_item(it))
        return results
    out_dir = args.out or os.path.join(HERE, 'out', args.version)
    os.makedirs(out_dir, exist_ok=True)
    write_tables(results, vocabs, args, out_dir)
    return results


def explain_item(it) -> str:
    """An item's descriptor in words (review aid): text, then one line per clause, then keywords / notes."""
    L = [f'{it.kind}:{it.id} [{it.status}]', f'  text: {_with_values(it)!r}']
    for c in it.clauses[:MAX_CLAUSES]:
        L.append('  - ' + c.words())
    for c in it.clauses[MAX_CLAUSES:]:
        L.append('  - (beyond 6, not encoded) ' + c.words())
    if not it.clauses:
        L.append('  - (no clause)')
    if it.keywords or it.keywords_upg:
        L.append('  kw: ' + ','.join(sorted(it.keywords))
                 + (f'  (upgraded: {",".join(sorted(it.keywords_upg))})' if it.keywords_upg != it.keywords else ''))
    return '\n'.join(L)


def _with_values(it) -> str:
    """The rendered text with {Var} placeholders replaced by base/upgraded values where the def has them."""
    vt = getattr(it, 'vars', None)
    if vt is None:
        return it.text
    low = {k.lower(): k for k in vt.base}

    def sub(m):
        name = m.group(1).split('.')[0]
        if name.endswith(('__pm', '__pl')):
            return m.group(0)
        got = vt.get(low.get(name.lower(), name))
        if got is None:
            return m.group(0)
        a, b = (int(x) if float(x) == int(x) else x for x in got)
        return f'{a}' if a == b else f'{a}/{b}'
    return re.sub(r'\{([\w.]+)\}', sub, it.text)


_BUILD_CACHE = {}


def build(args):
    """Run the generator in memory: (results per kind, vocabularies)."""
    cb = CodeBase(args.core)
    defs, catalog, vocabs = build_vocabs(cb, args.core)
    if args.schema:
        check_schema(args.schema, vocabs)
    kdir = os.path.join(args.knowledge, args.version)
    know = {k: load_jsonl(os.path.join(kdir, f'{k}.jsonl')) for k in KINDS}
    # power records are keyed by model id (ACCELERANT_POWER) in the sim
    know['powers'] = {(r.get('model_id') or r['id'] + '_POWER'): r for r in know['powers'].values()}
    overrides = json.load(open(args.overrides, encoding='utf-8')) if os.path.exists(args.overrides) else {}

    power_titles = {}
    for pid, r in sorted(know['powers'].items()):
        t = r.get('localized', {}).get('eng', {}).get('title', '').strip().lower()
        if t and (t not in power_titles or pid == t.upper().replace(' ', '_') + '_POWER'):
            power_titles[t] = pid
    card_titles, dup = {}, set()
    for cid, r in sorted(know['cards'].items()):
        t = r.get('localized', {}).get('eng', {}).get('title', '').strip().lower()
        if t in card_titles:
            dup.add(t)
        elif t:
            card_titles[t] = cid
    for t in dup:          # ambiguous titles (five "Strike" cards) name no single card
        card_titles.pop(t)
    lex = Lexicon(power_titles, card_titles)

    # powers first: power cards inherit their power's code clauses
    power_cache = {'__types__': {pid: power_type(cd) for pid, cd in defs['powers'].items()}}
    for pid, cd in defs['powers'].items():
        vt = read_vars(cb, cd)
        power_cache[pid] = code_clauses(cb, cd, 'power', vt)[0]
        ov = overrides.get(f'power:{pid}')
        if ov and ov.get('clauses'):        # a reviewed power override is also what its Power card inherits
            tmp = ItemDesc(kind='power', id=pid)
            apply_override(tmp, ov)
            power_cache[pid] = tmp.clauses

    results = {}
    for kind in KINDS:
        items = []
        for iid in vocabs[kind][2:]:
            cd = defs[kind].get(iid)
            rec = know[kind].get(iid)
            item, info, vt = describe(kind, iid, cb, cd, rec, lex, catalog.get(iid) if kind == 'cards' else None, power_cache)
            item.vars = vt
            ov = overrides.get(f'{SINGULAR[kind]}:{iid}')
            if ov:
                apply_override(item, ov)
                for c in item.clauses:
                    c.family = family_of(c.power, power_cache['__types__'])
            items.append(item)
        results[kind] = items
    _BUILD_CACHE.update(cb=cb, defs=defs, vocabs=vocabs, know=know, lex=lex)
    return results, vocabs


def write_tables(results, vocabs, args, out_dir):
    power_cache = None
    fields = row_fields()
    manifest = {'descriptor_version': DESCRIPTOR_VERSION, 'game_version': args.version, 'max_clauses': MAX_CLAUSES,
                'clause_fields': CLAUSE_FIELDS, 'clause_fields_v2': CLAUSE_FIELDS_V2, 'clause_fields_v3': CLAUSE_FIELDS_V3,
                'clause_fields_v4': CLAUSE_FIELDS_V4,
                'fields': fields,
                'text_dim': args.text_dim,
                'enums': {'trigger': TRIGGERS, 'trig_filter': CARD_FILTERS, 'freq': FREQS, 'cond': CONDITIONS,
                          'effect': EFFECTS, 'scope': SCOPES, 'family': FAMILIES, 'pile': PILES,
                          'amount_kind': AMOUNT_KINDS, 'count_of': COUNTS, 'parse_status': PARSE_STATUS,
                          'slots': SLOTS, 'keywords': KEYWORDS, 'duration': DURATIONS, 'orb': ORB_IDS,
                          'enchant': ENCHANT_IDS, 'room': ROOMS},
                'source_bits': {'code': 1, 'text': 2, 'override': 4, 'inherited_from_power': 8},
                'tables': {}}
    for kind in KINDS:
        rows = [[0] * len(fields), [0] * len(fields)] + [encode_item(it, vocabs) for it in results[kind]]
        plains = ['', ''] + [it.text for it in results[kind]]
        tv = text_vectors(plains, args.text_dim)
        table = {'kind': kind, 'game_version': args.version, 'descriptor_version': DESCRIPTOR_VERSION,
                 'vocab': vocabs[kind], 'fields': fields, 'rows': rows}
        with open(os.path.join(out_dir, f'{kind}.json'), 'w', encoding='utf-8') as f:
            json.dump(table, f, separators=(',', ':'))
        with open(os.path.join(out_dir, f'{kind}.bin'), 'wb') as f:
            f.write(struct.pack(f'<{len(rows) * len(fields)}i', *[v for r in rows for v in r]))
        with open(os.path.join(out_dir, f'{kind}_text.json'), 'w', encoding='utf-8') as f:
            json.dump({'kind': kind, 'dim': args.text_dim, 'method': 'hashed uni+bigram, 1+log tf, per-term seeded '
                       'Gaussian projection, L2-normalised', 'vocab': vocabs[kind], 'rows': tv}, f, separators=(',', ':'))
        with open(os.path.join(out_dir, f'{kind}_decoded.txt'), 'w', encoding='utf-8') as f:
            for it in results[kind]:
                f.write(f'{it.id} [{it.status}] kw={sorted(it.keywords)} slots={sorted(it.slots)}\n  TEXT: {it.text!r}\n')
                for c in it.clauses:
                    f.write(f'  - {c.words()}  (src {c.source})\n')
                for n in it.notes:
                    f.write(f'  # {n}\n')
        manifest['tables'][kind] = {'rows': len(rows), 'cols': len(fields), 'json': f'{kind}.json', 'bin': f'{kind}.bin',
                                    'bin_format': f'little-endian int32 [{len(rows)}, {len(fields)}], row = vocab id',
                                    'text': f'{kind}_text.json'}
    with open(os.path.join(out_dir, 'manifest.json'), 'w', encoding='utf-8') as f:
        json.dump(manifest, f, indent=1)
    report = make_report(results, args, power_cache)
    with open(os.path.join(out_dir, 'report.md'), 'w', encoding='utf-8') as f:
        f.write(report)
    print(report.split('## Hand check')[0])


def check_schema(path, vocabs):
    sch = json.load(open(path, encoding='utf-8'))
    v = sch.get('vocab', sch)
    for k in KINDS:
        theirs = v.get(k)
        if theirs is None:
            print(f'schema: no vocab {k}', file=sys.stderr)
            continue
        if list(theirs) != vocabs[k]:
            diff = sorted(set(theirs) ^ set(vocabs[k]))[:20]
            raise SystemExit(f'vocab {k} differs from the binding schema: {len(theirs)} vs {len(vocabs[k])}; {diff}')
        print(f'schema vocab {k}: identical ({len(theirs)})', file=sys.stderr)


def agreement(items):
    both = [it for it in items if it.code_view and it.text_view]
    eq = 0
    jac = 0.0
    trig_ok = trig_n = 0
    for it in both:
        ce = {c.effect for c in it.code_view}
        te = {c.effect for c in it.text_view}
        jac += len(ce & te) / max(1, len(ce | te))
        eq += ce == te
        for t in it.text_view:
            ms = [c for c in it.code_view if c.effect == t.effect]
            if ms:
                trig_n += 1
                trig_ok += any(c.trigger == t.trigger for c in ms)
    n = len(both)
    return {'both_views': n, 'effect_sets_equal': eq, 'mean_effect_jaccard': round(jac / n, 3) if n else 0,
            'matched_effects': trig_n, 'trigger_agrees': trig_ok}


def make_report(results, args, power_cache):
    L = [f'# Effect descriptors {args.version} — coverage report (generated)\n']
    L.append('| kind | ids | non-empty | full | partial | unparsed | empty (no text, no effect) | clauses | >6 clauses |')
    L.append('|---|---|---|---|---|---|---|---|---|')
    for kind in KINDS:
        its = results[kind]
        st = {s: sum(1 for i in its if i.status == s) for s in PARSE_STATUS}
        nonempty = sum(1 for i in its if i.clauses or i.keywords)
        ncl = sum(len(i.clauses) for i in its)
        over = sum(1 for i in its if len(i.clauses) > MAX_CLAUSES)
        L.append(f"| {kind} | {len(its)} | {nonempty} | {st['full']} | {st['partial']} | {st['unparsed']} | {st['empty']} | {ncl} | {over} |")
    L.append('\n## Code view vs text view\n')
    L.append('| kind | items with both views | effect sets equal | mean effect Jaccard | text effects matched in code | of those, same trigger | code-only clauses dropped |')
    L.append('|---|---|---|---|---|---|---|')
    for kind in KINDS:
        a = agreement(results[kind])
        dropped = sum(sum(1 for n in i.notes if n.startswith('code-only')) for i in results[kind])
        L.append(f"| {kind} | {a['both_views']} | {a['effect_sets_equal']} | {a['mean_effect_jaccard']} | {a['matched_effects']} | {a['trigger_agrees']} | {dropped} |")
    L.append('\n## Unparsed (text present, no clause)\n')
    for kind in KINDS:
        ids = [i.id for i in results[kind] if i.status == 'unparsed']
        L.append(f'- {kind} ({len(ids)}): ' + (', '.join(ids) if ids else '—'))
    L.append('\n## Partial\n')
    for kind in KINDS:
        ids = [i.id for i in results[kind] if i.status == 'partial']
        L.append(f'- {kind} ({len(ids)}): ' + (', '.join(ids) if ids else '—'))
    L.append('\n## Hand check sample\n')
    rng = random.Random(args.seed)
    pool = [(k, it) for k in KINDS for it in results[k] if it.has_text]
    sample = rng.sample(pool, min(args.report_sample, len(pool)))
    for k, it in sample:
        L.append(f'### {SINGULAR[k]} {it.id} [{it.status}]')
        L.append(f'- text: {it.text!r}')
        for c in it.clauses:
            L.append(f'- `{c.words()}`')
        if it.keywords:
            L.append(f'- keywords: {sorted(it.keywords)}')
        L.append('- verdict: TODO\n')
    return '\n'.join(L) + '\n'


if __name__ == '__main__':
    main()
