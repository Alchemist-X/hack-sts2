#!/usr/bin/env python3
"""The review set: every card, relic, potion and power a Silent run can meet, from the sim's own pool data.

    python3 sim/tools/effects/review_set.py                 # writes sim/tools/effects/review/review_set.json
    python3 sim/tools/effects/review_set.py --explain       # also prints every member's descriptor in words

Membership (read-only from sim/Sts2Sim.Core):
- cards: CardPools.Data.cs SilentIds, ColorlessIds, EventIds (colorless event cards), CurseIds, StatusIds, minus the
  cards CardCatalog.Data.cs marks MultiplayerOnly (CardPool.GetUnlockedCards drops them in a single-player run), plus
  the cards that members create (Shiv, ...), closed transitively;
- relics: RelicPools.cs SILENT, SHARED, EVENT (event, Neow and Ancient relics) and FALLBACK pools;
- potions: every potion def;
- powers: the powers that member cards / relics / potions apply (code or text view), the powers the monsters of the
  encounters listed in Run/Acts/*.cs apply (monsters they spawn included), and the powers those powers apply, closed
  transitively.
Standard library only.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import gen_effects  # noqa: E402

CARD_GROUPS = ['SilentIds', 'ColorlessIds', 'EventIds', 'CurseIds', 'StatusIds']
RELIC_POOLS = ['SilentRelicPool', 'SharedRelicPool', 'EventRelicPool', 'FallbackRelicPool']
# --character: the character's card group (CardPools.Data.cs) and relic pool (RelicPools.cs) replace the Silent's
CHARACTER_POOLS = {'SILENT': ('SilentIds', 'SilentRelicPool'), 'FOOL': ('FoolIds', 'FoolRelicPool')}


def _string_array(src, name):
    m = re.search(name + r'\s*=\s*\{(.*?)\};', src, re.S)
    return re.findall(r'"(\w+)"', m.group(1)) if m else []


def card_groups(core):
    src = open(os.path.join(core, 'Cards', 'Pools', 'CardPools.Data.cs'), encoding='utf-8').read()
    out = {g: _string_array(src, g) for g in CARD_GROUPS if g != 'TarotCards'}
    if 'TarotCards' in CARD_GROUPS:     # the Fool's tarot tokens (Cards/TarotCards.cs; random tarot creation)
        tsrc = open(os.path.join(core, 'Cards', 'TarotCards.cs'), encoding='utf-8').read()
        out['TarotCards'] = list(dict.fromkeys(re.findall(r'"([A-Z_]+)"', tsrc)))
    return out


def multiplayer_only(core):
    """Card ids the catalog marks MultiplayerOnly: CardPool.GetUnlockedCards removes them in a single-player run."""
    src = open(os.path.join(core, 'Cards', 'Pools', 'CardCatalog.Data.cs'), encoding='utf-8').read()
    return set(re.findall(r'new\("(\w+)",[^)]*CardMultiplayerConstraint\.MultiplayerOnly', src))


def relic_pools(core):
    src = open(os.path.join(core, 'Relics', 'RelicPools.cs'), encoding='utf-8').read()
    out = {}
    for p in RELIC_POOLS:
        m = re.search(r'new\(' + p + r',\s*new\[\]\s*\{(.*?)\}\)', src, re.S)
        out[p] = re.findall(r'"(\w+)"', m.group(1)) if m else []
    return out


def act_monsters(core, cb):
    """Encounter ids of every act -> monster ids they spawn (transitively through MonsterRegistry.Get)."""
    enc_ids = {}
    for fn in sorted(os.listdir(os.path.join(core, 'Run', 'Acts'))):
        src = open(os.path.join(core, 'Run', 'Acts', fn), encoding='utf-8').read()
        enc_ids[fn[:-3]] = _string_array(src, 'EncounterIds')
    enc_files = {}
    edir = os.path.join(core, 'Monsters', 'Encounters')
    for fn in os.listdir(edir):
        src = open(os.path.join(edir, fn), encoding='utf-8').read()
        m = re.search(r'EncounterIdEntry\s*=\s*"(\w+)"', src)
        if m:
            enc_files[m.group(1)] = src
    mon_src = {}
    mdir = os.path.join(core, 'Monsters', 'Defs')
    for fn in os.listdir(mdir):
        src = open(os.path.join(mdir, fn), encoding='utf-8').read()
        for m in re.finditer(r'MonsterIdEntry\s*=\s*"(\w+)"', src):
            mon_src[m.group(1)] = src
    monsters = set()
    todo = []
    for act, ids in enc_ids.items():
        for e in ids:
            todo += re.findall(r'MonsterRegistry\.Get\("(\w+)"\)', enc_files.get(e, ''))
    while todo:
        m = todo.pop()
        if m in monsters:
            continue
        monsters.add(m)
        todo += re.findall(r'MonsterRegistry\.Get\("(\w+)"\)', mon_src.get(m, ''))
    return enc_ids, monsters, mon_src


def powers_in_source(src, cb, power_ids):
    out = set()
    for cls in set(re.findall(r'\b(\w+Power)\b', src)):
        pid = cb.global_consts.get(f'{cls}.PowerId')
        if not isinstance(pid, str):
            pid = gen_effects_guess(cls)
        if pid in power_ids:
            out.add(pid)
    for s in re.findall(r'"(\w+_POWER)"', src):
        if s in power_ids:
            out.add(s)
    return out


def gen_effects_guess(cls):
    return re.sub(r'(?<!^)(?=[A-Z])', '_', cls).upper()


def item_refs(it):
    pw, cards = set(), set()
    for c in list(it.clauses) + list(it.code_view) + list(it.text_view):
        if c.power:
            pw.add(c.power)
        if c.card:
            cards.add(c.card)
    return pw, cards


def build_set(results, cb, defs, core):
    by = {k: {it.id: it for it in results[k]} for k in gen_effects.KINDS}
    groups = card_groups(core)
    mp_only = multiplayer_only(core)
    cards = {}
    for g, ids in groups.items():
        for i in ids:
            if i in by['cards'] and i not in mp_only:
                cards.setdefault(i, g)
    pools = relic_pools(core)
    relics = {}
    for p, ids in pools.items():
        for i in ids:
            if i in by['relics']:
                relics.setdefault(i, p)
    potions = {i: 'all' for i in by['potions']}
    power_ids = set(by['powers'])
    powers = {}
    # created cards (closure) and applied powers
    todo = list(cards)
    while todo:
        cid = todo.pop()
        pw, cr = item_refs(by['cards'][cid])
        cd = defs['cards'].get(cid)
        if cd is not None:
            pw |= powers_in_source(cd.text, cb, power_ids)
        for p in pw:
            powers.setdefault(p, 'card:' + cid)
        for c in cr:
            if c in by['cards'] and c not in cards:
                cards[c] = 'created_by:' + cid
                todo.append(c)
    for kind, members in (('relics', relics), ('potions', potions)):
        for iid in members:
            pw, cr = item_refs(by[kind][iid])
            cd = defs[kind].get(iid)
            if cd is not None:
                pw |= powers_in_source(cd.text, cb, power_ids)
            for p in pw:
                powers.setdefault(p, kind[:-1] + ':' + iid)
            for c in cr:
                if c in by['cards'] and c not in cards:
                    cards[c] = f'created_by:{iid}'
    enc_ids, monsters, mon_src = act_monsters(core, cb)
    for m in sorted(monsters):
        for p in powers_in_source(mon_src.get(m, ''), cb, power_ids):
            powers.setdefault(p, 'monster:' + m)
    # powers that powers apply
    todo = list(powers)
    while todo:
        p = todo.pop()
        pw, _ = item_refs(by['powers'][p])      # descriptor references only: a power's source also names the
                                                 # powers it merely reads or modifies
        for q in pw:
            if q in power_ids and q not in powers:
                powers[q] = 'power:' + p
                todo.append(q)
    return {'cards': dict(sorted(cards.items())), 'relics': dict(sorted(relics.items())),
            'potions': dict(sorted(potions.items())), 'powers': dict(sorted(powers.items())),
            'acts': {a: len(e) for a, e in enc_ids.items()}, 'monsters': sorted(monsters),
            'excluded_multiplayer_only': sorted(i for g in groups.values() for i in g if i in mp_only)}


def write_review_md(review_dir):
    """review/REVIEW.md from review_set.json, judgements_before.json and judgements.json (descriptor v3)."""
    J = json.load(open(os.path.join(review_dir, 'judgements.json'), encoding='utf-8'))
    B = json.load(open(os.path.join(review_dir, 'judgements_before.json'), encoding='utf-8'))
    rs = json.load(open(os.path.join(review_dir, 'review_set.json'), encoding='utf-8'))
    L = [f"# Review of the Silent review set (v0.111.0, descriptor v{J['descriptor_version']})\n",
         'Generated by `python3 sim/tools/effects/review_set.py --review-md` from `judgements.json` / '
         '`judgements_before.json` (procedure: `docs/effect-descriptors-2026-11-14.md`, section "Review").\n',
         '## Set\n',
         f"{sum(rs['counts'].values())} items (`review_set.json`): "
         + ', '.join(f'{k} {v}' for k, v in rs['counts'].items()) + '.\n',
         '| kind | members (source: count) |', '|---|---|']
    for k in gen_effects.KINDS:
        L.append(f'| {k} | ' + ', '.join(f'{s_} {n}' for s_, n in rs['by_source'][k].items()) + ' |')
    L.append(f"\nMonsters scanned for powers: {len(rs['monsters'])} (encounters of "
             + ', '.join(f'{a} {n}' for a, n in rs['acts'].items()) + ').')
    L.append('Excluded as MultiplayerOnly (CardPool.GetUnlockedCards drops them in single-player): '
             + ', '.join(rs['excluded_multiplayer_only']) + '.\n')
    L += ['## Rule\n', J['rule'] + '.\n', J['procedure'] + '\n',
          '## Counts (right / incomplete / wrong)\n',
          '| kind | n | first pass (v1 tables) | v2 self-review (lenient) | strict pass (v3 tables) | v4 tables |',
          '|---|---|---|---|---|---|']
    tot = {c: {'right': 0, 'incomplete': 0, 'wrong': 0} for c in ('before', 'v2_lenient', 'strict_v3', 'strict_v4')}
    fmt = lambda d: f"{d.get('right', 0)} / {d.get('incomplete', 0)} / {d.get('wrong', 0)}"
    for k, v in J['counts'].items():
        for c in tot:
            for x in tot[c]:
                tot[c][x] += v[c].get(x, 0)
        L.append(f"| {k} | {v['n']} | {fmt(v['before'])} | {fmt(v['v2_lenient'])} | {fmt(v['strict_v3'])} | "
                 f"{fmt(v.get('strict_v4', v['strict_v3']))} |")
    L.append(f"| all | {sum(tot['before'].values())} | {fmt(tot['before'])} | {fmt(tot['v2_lenient'])} | "
             f"{fmt(tot['strict_v3'])} | {fmt(tot['strict_v4'])} |\n")
    if 'v4_procedure' in J:
        L.append('v4 column: ' + J['v4_procedure'] + '\n')
    a3 = J.get('audit3_resample')
    if a3:
        L += ["## The third audit's samples (audit3_2026-11-14.json), re-judged on the v4 tables\n",
              '| sample | n | audit3 on the v3 tables | v4 tables |', '|---|---|---|---|']
        for s_ in ('silent', 'other'):
            L.append(f"| {s_}, seed {a3[s_]['seed']} | {a3[s_]['n']} | {fmt(a3[s_]['audit3_on_v3'])} | {fmt(a3[s_]['v4'])} |")
        L += ['', '| item | v4 verdict | what is missing | basis |', '|---|---|---|---|']
        for s_ in ('silent', 'other'):
            for i, x in a3[s_]['items'].items():
                if x['verdict'] != 'right':
                    L.append(f"| {i} | {x['verdict']} | {x['note']} | {x['basis']} |")
        L.append('')
    a = J['audit_resample']
    L += ['## The independent audit\'s samples, re-judged on the v3 tables\n',
          '| sample | n | audit on v2 | strict, v3 tables |', '|---|---|---|---|',
          f"| Silent set, seed {a['silent']['seed']} | {a['silent']['n']} | {fmt(a['silent']['audit_on_v2'])} | "
          f"{fmt(a['silent']['strict_v3'])} |",
          f"| outside the set, seed {a['other']['seed']} | {a['other']['n']} | {fmt(a['other']['audit_on_v2'])} | "
          f"{fmt(a['other']['strict_v3'])} |\n",
          'The v3 verdicts are by the reviewer who wrote the v3 rules (not independent); the audit numbers are the '
          'independent auditor\'s on the v2 tables.\n',
          '## Wrong at the start of the strict pass (each fixed by a rule)\n', '| item | what was false |', '|---|---|']
    for i, x in J['strict_pass_wrong_fixed'].items():
        L.append(f'| {i} | {x} |')
    L += ['\n## Still incomplete (strict pass; v4 tables for the items whose row changed, v3 verdicts otherwise)\n',
          '| item | what is missing |', '|---|---|']
    for k in gen_effects.KINDS:
        for i, x in J['items'][k].items():
            if x['verdict'] != 'right':
                L.append(f"| {k[:-1]}:{i} | {x['note']} |")
    if J.get('v4_changed_outside_set'):
        oc = J['v4_changed_outside_set']
        n_ = {v: sum(1 for x in oc.values() if x['verdict'] == v) for v in ('right', 'incomplete', 'wrong')}
        L += [f"\n## Rows the v4 rules changed outside the set ({len(oc)}: {fmt(n_)})\n",
              '| item | what is missing |', '|---|---|']
        for i, x in oc.items():
            if x['verdict'] != 'right':
                L.append(f"| {i} | {x['note']} |")
    L += ['\n## Wrong in the first pass on the v1 tables (fixed in v2)\n', '| item | what was false |', '|---|---|']
    for k in gen_effects.KINDS:
        for i, x in B['items'][k].items():
            if x['verdict'] == 'wrong' and i in rs[k]:
                L.append(f"| {k[:-1]}:{i} | {x['note']} |")
    with open(os.path.join(review_dir, 'REVIEW.md'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(L) + '\n')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--version', default='v0.111.0')
    ap.add_argument('--out', default=os.path.join(HERE, 'review', 'review_set.json'))
    ap.add_argument('--explain', action='store_true')
    ap.add_argument('--review-md', action='store_true', help='rewrite review/REVIEW.md from the judgement files')
    ap.add_argument('--character', default='SILENT', choices=sorted(CHARACTER_POOLS),
                    help='whose run: the character card group and relic pool (default SILENT; FOOL needs --version '
                         'v0.113.0)')
    args = ap.parse_args(argv)
    global CARD_GROUPS, RELIC_POOLS
    cg, rp = CHARACTER_POOLS[args.character]
    CARD_GROUPS = [cg] + [g for g in CARD_GROUPS if g != 'SilentIds']
    if args.character == 'FOOL':
        CARD_GROUPS.append('TarotCards')
    RELIC_POOLS = [rp] + [p for p in RELIC_POOLS if p != 'SilentRelicPool']
    if args.review_md:
        write_review_md(os.path.dirname(args.out))
        return None
    gargs = gen_effects.parse_args(['--version', args.version])
    results, vocabs = gen_effects.build(gargs)
    bc = gen_effects._BUILD_CACHE
    rs = build_set(results, bc['cb'], bc['defs'], gargs.core)
    counts = {k: len(rs[k]) for k in gen_effects.KINDS}
    by_source = {}
    for k in gen_effects.KINDS:
        agg = {}
        for v in rs[k].values():
            key = v.split(':')[0] if ':' in v else v
            agg[key] = agg.get(key, 0) + 1
        by_source[k] = dict(sorted(agg.items()))
    rs = {'version': args.version, 'counts': counts, 'by_source': by_source, **rs}
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, 'w', encoding='utf-8') as f:
        json.dump(rs, f, indent=1)
        f.write('\n')
    print(json.dumps({'counts': counts, 'by_source': by_source, 'monsters': len(rs['monsters'])}, indent=1))
    if args.explain:
        for k in gen_effects.KINDS:
            for it in results[k]:
                if it.id in rs[k]:
                    print(gen_effects.explain_item(it))
    return rs


if __name__ == '__main__':
    main()
