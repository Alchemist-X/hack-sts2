"""Inputs v4: frozen, public-state adapters. No simulator calls, RNG or per-batch Python loops.

Raw amounts are command counts, not an event ledger. Completeness is family-local. See
`docs/model-inputs-v4-2026-11-16.md` for the measured subset and masked families.
"""
from __future__ import annotations

import hashlib

import torch
from torch import nn

MELODY = ('gain_wah', 'gain_cho', 'gain_ki', 'post_wah', 'post_cho', 'post_ki', 'completes')
SELF = ('block', 'draw_requested', 'draw_realized', 'energy', 'heal', 'hp_loss', 'strength', 'dexterity',
        'aim', 'vigor', 'thorns', 'artifact', 'generated_cards', 'autoplay_requested', 'fired_effects', 'unknown_effects')
SCOPE = ('aoe_raw_per_enemy', 'random_damage_budget', 'random_hit_requests')
QUALITY = ('complete_melody', 'complete_arrow', 'complete_damage', 'complete_block', 'complete_draw',
           'complete_energy', 'complete_stacks', 'complete_resolution')
ENEMY_EXTRA = ('extra_damage_command','block_absorbed','hp_loss','weak','vulnerable','frail','poison','doom',
               'enemy_strength_delta','enemy_block_delta')
ARROW = ('real_shots', 'impales', 'dislodges', 'retrieved', 'destroyed', 'arrows_after', 'hit_counter_after')
DISTANCE = ('current', 'threshold', 'remaining', 'current_known', 'threshold_known', 'remaining_known',
            'fired_this_turn', 'fired_known', 'relevant', 'resets_at_own_turn_start')
BOUNDARY = ('block', 'draw_requested', 'draw_realized', 'energy', 'heal', 'hp_loss', 'strength', 'dexterity',
            'aim', 'stretch', 'thorns', 'artifact', 'aoe_raw', 'random_budget', 'generated_cards',
            'upgraded_generated', 'free_cards', 'fired_effects', 'unknown_effects', 'complete')
OFFER = ('count_now', 'count_if_taken', 'damage_now_deck', 'damage_if_taken', 'upgraded_damage',
         'upgrade_delta', 'context_current', 'context_acquired', 'context_upgrade', 'complete')
N_HAND = len(MELODY) + len(SELF) + len(SCOPE) + len(QUALITY)
N_PAIR = N_HAND + len(ARROW) + 5
N_OFFER = len(OFFER)
N_ROW = len(DISTANCE) + 2 * len(BOUNDARY)
N_GLOBAL = 2 * len(BOUNDARY)

# Audited bodies have no choice, self damage, random targets or nested card plays.
SIMPLE = ('STRIKE_FOOL', 'DEFEND_FOOL', 'WAH_TOUCH', 'WAH_HAMMER', 'WAH_SWEEP', 'WAH_BLAST', 'WAH_CHO',
          'WAH_KI', 'CHO_READY', 'CHO_BARBS', 'CHO_LIMBS', 'CHO_FIRM', 'FOOLISH_SHOT', 'QUICK_SHOT',
          'HEAVY_SHOT', 'MELODIC_SHOT', 'RAPID_SHOT', 'DIVINE_SHOT', 'SKY_SHOT', 'RHYTHM_STRIKE')
SHOTS = ('FOOLISH_SHOT', 'QUICK_SHOT', 'HEAVY_SHOT', 'MELODIC_SHOT', 'RAPID_SHOT', 'DIVINE_SHOT', 'SKY_SHOT')
OPAQUE = ('SIMPLETON_POWER', 'ECHO_FORM_POWER', 'DUPLICATION_POWER', 'KI_VERSE_POWER', 'MAYHEM_POWER',
          'DOUBLE_DAMAGE_POWER', 'PANACHE_POWER', 'JUGGERNAUT_POWER', 'AFTERIMAGE_POWER', 'RAGE_POWER',
          'ENVENOM_POWER', 'STRANGLE_POWER', 'THOUSAND_CUTS_POWER', 'EXPLOSIVE_ARROWS_POWER')
