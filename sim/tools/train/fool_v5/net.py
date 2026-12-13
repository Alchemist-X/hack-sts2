"""FoolNetV5: Decoupled Dual-Critic Entity-Cross-Attention + Candidate-Self-Attention Network.

Architecture directly modeled on hack-balatro RL v4.3, redesigned cleanly for STS2 Fool:
  - Zero pre-attention crushing: Global + 10 Hand + 6 Enemies + 20 Relics + 16 Powers + 4 Potions
    (57 tokens) interact through 2 Pre-Norm SDPA Self-Attention blocks.
  - FiLM-conditioned Candidate Encoder gathers contextualized (Hand, Target, Potion) tokens plus
    explicit Fool tactical/screen features, runs Cand -> Entity Cross-Attention (1 SDPA block),
    then Comparative Cand <-> Cand Self-Attention (2 SDPA blocks).
  - Bounded Soft-Capped Policy Head (15.0 * tanh(raw / 15.0), orthogonal gain=0.01) eliminates
    STS2's historical -890 non-combat logit collapse.
  - Strictly Decoupled Dual-Critic (.detach() firewall, own global ResBlocks + raw pools) with
    value_head (Huber) + win_prob_head (unbiased complete-episode BCE).
  - Dense Actor Aux Head (3 outputs: Act Boss Clear BCE, Remaining Progress, Next-Floor HP Frac).
  - Split forwards (forward_logits / forward_win_logit / forward_full), branchless safe masks,
    100% torch.compile & SDPA friendly.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
import torch
import torch.nn as nn
import torch.nn.functional as F

from .pack import (
    GLOBAL_F_DIM,
    HAND_F_DIM,
    ENEMY_F_DIM,
    RELIC_F_DIM,
    POWER_F_DIM,
    POTION_F_DIM,
    CAND_F_DIM,
    MAX_HAND,
    MAX_ENEMIES,
    MAX_RELICS,
    MAX_POWERS,
    MAX_POTIONS,
)


@dataclass
class FoolNetConfig:
    n_cards: int = 719
    n_relics: int = 316
    n_potions: int = 69
    n_powers: int = 286
    n_monsters: int = 115
    n_encounters: int = 91
    n_events: int = 73
    n_acts: int = 8

    global_f_dim: int = GLOBAL_F_DIM
    global_base_ln_dim: int = GLOBAL_F_DIM  # preserved for zero-diff future extensions!
    hand_f_dim: int = HAND_F_DIM
    enemy_f_dim: int = ENEMY_F_DIM
    relic_f_dim: int = RELIC_F_DIM
    power_f_dim: int = POWER_F_DIM
    potion_f_dim: int = POTION_F_DIM
    cand_f_dim: int = CAND_F_DIM

    d_model: int = 256
    num_heads: int = 8
    num_entity_layers: int = 2
    num_cand_layers: int = 2
    logit_softcap: float = 15.0
    decouple_value: bool = True
    use_dual_critic: bool = True
    use_aux_heads: bool = True

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "FoolNetConfig":
        valid = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


def _ortho_init(module: nn.Linear, gain: float = 1.0) -> None:
    nn.init.orthogonal_(module.weight, gain=gain)
    if module.bias is not None:
        nn.init.zeros_(module.bias)


class ResBlock(nn.Module):
    def __init__(self, d: int):
        super().__init__()
        self.norm = nn.LayerNorm(d)
        self.fc1 = nn.Linear(d, d * 2)
        self.fc2 = nn.Linear(d * 2, d)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + self.fc2(F.silu(self.fc1(self.norm(x))))


class SelfAttnBlock(nn.Module):
    """Pre-Norm Multi-Head Self-Attention using fused PyTorch SDPA (branchless safe mask)."""

    def __init__(self, d_model: int, num_heads: int):
        super().__init__()
        assert d_model % num_heads == 0
        self.d_model = d_model
        self.num_heads = num_heads
        self.head_dim = d_model // num_heads
        self.norm1 = nn.LayerNorm(d_model)
        self.qkv = nn.Linear(d_model, d_model * 3, bias=False)
        self.proj = nn.Linear(d_model, d_model)
        self.norm2 = nn.LayerNorm(d_model)
        self.ff1 = nn.Linear(d_model, d_model * 2)
        self.ff2 = nn.Linear(d_model * 2, d_model)

    def forward(self, x: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        """x: (B, L, D), mask: (B, L) bool (True = valid)."""
        B, L, D = x.shape
        has_any = mask.any(dim=1, keepdim=True)  # (B, 1)
        col0 = torch.zeros_like(mask)
        col0[:, 0] = True
        safe_mask = mask | ((~has_any) & col0)  # always >= 1 True key -> zero NaN

        h = self.norm1(x)
        qkv = self.qkv(h).view(B, L, 3, self.num_heads, self.head_dim)
        q, k, v = qkv.unbind(dim=2)
        q = q.transpose(1, 2)  # (B, H, L, hd)
        k = k.transpose(1, 2)
        v = v.transpose(1, 2)

        attn_mask = safe_mask[:, None, None, :]  # (B, 1, 1, L) bool
        out = F.scaled_dot_product_attention(q, k, v, attn_mask=attn_mask)
        out = out.transpose(1, 2).contiguous().view(B, L, D)
        gate = mask.unsqueeze(-1).to(x.dtype)
        x = x + self.proj(out) * gate
        x = x + self.ff2(F.silu(self.ff1(self.norm2(x)))) * gate
        return x


class CrossAttnBlock(nn.Module):
    """Pre-Norm Cross-Attention (Q = candidates, KV = entity context) using fused SDPA."""

    def __init__(self, d_model: int, num_heads: int):
        super().__init__()
        assert d_model % num_heads == 0
        self.d_model = d_model
        self.num_heads = num_heads
        self.head_dim = d_model // num_heads
        self.norm_q = nn.LayerNorm(d_model)
        self.norm_kv = nn.LayerNorm(d_model)
        self.q_proj = nn.Linear(d_model, d_model, bias=False)
        self.kv_proj = nn.Linear(d_model, d_model * 2, bias=False)
        self.out_proj = nn.Linear(d_model, d_model)
        self.norm2 = nn.LayerNorm(d_model)
        self.ff1 = nn.Linear(d_model, d_model * 2)
        self.ff2 = nn.Linear(d_model * 2, d_model)

    def forward(self, q_in: torch.Tensor, kv_in: torch.Tensor, q_mask: torch.Tensor, kv_mask: torch.Tensor) -> torch.Tensor:
        """q_in: (B, K, D), kv_in: (B, M, D), q_mask: (B, K) bool, kv_mask: (B, M) bool."""
        B, K, D = q_in.shape
        M = kv_in.shape[1]
        has_kv = kv_mask.any(dim=1, keepdim=True)
        col0 = torch.zeros_like(kv_mask)
        col0[:, 0] = True
        safe_kv = kv_mask | ((~has_kv) & col0)

        q = self.q_proj(self.norm_q(q_in)).view(B, K, self.num_heads, self.head_dim).transpose(1, 2)
        kv = self.kv_proj(self.norm_kv(kv_in)).view(B, M, 2, self.num_heads, self.head_dim)
        k, v = kv.unbind(dim=2)
        k = k.transpose(1, 2)
        v = v.transpose(1, 2)

        attn_mask = safe_kv[:, None, None, :]  # (B, 1, 1, M)
        out = F.scaled_dot_product_attention(q, k, v, attn_mask=attn_mask)
        out = out.transpose(1, 2).contiguous().view(B, K, D)
        gate = (q_mask & has_kv).unsqueeze(-1).to(q_in.dtype)
        x = q_in + self.out_proj(out) * gate
        x = x + self.ff2(F.silu(self.ff1(self.norm2(x)))) * q_mask.unsqueeze(-1).to(q_in.dtype)
        return x


def _masked_mean_max(x: torch.Tensor, mask: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    """Branchless masked mean and max over dim=1. x: (B, L, D), mask: (B, L) bool."""
    mf = mask.unsqueeze(-1).to(x.dtype)
    denom = mf.sum(dim=1).clamp(min=1.0)
    mean = (x * mf).sum(dim=1) / denom
    has_any = mask.any(dim=1, keepdim=True)  # (B, 1)
    neg_inf = torch.finfo(x.dtype).min
    mx = x.masked_fill(~mask.unsqueeze(-1), neg_inf).max(dim=1).values
    mx = torch.where(has_any, mx, torch.zeros_like(mx))
    return mean, mx


class FoolNetV5(nn.Module):
    """Decoupled Dual-Critic Entity-Cross-Attention Network for STS2 Fool."""

    def __init__(self, cfg: FoolNetConfig):
        super().__init__()
        self.cfg = cfg
        d = cfg.d_model
        H = cfg.num_heads

        # --- Shared item / categorical embeddings (Actor side; detached before entering Critic) ---
        self.card_emb = nn.Embedding(cfg.n_cards, 48, padding_idx=0)
        self.relic_emb = nn.Embedding(cfg.n_relics, 32, padding_idx=0)
        self.power_emb = nn.Embedding(cfg.n_powers, 32, padding_idx=0)
        self.potion_emb = nn.Embedding(cfg.n_potions, 24, padding_idx=0)
        self.monster_emb = nn.Embedding(cfg.n_monsters, 32, padding_idx=0)
        self.encounter_emb = nn.Embedding(cfg.n_encounters, 24, padding_idx=0)
        self.event_emb = nn.Embedding(cfg.n_events, 16, padding_idx=0)
        self.act_emb = nn.Embedding(max(8, cfg.n_acts), 8, padding_idx=0)
        self.prompt_kind_emb = nn.Embedding(16, 12, padding_idx=0)
        self.prompt_site_emb = nn.Embedding(128, 16, padding_idx=0)
        self.room_type_emb = nn.Embedding(10, 8, padding_idx=0)
        self.kind_emb = nn.Embedding(24, 24)
        self.potion_to_aux = nn.Linear(24, 32, bias=False)

        # Global scalar + ID dim = global_f_dim + (8 + 24 + 24 + 16 + 16 + 12 + 16 + 8 = 124)
        self.global_id_emb_dim = 8 + 24 + 24 + 16 + 16 + 12 + 16 + 8
        g_in_dim = cfg.global_f_dim + self.global_id_emb_dim

        # --- Actor Global Trunk ---
        self.global_in_norm = nn.LayerNorm(cfg.global_base_ln_dim)
        self.global_in = nn.Linear(g_in_dim, d)
        self.global_blocks = nn.Sequential(ResBlock(d), ResBlock(d))

        # --- Entity Projections (57 tokens: 1 global + 10 hand + 6 enemy + 20 relic + 16 power + 4 potion) ---
        self.entity_type_emb = nn.Parameter(torch.randn(1, 6, d) * 0.02)  # 0=global,1=hand,2=enemy,3=relic,4=power,5=potion
        self.hand_proj = nn.Linear(48 + cfg.hand_f_dim, d)
        self.enemy_proj = nn.Linear(32 + cfg.enemy_f_dim, d)
        self.relic_proj = nn.Linear(32 + cfg.relic_f_dim, d)
        self.power_proj = nn.Linear(32 + cfg.power_f_dim, d)
        self.potion_proj = nn.Linear(24 + cfg.potion_f_dim, d)

        self.entity_layers = nn.ModuleList([SelfAttnBlock(d, H) for _ in range(cfg.num_entity_layers)])

        # --- Candidate Encoder + FiLM + Cross-Attn + Comparative Self-Attn ---
        # Candidate raw = kind(24) + card(48) + aux(32) + cand_f(44) = 148
        self.cand_in = nn.Linear(24 + 48 + 32 + cfg.cand_f_dim, d)
        self.cand_h_proj = nn.Linear(d, d, bias=False)
        self.cand_e_proj = nn.Linear(d, d, bias=False)
        self.cand_p_proj = nn.Linear(d, d, bias=False)
        self.state_to_cand = nn.Linear(d, d * 2)  # FiLM gamma, beta

        self.cand_entity_cross = CrossAttnBlock(d, H)
        self.cand_layers = nn.ModuleList([SelfAttnBlock(d, H) for _ in range(cfg.num_cand_layers)])

        # --- Bounded Policy Head ---
        self.policy_norm = nn.LayerNorm(d)
        self.policy_head = nn.Sequential(
            nn.Linear(d * 3, d),
            nn.SiLU(),
            nn.Linear(d, 1),
        )
        _ortho_init(self.policy_head[2], gain=0.01)

        # --- Dense Actor Auxiliary Head (3 targets: Act Boss Clear BCE, Rem Progress, Next HP Frac) ---
        if cfg.use_aux_heads:
            self.aux_head = nn.Sequential(
                nn.LayerNorm(d * 4),
                nn.Linear(d * 4, d),
                nn.SiLU(),
                nn.Linear(d, 3),
            )
            _ortho_init(self.aux_head[3], gain=0.01)
        else:
            self.aux_head = None

        # --- Decoupled Dual-Critic (Strict Gradient Firewall!) ---
        if cfg.decouple_value:
            self.v_global_in_norm = nn.LayerNorm(cfg.global_base_ln_dim)
            self.v_global_in = nn.Linear(g_in_dim, d)
            self.v_global_blocks = nn.Sequential(ResBlock(d), ResBlock(d))
            self.v_hand_enc = nn.Linear(cfg.hand_f_dim, 64)
            self.v_enemy_enc = nn.Linear(cfg.enemy_f_dim, 64)
            self.v_cand_enc = nn.Linear(cfg.cand_f_dim, 64)
            self.v_extra_proj = nn.Linear(64 * 6, d)  # mean+max for hand, enemy, cand
            nn.init.zeros_(self.v_extra_proj.weight)
            nn.init.zeros_(self.v_extra_proj.bias)
            v_feat_dim = d * 5  # [vs_emb, s_ctx.det, ent_mean.det, c_mean.det, c_max.det]
        else:
            v_feat_dim = d * 4

        self.value_head = nn.Sequential(
            nn.LayerNorm(v_feat_dim),
            nn.Linear(v_feat_dim, d),
            nn.SiLU(),
            nn.Linear(d, 1),
        )
        _ortho_init(self.value_head[3], gain=1.0)

        if cfg.use_dual_critic:
            self.win_prob_head = nn.Sequential(
                nn.LayerNorm(v_feat_dim),
                nn.Linear(v_feat_dim, d // 2),
                nn.SiLU(),
                nn.Linear(d // 2, 1),
            )
            _ortho_init(self.win_prob_head[3], gain=0.01)
        else:
            self.win_prob_head = None

    @staticmethod
    def critic_module_prefixes() -> tuple[str, ...]:
        return (
            "v_global_in_norm",
            "v_global_in",
            "v_global_blocks",
            "v_hand_enc",
            "v_enemy_enc",
            "v_cand_enc",
            "v_extra_proj",
            "value_head",
            "win_prob_head",
        )

    def actor_critic_params(self) -> tuple[list[nn.Parameter], list[nn.Parameter]]:
        """Partition all trainable parameters strictly into (actor_params, critic_params)."""
        c_pref = self.critic_module_prefixes()
        actor_p: list[nn.Parameter] = []
        critic_p: list[nn.Parameter] = []
        for name, p in self.named_parameters():
            if not p.requires_grad:
                continue
            if name.startswith(c_pref):
                critic_p.append(p)
            else:
                actor_p.append(p)
        return actor_p, critic_p

    def _encode_global_cat(self, global_f: torch.Tensor, global_ids: torch.Tensor, norm_layer: nn.LayerNorm) -> torch.Tensor:
        base_d = self.cfg.global_base_ln_dim
        gf_base = norm_layer(global_f[:, :base_d])
        gids = global_ids.long()
        id_embs = torch.cat([
            self.act_emb(gids[:, 0]),
            self.encounter_emb(gids[:, 1]),
            self.encounter_emb(gids[:, 2]),
            self.event_emb(gids[:, 3]),
            self.event_emb(gids[:, 4]),
            self.prompt_kind_emb(gids[:, 5]),
            self.prompt_site_emb(gids[:, 6]),
            self.room_type_emb(gids[:, 7]),
        ], dim=-1)
        if global_f.shape[1] > base_d:
            return torch.cat([gf_base, id_embs, global_f[:, base_d:]], dim=-1)
        return torch.cat([gf_base, id_embs], dim=-1)

    def _actor_trunk(
        self,
        global_f: torch.Tensor,
        global_ids: torch.Tensor,
        hand_ids: torch.Tensor,
        hand_f: torch.Tensor,
        enemy_ids: torch.Tensor,
        enemy_f: torch.Tensor,
        relic_ids: torch.Tensor,
        relic_f: torch.Tensor,
        power_ids: torch.Tensor,
        power_f: torch.Tensor,
        potion_ids: torch.Tensor,
        potion_f: torch.Tensor,
        cand_ids: torch.Tensor,
        cand_ptrs: torch.Tensor,
        cand_f: torch.Tensor,
        cand_mask: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor, torch.Tensor]:
        B, K, _ = cand_f.shape

        # 1. Global token
        g_cat = self._encode_global_cat(global_f, global_ids, self.global_in_norm)
        s_emb = self.global_blocks(F.silu(self.global_in(g_cat)))  # (B, D)
        g_tok = (s_emb + self.entity_type_emb[:, 0, :]).unsqueeze(1)  # (B, 1, D)
        g_mask = torch.ones((B, 1), dtype=torch.bool, device=global_f.device)

        # 2. Entity tokens (Hand 10, Enemies 6, Relics 20, Powers 16, Potions 4)
        h_mask = hand_f[:, :, 0] > 0.5
        h_tok = F.silu(self.hand_proj(torch.cat([self.card_emb(hand_ids.long()), hand_f], dim=-1)))
        h_tok = (h_tok + self.entity_type_emb[:, 1:2, :]) * h_mask.unsqueeze(-1).to(h_tok.dtype)

        e_mask = enemy_f[:, :, 0] > 0.5
        e_tok = F.silu(self.enemy_proj(torch.cat([self.monster_emb(enemy_ids.long()), enemy_f], dim=-1)))
        e_tok = (e_tok + self.entity_type_emb[:, 2:3, :]) * e_mask.unsqueeze(-1).to(e_tok.dtype)

        r_mask = relic_f[:, :, 0] > 0.5
        r_tok = F.silu(self.relic_proj(torch.cat([self.relic_emb(relic_ids.long()), relic_f], dim=-1)))
        r_tok = (r_tok + self.entity_type_emb[:, 3:4, :]) * r_mask.unsqueeze(-1).to(r_tok.dtype)

        pw_mask = power_f[:, :, 0] > 0.5
        pw_tok = F.silu(self.power_proj(torch.cat([self.power_emb(power_ids.long()), power_f], dim=-1)))
        pw_tok = (pw_tok + self.entity_type_emb[:, 4:5, :]) * pw_mask.unsqueeze(-1).to(pw_tok.dtype)

        pt_mask = potion_f[:, :, 0] > 0.5
        pt_tok = F.silu(self.potion_proj(torch.cat([self.potion_emb(potion_ids.long()), potion_f], dim=-1)))
        pt_tok = (pt_tok + self.entity_type_emb[:, 5:6, :]) * pt_mask.unsqueeze(-1).to(pt_tok.dtype)

        ent = torch.cat([g_tok, h_tok, e_tok, r_tok, pw_tok, pt_tok], dim=1)  # (B, 57, D)
        ent_mask = torch.cat([g_mask, h_mask, e_mask, r_mask, pw_mask, pt_mask], dim=1)  # (B, 57)

        for layer in self.entity_layers:
            ent = layer(ent, ent_mask)

        s_ctx = ent[:, 0, :]
        h_ctx = ent[:, 1 : 1 + MAX_HAND, :]
        e_ctx = ent[:, 1 + MAX_HAND : 1 + MAX_HAND + MAX_ENEMIES, :]
        pt_ctx = ent[:, 1 + MAX_HAND + MAX_ENEMIES + MAX_RELICS + MAX_POWERS :, :]

        # 3. Candidate embeddings + gathered contextual entity pointers + FiLM
        cids = cand_ids.long()
        k_emb = self.kind_emb(cids[:, :, 0])
        c_emb = self.card_emb(cids[:, :, 1])
        aux_id = cids[:, :, 2]
        aux_ty = cids[:, :, 3]
        # Branchless aux embedding selection (1=relic, 2=potion, 3=monster)
        rel_a = self.relic_emb(aux_id.clamp(0, self.cfg.n_relics - 1)) * (aux_ty == 1).unsqueeze(-1).to(k_emb.dtype)
        pot_a = self.potion_to_aux(self.potion_emb(aux_id.clamp(0, self.cfg.n_potions - 1))) * (aux_ty == 2).unsqueeze(-1).to(k_emb.dtype)
        mon_a = self.monster_emb(aux_id.clamp(0, self.cfg.n_monsters - 1)) * (aux_ty == 3).unsqueeze(-1).to(k_emb.dtype)
        aux_e = rel_a + pot_a + mon_a

        # Gather contextualized hand/enemy/potion tokens by candidate pointers
        ptrs = cand_ptrs.long()
        h_idx = ptrs[:, :, 0].clamp(0, MAX_HAND - 1).unsqueeze(-1).expand(-1, -1, self.cfg.d_model)
        h_g = torch.gather(h_ctx, 1, h_idx) * (ptrs[:, :, 0] >= 0).unsqueeze(-1).to(h_ctx.dtype)
        e_idx = ptrs[:, :, 1].clamp(0, MAX_ENEMIES - 1).unsqueeze(-1).expand(-1, -1, self.cfg.d_model)
        e_g = torch.gather(e_ctx, 1, e_idx) * (ptrs[:, :, 1] >= 0).unsqueeze(-1).to(e_ctx.dtype)
        p_idx = ptrs[:, :, 2].clamp(0, MAX_POTIONS - 1).unsqueeze(-1).expand(-1, -1, self.cfg.d_model)
        p_g = torch.gather(pt_ctx, 1, p_idx) * (ptrs[:, :, 2] >= 0).unsqueeze(-1).to(pt_ctx.dtype)

        c_raw = self.cand_in(torch.cat([k_emb, c_emb, aux_e, cand_f], dim=-1))
        c_raw = c_raw + self.cand_h_proj(h_g) + self.cand_e_proj(e_g) + self.cand_p_proj(p_g)

        gamma, beta = self.state_to_cand(s_ctx).chunk(2, dim=-1)
        cm_f = cand_mask.unsqueeze(-1).to(c_raw.dtype)
        c_h = F.silu(c_raw * (1.0 + torch.tanh(gamma).unsqueeze(1)) + beta.unsqueeze(1)) * cm_f

        # 4. Cand -> Entity Cross-Attention & Cand <-> Cand Comparative Self-Attention
        c_h = self.cand_entity_cross(c_h, ent, cand_mask, ent_mask)
        for layer in self.cand_layers:
            c_h = layer(c_h, cand_mask)

        ent_mean, _ = _masked_mean_max(ent, ent_mask)
        c_mean, c_max = _masked_mean_max(c_h, cand_mask)
        return s_ctx, ent_mean, c_h, c_mean, c_max, g_cat

    def forward_full(
        self,
        global_f: torch.Tensor,
        global_ids: torch.Tensor,
        hand_ids: torch.Tensor,
        hand_f: torch.Tensor,
        enemy_ids: torch.Tensor,
        enemy_f: torch.Tensor,
        relic_ids: torch.Tensor,
        relic_f: torch.Tensor,
        power_ids: torch.Tensor,
        power_f: torch.Tensor,
        potion_ids: torch.Tensor,
        potion_f: torch.Tensor,
        cand_ids: torch.Tensor,
        cand_ptrs: torch.Tensor,
        cand_f: torch.Tensor,
        cand_mask: torch.Tensor,
        *,
        need_critic: bool = True,
        need_actor_heads: bool = True,
        detach_actor: bool = False,
    ) -> tuple[torch.Tensor | None, torch.Tensor | None, torch.Tensor | None, torch.Tensor | None]:
        if detach_actor:
            with torch.no_grad():
                s_ctx, ent_mean, c_h, c_mean, c_max, _ = self._actor_trunk(
                    global_f, global_ids, hand_ids, hand_f, enemy_ids, enemy_f,
                    relic_ids, relic_f, power_ids, power_f, potion_ids, potion_f,
                    cand_ids, cand_ptrs, cand_f, cand_mask,
                )
        else:
            s_ctx, ent_mean, c_h, c_mean, c_max, _ = self._actor_trunk(
                global_f, global_ids, hand_ids, hand_f, enemy_ids, enemy_f,
                relic_ids, relic_f, power_ids, power_f, potion_ids, potion_f,
                cand_ids, cand_ptrs, cand_f, cand_mask,
            )

        logits = None
        aux_out = None
        if need_actor_heads:
            c_norm = self.policy_norm(c_h)
            s_exp = s_ctx.unsqueeze(1).expand_as(c_norm)
            p_in = torch.cat([c_norm, s_exp, c_norm * s_exp], dim=-1)
            raw_logits = self.policy_head(p_in).squeeze(-1).float()
            cap = self.cfg.logit_softcap
            if cap > 0.0:
                raw_logits = cap * torch.tanh(raw_logits / cap)
            # Safe mask: ensure at least slot 0 unmasked if cand_mask all False
            has_any = cand_mask.any(dim=1, keepdim=True)
            col0 = torch.zeros_like(cand_mask)
            col0[:, 0] = True
            safe_cm = cand_mask | ((~has_any) & col0)
            logits = raw_logits.masked_fill(~safe_cm, -1e9)

            if self.aux_head is not None:
                a_pool = torch.cat([s_ctx, ent_mean, c_mean, c_max], dim=-1)
                aux_out = self.aux_head(a_pool).float()

        value = None
        win_logit = None
        if need_critic:
            if self.cfg.decouple_value:
                with torch.no_grad():
                    # Detached categorical embeddings from Actor embeddings
                    gids = global_ids.long()
                    v_id_embs = torch.cat([
                        self.act_emb(gids[:, 0]),
                        self.encounter_emb(gids[:, 1]),
                        self.encounter_emb(gids[:, 2]),
                        self.event_emb(gids[:, 3]),
                        self.event_emb(gids[:, 4]),
                        self.prompt_kind_emb(gids[:, 5]),
                        self.prompt_site_emb(gids[:, 6]),
                        self.room_type_emb(gids[:, 7]),
                    ], dim=-1).detach()
                base_d = self.cfg.global_base_ln_dim
                vg_base = self.v_global_in_norm(global_f[:, :base_d])
                if global_f.shape[1] > base_d:
                    vg_cat = torch.cat([vg_base, v_id_embs, global_f[:, base_d:]], dim=-1)
                else:
                    vg_cat = torch.cat([vg_base, v_id_embs], dim=-1)
                vs_emb = self.v_global_blocks(F.silu(self.v_global_in(vg_cat)))

                vh_m, vh_x = _masked_mean_max(F.silu(self.v_hand_enc(hand_f)), hand_f[:, :, 0] > 0.5)
                ve_m, ve_x = _masked_mean_max(F.silu(self.v_enemy_enc(enemy_f)), enemy_f[:, :, 0] > 0.5)
                vc_m, vc_x = _masked_mean_max(F.silu(self.v_cand_enc(cand_f)), cand_mask)
                vs_emb = vs_emb + self.v_extra_proj(torch.cat([vh_m, vh_x, ve_m, ve_x, vc_m, vc_x], dim=-1))

                v_feat = torch.cat([vs_emb, s_ctx.detach(), ent_mean.detach(), c_mean.detach(), c_max.detach()], dim=-1)
            else:
                v_feat = torch.cat([s_ctx, ent_mean, c_mean, c_max], dim=-1)

            value = self.value_head(v_feat).squeeze(-1).float()
            if self.win_prob_head is not None:
                win_logit = self.win_prob_head(v_feat).squeeze(-1).float()

        return logits, value, win_logit, aux_out

    def forward_rollout(self, *tensors: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        """Fast inference forward for rollouts: computes ONLY policy logits and scalar value (skips aux & win heads)."""
        (
            global_f, global_ids, hand_ids, hand_f, enemy_ids, enemy_f,
            relic_ids, relic_f, power_ids, power_f, potion_ids, potion_f,
            cand_ids, cand_ptrs, cand_f, cand_mask,
        ) = tensors
        s_ctx, ent_mean, c_h, c_mean, c_max, _ = self._actor_trunk(
            global_f, global_ids, hand_ids, hand_f, enemy_ids, enemy_f,
            relic_ids, relic_f, power_ids, power_f, potion_ids, potion_f,
            cand_ids, cand_ptrs, cand_f, cand_mask,
        )
        c_norm = self.policy_norm(c_h)
        s_exp = s_ctx.unsqueeze(1).expand_as(c_norm)
        p_in = torch.cat([c_norm, s_exp, c_norm * s_exp], dim=-1)
        raw_logits = self.policy_head(p_in).squeeze(-1).float()
        cap = self.cfg.logit_softcap
        if cap > 0.0:
            raw_logits = cap * torch.tanh(raw_logits / cap)
        has_any = cand_mask.any(dim=1, keepdim=True)
        col0 = torch.zeros_like(cand_mask)
        col0[:, 0] = True
        safe_cm = cand_mask | ((~has_any) & col0)
        logits = raw_logits.masked_fill(~safe_cm, -1e9)

        if self.cfg.decouple_value:
            gids = global_ids.long()
            v_id_embs = torch.cat([
                self.act_emb(gids[:, 0]),
                self.encounter_emb(gids[:, 1]),
                self.encounter_emb(gids[:, 2]),
                self.event_emb(gids[:, 3]),
                self.event_emb(gids[:, 4]),
                self.prompt_kind_emb(gids[:, 5]),
                self.prompt_site_emb(gids[:, 6]),
                self.room_type_emb(gids[:, 7]),
            ], dim=-1)
            base_d = self.cfg.global_base_ln_dim
            vg_base = self.v_global_in_norm(global_f[:, :base_d])
            if global_f.shape[1] > base_d:
                vg_cat = torch.cat([vg_base, v_id_embs, global_f[:, base_d:]], dim=-1)
            else:
                vg_cat = torch.cat([vg_base, v_id_embs], dim=-1)
            vs_emb = self.v_global_blocks(F.silu(self.v_global_in(vg_cat)))
            vh_m, vh_x = _masked_mean_max(F.silu(self.v_hand_enc(hand_f)), hand_f[:, :, 0] > 0.5)
            ve_m, ve_x = _masked_mean_max(F.silu(self.v_enemy_enc(enemy_f)), enemy_f[:, :, 0] > 0.5)
            vc_m, vc_x = _masked_mean_max(F.silu(self.v_cand_enc(cand_f)), cand_mask)
            vs_emb = vs_emb + self.v_extra_proj(torch.cat([vh_m, vh_x, ve_m, ve_x, vc_m, vc_x], dim=-1))
            v_feat = torch.cat([vs_emb, s_ctx, ent_mean, c_mean, c_max], dim=-1)
        else:
            v_feat = torch.cat([s_ctx, ent_mean, c_mean, c_max], dim=-1)

        value = self.value_head(v_feat).squeeze(-1).float()
        return logits, value

    def forward_logits(self, *tensors: torch.Tensor) -> torch.Tensor:
        logits, _, _, _ = self.forward_full(*tensors, need_critic=False, need_actor_heads=True, detach_actor=False)
        assert logits is not None
        return logits

    def forward_win_logit(self, *tensors: torch.Tensor) -> torch.Tensor:
        _, _, win_logit, _ = self.forward_full(
            *tensors, need_critic=True, need_actor_heads=False, detach_actor=self.cfg.decouple_value
        )
        assert win_logit is not None
        return win_logit

    def forward(self, *tensors: torch.Tensor):
        return self.forward_full(*tensors, need_critic=True, need_actor_heads=True, detach_actor=False)