ENEMY_SAFE = ('STRENGTH_POWER', 'WEAK_POWER', 'VULNERABLE_POWER', 'IMPALED_POWER', 'MINION_POWER')
LISTENERS = ('VIOLENT_CHORD_POWER', 'SONG_PATH_POWER', 'MOTIF_POWER', 'LULLABY_POWER', 'LOST_LUTE_POWER')
THRESHOLDS = {'SHURIKEN': 3, 'KUNAI': 3, 'ORNAMENTAL_FAN': 3, 'LETTER_OPENER': 3, 'KUSARIGAMA': 3,
              'NUNCHAKU': 10, 'TUNING_FORK': 10, 'PEN_NIB': 10, 'HAPPY_FLOWER': 3}
# Filled incrementally only after an oracle gate. A plan is frozen in each checkpoint.
SUPPORT = {'melody': True, 'violent': False, 'song': True, 'motif': False, 'lullaby': True,
           'lost_lute': False, 'offer': False, 'distance': True, 'ready': True, 'boundary': False,
           'arrow': True, 'twine': False, 'explosive': False}


def compile_plan(spec, model=None):
    """Compile once; freeze the id binding and exact source/table hashes with the checkpoint.

    Existing descriptor models supply their OWN rows. Never refresh an old effect table implicitly.
    """
    from .effects import load_tables, table_hash, vocab_hash
    tables = load_tables()
    rec = spec.effects if model is None else (model.effects_record() if model.inputs_effects else None)
    if rec and rec['descriptor_version'] != 7:
        raise ValueError('inputs v4 require descriptor v7; refresh explicitly before transplant-v4')
    hashes = {}
    compact = {}
    for kind in ('cards', 'powers', 'relics'):
        n = spec.vocab[kind]
        if rec and rec['kinds'][kind]['vocab_hash'] != vocab_hash(tables.vocab[kind][:n]):
            raise ValueError(f'v4 {kind} vocabulary mismatch')
        if model is not None and model.inputs_effects:
            rows = getattr(model, 'eff_rows_' + kind).detach().cpu().numpy()
            text = getattr(model, 'eff_text_' + kind).detach().cpu().numpy()
        else:
            rows, text = tables.rows[kind][:n], tables.text[kind][:n]
        hashes[kind] = table_hash(rows, text)
        fields = (rec or tables.layout)['fields']
        selected = {'cards': ('WAH_SYMPHONY',), 'powers': LISTENERS, 'relics': tuple(THRESHOLDS)}[kind]
        compact[kind] = {name: {f: int(rows[tables.vocab[kind].index(name), fields.index(f)])
                            for f in ('c0.amount', 'c0.freq_n', 'c1.amount', 'c1.amount_upg')}
                         for name in selected if name in tables.vocab[kind][:spec.vocab[kind]]}
        if rec and hashes[kind] != rec['kinds'][kind]['hash']:
            raise ValueError(f'v4 {kind} descriptor hash mismatch')
    names = {k: tables.vocab[k][:spec.vocab[k]] for k in ('cards', 'powers', 'relics')}
    src = hashlib.sha256(__import__('pathlib').Path(__file__).read_bytes()).hexdigest()
    return {'version': 1, 'semantic_revision': '2026-11-16-stage2', 'unknown_reasons': ['unsupported_body','opaque_chain','enemy_modifier','terminal_uncertainty','missing_counter','hidden_payload','not_measured'], 'support': dict(SUPPORT), 'names': names, 'table_hashes': hashes, 'masked_reasons': {
                'violent':'one combined-damage mismatch on held-out ab-09; source attribution unverified',
                'motif':'insufficient isolated real-state oracle coverage',
                'lost_lute':'requested callback not observable separately from nested descendants',
                'offer':'acquisition and smith transition oracle not established',
                'boundary':'natural next-start deltas do not isolate source commands',
                'pen_nib':'26 counter mismatches in 3333 development transitions',
                'ready_other':'Tender contamination or missing isolated effect oracle',
                'twine':'independent block attribution oracle absent',
                'explosive':'independent impale AoE oracle absent'},
            'oracle': {
                'development': {'games':512,'decisions':184630,'legal_plays':462093,
                    'melody':[152611,152611], 'block':[145379,145379], 'arrow':[92101,92101],
                    'nunchaku':[3430,3430], 'tuning_fork':[3729,3729]},
                'holdout': {'games':512,'decisions':186080,'legal_plays':465078,
                    'melody':[153726,153726], 'block':[146629,146629], 'arrow':[90228,90228],
                    'nunchaku':[3013,3013], 'tuning_fork':[3505,3505]},
                'source_ledger':False},
            'adapter_sha256': src, 'rules': compact, 'thresholds': dict(THRESHOLDS), 'columns': {k: list(v) for k, v in
                dict(melody=MELODY, self=SELF, scope=SCOPE, quality=QUALITY, arrow=ARROW,
                     distance=DISTANCE, boundary=BOUNDARY, offer=OFFER).items()}}


def _log(x):
    return x.sign() * torch.log1p(x.abs())


def normalize(raw, names):
    """Amounts use symlog; booleans and validity bits stay literal 0/1."""
    keep = [i for i,n in enumerate(names) if n.startswith(('gain_', 'post_', 'complete', 'context_'))
            or n.endswith('_known') or n in ('completes','relevant','resets_at_own_turn_start','fired_known')]
    out = _log(raw)
    if keep:
        out[..., keep] = raw[..., keep]
    return out


def _gather(rows, index):
    return rows.gather(1, index.long().clamp(0, rows.shape[1] - 1).unsqueeze(-1).expand(-1, -1, rows.shape[-1]))


class Resolved(nn.Module):
    def __init__(self, spec):
        super().__init__()
        self.spec = spec
        plan = spec.resolved_v4
        expected = {k: list(v) for k, v in dict(melody=MELODY, self=SELF, scope=SCOPE, quality=QUALITY,
                   arrow=ARROW, distance=DISTANCE, boundary=BOUNDARY, offer=OFFER).items()}
        if plan.get('version') != 1 or plan.get('columns') != expected:
            raise ValueError('unknown resolved v4 schema')
        self.support = dict(plan['support'])
        self.rules = plan['rules']
        self.names = plan['names']
        self.ids = {k: {n: i for i, n in enumerate(v)} for k, v in self.names.items()}
        for kind, required in (('cards',SIMPLE+('WAH_SYMPHONY',)),('powers',LISTENERS),('relics',tuple(THRESHOLDS))):
            missing=set(required)-set(self.ids[kind])
            if missing:
                raise ValueError(f'v4 missing required {kind}: {sorted(missing)}')
        ctags = spec.enum_names['CardTag']
        tags = torch.tensor(spec.card_tags, dtype=torch.int64)[:, spec.cols['card_tags']['tag_mask']]
        self.register_buffer('tags', torch.stack([((tags >> ctags.index(t)) & 1) for t in ('Wah', 'Cho', 'Ki')], -1))
        for label, names, kind in [('simple', SIMPLE, 'cards'), ('shots', SHOTS, 'cards'),
                                   ('opaque', OPAQUE, 'powers'), ('enemy_safe', ENEMY_SAFE, 'powers'),
                ('terminal_relic', ('LETTER_OPENER','KUSARIGAMA','CHARONS_ASHES','NECRONOMICON','UNCEASING_TOP',
                                    'PRISMATIC_GEM','TWINE','THE_BOOT','FORGOTTEN_SOUL'), 'relics'),
                ('block_relic', ('DAUGHTER_OF_THE_WIND','INTIMIDATING_HELMET','ORNAMENTAL_FAN','TUNING_FORK','TWINE'), 'relics')]:
            table = torch.zeros(spec.vocab[kind], dtype=torch.bool)
            for n in names:
                if n in self.ids[kind]:
                    table[self.ids[kind][n]] = True
            self.register_buffer(label, table)
        self.act = {n: i for i, n in enumerate(spec.enum_names['RunActionKind'])}
        self.target = {n: i for i, n in enumerate(spec.enum_names['TargetType'])}

    def amount(self, x, name):
        p, c = x['powers_player'], self.spec.cols['powers_player']
        return (p[..., c['amount']] * (p[..., c['power_id']] == self.ids['powers'].get(name, -1))).sum(1).float()

    def owns(self, x, name):
        r, c = x['relics'], self.spec.cols['relics']
        return ((r[..., c['relic_id']] == self.ids['relics'].get(name, -1)) & (r[..., c['used_up']] == 0)).any(1)

    def melody_features(self, x):
        c = self.spec.cols
        h, a, g = x['hand'], x['arrows'], x['global_i']
        ids = h[..., c['hand']['card_id']].long()
        tag = self.tags[ids].bool()
        old = a[:, [c['arrows']['melody_' + k] for k in ('wah', 'cho', 'ki')]].bool()
        post = old[:, None] | tag
        fresh = tag & ~old[:, None]
        complete = post.all(-1) & ~old.all(-1)[:, None]
        active = (g[:, c['global_i']['is_combat']] == 1) & (g[:, c['global_i']['phase']] == self.spec.enum_names['RunPhase'].index('Combat'))
        pids = x['powers_player'][..., c['powers_player']['power_id']].long()
        epids = x['enemy_powers'][..., c['enemy_powers']['power_id']].long()
        e = x['enemies']; live = e[..., c['enemies']['present']] != 0
        # No post-action filtering: every guard depends only on the public pre-decision observation.
        safe = active[:, None] & self.simple[ids] & (ids != 0)
        safe &= (h[..., c['hand']['enchant_id']] == 0) & (h[..., c['hand']['affliction_id']] == 0)
        safe &= ~self.opaque[pids].any(1)[:, None]
        safe &= ~(epids.ne(0) & ~self.enemy_safe[epids]).any((1, 2))[:, None]
        safe &= (g[:, c['global_i']['relic_n']] <= x['relics'].shape[1])[:, None]
        safe &= ~(pids.ne(0).all(1))[:, None]
        # Relics with damage/nested play can terminate the combat before CardPlayFinished.
        rid=x['relics'][...,c['relics']['relic_id']].long()
        bad_relic=self.terminal_relic[rid].any(1)
        safe &= ~bad_relic[:, None]
        vc = self.amount(x, 'VIOLENT_CHORD_POWER')[:, None] * fresh[..., 0]
        hits = x['hand_calc'][..., c['hand_calc']['hits_preview']].float().clamp_min(1)
        # Wah Blast uses its own conditional hit loop; preview hits is incomplete for it.
        blast = ids == self.ids['cards'].get('WAH_BLAST', -1)
        hits = torch.where(blast, torch.where(old[:, 1:].any(-1, keepdim=True), 2., 1.), hits)
        shot = self.shots[ids] & (a[:, c['arrows']['retrieved']] > 0)[:, None]
        hits = torch.where(self.shots[ids] & ~shot, 0., hits)
        damage = x['hand_dmg'].float().clamp_min(0) * hits[..., None]
        hpblock = (e[..., c['enemies']['hp']] + e[..., c['enemies']['block']]).float()
        safe &= ((damage + vc[..., None] < hpblock[:, None]) | ~live[:, None]).all(-1)
        safe &= live.any(1)[:, None] & (g[:, c['global_i']['hp']] > 0)[:, None]
        # Lost Lute can change the finished history; its request remains a separately masked adapter.
        request_safe=safe.clone()
        safe &= (self.amount(x, 'LOST_LUTE_POWER') == 0)[:, None]
        safe &= self.support['melody']
        m = torch.cat([fresh, post, complete[..., None]], -1).float() * safe[..., None]
        extra = h.new_zeros((*ids.shape, len(SELF)), dtype=torch.float32)
        scope = h.new_zeros((*ids.shape, len(SCOPE)), dtype=torch.float32)
        q = h.new_zeros((*ids.shape, len(QUALITY)), dtype=torch.float32)
        q[..., 0] = safe
        if self.support['violent']:
            scope[..., 0] = vc * safe
        if self.support['song']:
            extra[..., 0] = self.amount(x, 'SONG_PATH_POWER')[:, None] * fresh[..., 1] * safe
        # Family switches are frozen by the measured support manifest.
        if self.support['lullaby']:
            extra[..., 0] += self.amount(x, 'LULLABY_POWER')[:, None] * complete * safe
        if self.support['motif']:
            extra[..., 1] = self.amount(x, 'MOTIF_POWER')[:, None] * fresh.sum(-1) * safe
            supply=g[:,c['global_i']['draw_n']]+g[:,c['global_i']['discard_n']]
            capacity=(11-g[:,c['global_i']['hand_n']]).clamp_min(0)
            extra[...,2]=torch.minimum(extra[...,1],torch.minimum(supply,capacity)[:,None])
            extra[...,2]*=self.amount(x,'NO_DRAW_POWER').eq(0)[:,None]

        if self.support['lost_lute']:
            extra[..., 13] = self.amount(x, 'LOST_LUTE_POWER')[:, None] * fresh.sum(-1) * request_safe
        block_safe = safe & ~self.block_relic[rid].any(1)[:,None]
        song_proc = fresh[...,1] & self.amount(x,'SONG_PATH_POWER').ne(0)[:,None] & self.support['song']
        lullaby_proc = complete & self.amount(x,'LULLABY_POWER').ne(0)[:,None] & self.support['lullaby']
        extra[...,14] = (((vc != 0) & self.support['violent']).float() * safe
                         + (song_proc.float() + lullaby_proc.float()) * block_safe
                         + (extra[...,1] != 0).float())
        # Full resolution is deliberately never claimed in this narrow package.
        unknown=(~safe & ids.ne(0) & active[:, None]).float()
        for family,power in (('violent','VIOLENT_CHORD_POWER'),('motif','MOTIF_POWER'),('lullaby','LULLABY_POWER'),('lost_lute','LOST_LUTE_POWER')):
            if not self.support[family]:
                unknown += self.amount(x,power).gt(0)[:,None] * fresh.any(-1)
        extra[..., 15] = unknown * active[:,None] * ids.ne(0)
        block_safe = safe & ~self.block_relic[rid].any(1)[:,None]
        q[..., 3] = block_safe & ((self.amount(x, 'LULLABY_POWER') == 0) | self.support['lullaby'])[:, None]
        # Per-target HP attribution is not implemented: raw damage budget has no HP-complete claim.
        q[..., 2] = 0
        if not self.support['song']:
            q[..., 3] *= self.amount(x, 'SONG_PATH_POWER').eq(0)[:, None]
        extra[..., 0] *= block_safe
        return m, extra, scope, q, safe, hits

    def ready_features(self, x, safe):
        """Additional effects of one audited play; Pen Nib remains in hand_dmg only."""
        c=self.spec.cols; h=x['hand']; B,H=h.shape[:2]
        se=h.new_zeros((B,H,len(SELF)),dtype=torch.float32)
        sc=h.new_zeros((B,H,len(SCOPE)),dtype=torch.float32)
        if not self.support['ready']:
            return se,sc
        attack=h[...,c['hand']['type']].eq(self.spec.enum_names['CardType'].index('Attack'))
        skill=h[...,c['hand']['type']].eq(self.spec.enum_names['CardType'].index('Skill'))
        rl=x['relics'];rc=c['relics']
        for name,typ,col,scope in (('SHURIKEN',attack,'strength',False),('KUNAI',attack,'dexterity',False),
                ('ORNAMENTAL_FAN',attack,'block',False),('NUNCHAKU',attack,'energy',False),
                ('TUNING_FORK',skill,'block',False),('LETTER_OPENER',skill,'aoe_raw_per_enemy',True),
                ('KUSARIGAMA',attack,'random_damage_budget',True)):
            if name != 'NUNCHAKU':
                continue  # other effect adapters failed / lack individual oracle coverage
            found=rl[...,rc['relic_id']].eq(self.ids['relics'][name]) & rl[...,rc['used_up']].eq(0)
            if name in ('NUNCHAKU','TUNING_FORK'):
                ready=rl[...,rc['counter']].eq(self.spec.resolved_v4['thresholds'][name]-1)
            else:
                ready=rl[...,rc['status']].eq(self.spec.enum_names['RelicStatus'].index('Active'))
            proc=(found & ready).any(1)[:,None] & typ & safe
            amount=self.rules['relics'][name]['c0.amount']
            (sc if scope else se)[...,(SCOPE if scope else SELF).index(col)]+=amount*proc
            se[...,SELF.index('fired_effects')]+=proc
            if name=='KUSARIGAMA':sc[...,2]+=proc
        return se,sc

    def offer_features(self, x):
        c = self.spec.cols; ca = x['cand']; B, C = ca.shape[:2]
        out = ca.new_zeros((B, C, N_OFFER), dtype=torch.float32)
        if not self.support['offer']:
            return out
        dk = x['deck']; ids = dk[..., c['deck']['card_id']].long()
        count = self.tags[ids].any(-1).sum(1).float()[:, None]
        kind = ca[..., c['cand']['kind']]; oi = ca[..., c['cand']['option_index']]
        cid = ca[..., c['cand']['card_id']]
        up = torch.zeros_like(cid)
        ok = torch.zeros_like(cid, dtype=torch.bool)
        for action, buf in (('TakeRewardCard', 'reward_choices'), ('PickRewardCard', 'card_reward'), ('BuyEntry', 'shop')):
            rows = _gather(x[buf], oi)
            sc = c[buf]; is_action = kind == self.act[action]
            if buf == 'shop':
                categories = self.spec.enum_names['ShopCategory']
                is_action &= (rows[..., sc['category']] == categories.index('card')) | (rows[..., sc['category']] == categories.index('colorless_card'))
            up = torch.where(is_action, rows[..., sc['upgrade']], up)
            ok |= is_action
        u = up.clamp(0, 1).float()
        known = ok & cid.eq(self.ids['cards'].get('WAH_SYMPHONY', -1))
        known &= (x['global_i'][:, c['global_i']['deck_n']] == ids.ne(0).sum(1))[:, None]
        out[..., 0] = count; out[..., 1] = count + 1
        rule = self.rules['cards']['WAH_SYMPHONY']
        base, mult, upgraded = rule['c0.amount'], rule['c1.amount'], rule['c1.amount_upg']
        out[..., 2] = base + (mult + (upgraded-mult)*u)*count
        out[..., 3] = base + (mult + (upgraded-mult)*u)*(count+1)
        out[..., 4] = base + upgraded*(count+1)
        out[..., 5] = out[..., 4] - out[..., 3]
        out[..., 6:8] = 1  # both explicitly labelled hypothetical scenarios in one row
        out[..., 9] = known
        return out * known[..., None]

    def arrow_features(self, x, safe, hits):
        """Old arrows receive powered hits first; one new arrow is impaled afterwards.
        A hidden destroy marker or any lethal/secondary attack excludes the row.
        """
        c=self.spec.cols;h=x['hand'];B,H=h.shape[:2];E=x['enemies'].shape[1]
        out=h.new_zeros((B,H,E,len(ARROW)),dtype=torch.float32)
        known=torch.zeros((B,H,E),dtype=torch.bool,device=h.device)
        if not self.support['arrow']:
            return out,known
        ids=h[...,c['hand']['card_id']].long()
        target=h[...,c['hand']['target']].eq(self.target['AnyEnemy'])
        ready=x['arrows'][:,c['arrows']['retrieved']].float()
        shot=self.shots[ids] & ready.gt(0)[:,None]
        live=x['enemies'][...,c['enemies']['present']].ne(0)
        known=safe[...,None] & target[...,None] & live[:,None]
        # Quietus markers are deliberately unavailable. Even if this shot would not
        # consume Quietus, old marked arrows cannot be distinguished after it ends.
        known &= self.amount(x,'QUIETUS_POWER').eq(0)[:,None,None]
        known &= self.amount(x,'YAH_POWER').eq(0)[:,None,None]
        # No old destroyed slots: conservative observable evidence against prior Quietus.
        known &= x['arrows'][:,c['arrows']['destroyed']].eq(0)[:,None,None]
        ea=x['enemy_arrows'];n=ea[...,c['enemy_arrows']['impaled_arrows']].float()
        counter=ea[...,c['enemy_arrows']['hit_counter']].float()
        known &= ((n==0) | ((counter>=1)&(counter<=3)))[:,None]
        dis=torch.minimum(n[:,None], torch.floor((hits[...,None]+3-counter[:,None])/3).clamp_min(0))
        dis=torch.where(n[:,None]>0,dis,0)
        left=n[:,None]-dis
        after_counter=torch.where(left>0,(counter[:,None]-hits[...,None]-1).remainder(3)+1,
                                  torch.where(shot[...,None],3.,0.))
        out[...,0]=shot[...,None];out[...,1]=shot[...,None]
        out[...,2]=dis;out[...,3]=dis
        out[...,5]=left+shot[...,None];out[...,6]=after_counter
        out*=known[...,None]
        return out,known

    def listener_features(self, x):
        """One compact summary per source row; full K-clause detail is in the manifest.
        Projection amounts are conditional on reaching that boundary with these modifiers.
        """
        c = self.spec.cols; g=x['global_i']; B=g.shape[0]
        combat=(g[:,c['global_i']['is_combat']]==1).float()
        rl=x['relics']; pr=x['powers_player']; rc=c['relics']; pc=c['powers_player']
        rid=rl[...,rc['relic_id']]; pid=pr[...,pc['power_id']]; amt=pr[...,pc['amount']].float()
        relic=amt.new_zeros((B,rl.shape[1],N_ROW)); power=amt.new_zeros((B,pr.shape[1],N_ROW))
        if self.support['distance']:
            for name, threshold in self.spec.resolved_v4['thresholds'].items():
                if name == 'PEN_NIB':
                    continue  # branch oracle failed: 26/3333 transitions; keep the entire adapter masked
                mask=rid.eq(self.ids['relics'].get(name,-1)) & rl[...,rc['used_up']].eq(0)
                count=rl[...,rc['counter']].float()
                active=rl[...,rc['status']].eq(self.spec.enum_names['RelicStatus'].index('Active'))
                three=name in ('SHURIKEN','KUNAI','ORNAMENTAL_FAN','LETTER_OPENER','KUSARIGAMA')
                known=mask & (active if three else (count>=0))
                current=torch.where(active,2.,0.) if three else count.remainder(threshold)
                remaining=threshold-current
                relic[...,0]+=current*known;relic[...,1]+=threshold*mask;relic[...,2]+=remaining*known
                relic[...,3]+=known;relic[...,4]+=mask;relic[...,5]+=known;relic[...,8]+=mask
                relic[...,9]+=mask & three
            for name in ('ENCORE_POWER','SLOTH_POWER','PANACHE_POWER','TENDER_POWER'):
                mask=pid.eq(self.ids['powers'].get(name,-1))
                # Encore/Panache show remaining; Sloth/Tender show plays made.
                remaining=amt.clamp_min(0)
                power[...,8]+=mask;power[...,9]+=mask
                if name in ('SLOTH_POWER','TENDER_POWER'):
                    power[...,0]+=amt*mask;power[...,3]+=mask
                else:
                    power[...,2]+=remaining*mask;power[...,5]+=mask
                if name=='PANACHE_POWER':
                    power[...,0]+=(5-remaining)*mask;power[...,1]+=5*mask
                    power[...,3]+=mask;power[...,4]+=mask
        br=relic[...,len(DISTANCE):].reshape(B,rl.shape[1],2,len(BOUNDARY))
        bp=power[...,len(DISTANCE):].reshape(B,pr.shape[1],2,len(BOUNDARY))
        if self.support['boundary']:
            def put(name,stage,col,values):
                mask=pid.eq(self.ids['powers'].get(name,-1))
                bp[:,:,stage,BOUNDARY.index(col)]+=values*mask
                bp[:,:,stage,17]+=mask;bp[:,:,stage,19]+=mask
            for name,stage,col in (('PLATING_POWER',0,'block'),('RITUAL_POWER',0,'strength'),
                    ('ENERGY_NEXT_TURN_POWER',1,'energy'),('DRAW_CARDS_NEXT_TURN_POWER',1,'draw_requested'),
                    ('ENNUI_POWER',1,'draw_requested'),('HIDDEN_ROOTS_POWER',1,'stretch'),
                    ('ARCHERY_POWER',1,'aim'),('MYTHIC_FORM_POWER',1,'generated_cards'),
                    ('BLOCK_NEXT_TURN_POWER',1,'block')):
                put(name,stage,col,amt)
            for name,col in (('RADIANCE_POWER','energy'),('CLARITY_POWER','draw_requested')):
                put(name,1,col,torch.ones_like(amt))
            put('TUNE_POWER',0,'free_cards',amt*x['arrows'][:,c['arrows']['melody_ki']][:,None])
            myth=pid.eq(self.ids['powers'].get('MYTHIC_FORM_POWER',-1))
            bp[:,:,1,15]=torch.minimum(amt,x['arrows'][:,c['arrows']['mythic_form_upgraded']][:,None])*myth
            for name,stage,col,value in (('STORYTELLER',0,'aim',3),('ORICHALCUM',0,'block',6)):
                mask=rid.eq(self.ids['relics'].get(name,-1)) & rl[...,rc['used_up']].eq(0)
                if name=='ORICHALCUM': mask &= g[:,c['global_i']['block']].eq(0)[:,None]
                br[:,:,stage,BOUNDARY.index(col)]=value*mask; br[:,:,stage,17]+=mask;br[:,:,stage,19]+=mask
            # Hidden payloads explicitly invalidate the relevant row, never amount-as-block.
            for name in ('TORIC_TOUGHNESS_POWER','ENNUI_POWER'):
                mask=pid.eq(self.ids['powers'].get(name,-1));bp[:,:,1,18]+=mask;bp[:,:,1,19]*=~mask
            # Realized draws share capacity and supply. Individual modifiers never claim it.
            draw_rows=bp[:,:,1,1].ne(0); bp[:,:,1,19]*=~draw_rows
        total=br.sum(1)+bp.sum(1)
        total[...,19]=0  # no promise about all other boundary listeners / enemy mutations
        relic*=combat[:,None,None];power*=combat[:,None,None];total*=combat[:,None,None]
        return relic,power,total.flatten(1)

    def forward(self, x):
        c = self.spec.cols; B, H = x['hand'].shape[:2]; C = x['cand'].shape[1]
        m, se, sc, q, safe, hits = self.melody_features(x)
        ready_se,ready_sc=self.ready_features(x,safe)
        se=se+ready_se;sc=sc+ready_sc
        hand_raw = torch.cat([m, se, sc, q], -1)
        pair = x['hand'].new_zeros((B, C, N_PAIR), dtype=torch.float32)
        ca = x['cand']; hs = ca[..., c['cand']['hand_slot']]
        valid = (ca[..., c['cand']['kind']] == self.act['PlayCard']) & (hs >= 0) & (hs < H)
        valid &= torch.arange(C, device=ca.device)[None] < x['cand_n'][:, None]
        pair[..., :N_HAND] = _gather(hand_raw, hs)
        arrows,arrow_known=self.arrow_features(x,safe,hits)
        ts=ca[...,c['cand']['target_slot']].long()
        ar=arrows[torch.arange(B,device=ca.device)[:,None],hs.long().clamp(0,H-1),ts.clamp(0,arrows.shape[2]-1)]
        ar_known=arrow_known[torch.arange(B,device=ca.device)[:,None],hs.long().clamp(0,H-1),ts.clamp(0,arrows.shape[2]-1)] & ts.ge(0)
        pair[...,N_HAND:N_HAND+len(ARROW)]=ar*ar_known[...,None]
        pair[...,len(MELODY)+len(SELF)+len(SCOPE)+1]=ar_known
        tg = _gather(x['hand'], hs)[..., c['hand']['target']]
        for k, n in enumerate(('Self', 'AnyEnemy', 'AllEnemies', 'RandomEnemy', 'None')):
            pair[..., -5+k] = tg == self.target[n]
        pair *= valid[..., None]
        relic, power, glob = self.listener_features(x)
        return {'hand': normalize(hand_raw, MELODY+SELF+SCOPE+QUALITY),
                'pair': normalize(pair, MELODY+SELF+SCOPE+QUALITY+ARROW+('context_self','context_single','context_all','context_random','context_none')),
                'offer': normalize(self.offer_features(x), OFFER),
                'relic': normalize(relic, DISTANCE+BOUNDARY+BOUNDARY),
                'power': normalize(power, DISTANCE+BOUNDARY+BOUNDARY),
                'global': normalize(glob, BOUNDARY+BOUNDARY),
                'raw_hand': hand_raw, 'raw_pair': pair, 'melody': m, 'self_extra': se, 'scope_extra': sc,
                'arrow': arrows, 'quality': q, 'distance_relic': relic[...,:len(DISTANCE)],
                'distance_power': power[...,:len(DISTANCE)],
                'boundary_relic': relic[...,len(DISTANCE):].reshape(B,-1,2,len(BOUNDARY)),
                'boundary_power': power[...,len(DISTANCE):].reshape(B,-1,2,len(BOUNDARY)),
                'boundary_total': glob.reshape(B,2,len(BOUNDARY))}
