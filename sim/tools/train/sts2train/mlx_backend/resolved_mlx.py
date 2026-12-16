"""Pure MLX port of sts2train.resolved (inputs v4 frozen public-state adapters).

Exact functional mirror of `sts2train/resolved.py` with zero Python loops over batch/rows
and precomputed constant masks/index arrays so the entire adapter fuses cleanly inside `mx.compile`.
"""

from __future__ import annotations

import numpy as np
import mlx.core as mx

from ..resolved import (
    ARROW,
    BOUNDARY,
    DISTANCE,
    ENEMY_SAFE,
    LISTENERS,
    MELODY,
    N_GLOBAL,
    N_HAND,
    N_OFFER,
    N_PAIR,
    N_ROW,
    OFFER,
    OPAQUE,
    QUALITY,
    SCOPE,
    SELF,
    SHOTS,
    SIMPLE,
    THRESHOLDS,
)

_F = mx.float32


def _log(x: mx.array) -> mx.array:
    return mx.sign(x) * mx.log1p(mx.abs(x))


def _keep_mask(names) -> mx.array:
    keep = [
        n.startswith(("gain_", "post_", "complete", "context_"))
        or n.endswith("_known")
        or n in ("completes", "relevant", "resets_at_own_turn_start", "fired_known")
        for n in names
    ]
    return mx.array(keep, dtype=mx.bool_)


def _gather(rows: mx.array, index: mx.array) -> mx.array:
    idx = mx.clip(index.astype(mx.int32), 0, rows.shape[1] - 1)
    idx_exp = mx.broadcast_to(mx.expand_dims(idx, -1), (*idx.shape, rows.shape[-1]))
    return mx.take_along_axis(rows, idx_exp, axis=1)


_DRAW_GUARD_POWERS = (
    "SIMPLETON_POWER", "MAYHEM_POWER", "HELLRAISER_POWER", "PAGESTORM_POWER",
    "GENESIS_POWER", "ITERATION_POWER", "CORROSIVE_WAVE_POWER", "SPEEDSTER_POWER",
    "STRATAGEM_POWER", "LOST_LUTE_POWER", "MYTHIC_FORM_POWER", "DARK_EMBRACE_POWER",
    "TOOLS_OF_THE_TRADE_POWER", "HELLO_WORLD_POWER", "FASTEN_POWER",
    "INFINITE_BLADES_POWER", "CREATIVE_AI_POWER", "NIGHTMARE_POWER", "CALL_OF_THE_VOID_POWER",
    "AUTOMATION_POWER", "MACHINE_LEARNING_POWER", "TYRANNY_POWER", "DEMESNE_POWER",
)
_DRAW_GUARD_RELICS = (
    "BOUND_PHYLACTERY", "BIG_MUSHROOM", "PAELS_BLOOD", "RING_OF_THE_DRAKE",
    "UNCEASING_TOP", "PRISMATIC_GEM",
)
_ENERGY_GUARD_RELICS = (
    "ICE_CREAM", "ART_OF_WAR", "HAPPY_FLOWER", "TEAPOT",
    "VENERABLE_TEA_SET", "FAKE_VENERABLE_TEA_SET", "LANTERN", "ANCIENT_TEA_SET",
    "FAKE_HAPPY_FLOWER", "CHANDELIER", "PAELS_TEARS", "CANDELABRA",
    "SEAL_OF_GOLD", "VERY_HOT_COCOA", "IVORY_TILE", "GREMLIN_HORN", "PAELS_FLESH", "BREAD",
)
_ENERGY_GUARD_POWERS = ("NEUROSURGE_POWER", "DEVA_FORM_POWER", "FASTEN_POWER")
_DRAW_BOUNDARY_RELICS = (
    "POCKETWATCH", "SNECKO_EYE", "FIDDLE", "POLLINOUS_CORE",
    "PENDULUM", "RING_OF_THE_SNAKE", "CENTENNIAL_PUZZLE", "GREMLIN_HORN", "PAELS_EYE",
)
_DRAW_BOUNDARY_POWERS = ("ENNUI_POWER", "RETAIN_HAND_POWER", "WELL_LAID_PLANS_POWER", "EQUILIBRIUM_POWER")
_HARMLESS_POWERS = (
    "AIM_POWER", "STRETCH_POWER", "PLATING_POWER", "ARCHERY_POWER", "HIDDEN_ROOTS_POWER",
    "ENERGY_NEXT_TURN_POWER", "DRAW_CARDS_NEXT_TURN_POWER", "CLARITY_POWER", "RADIANCE_POWER",
    "DEXTERITY_POWER", "STRENGTH_POWER", "WEAK_POWER", "FRAIL_POWER",
    "NO_DRAW_POWER", "SONG_PATH_POWER", "LULLABY_POWER", "MOTIF_POWER", "VIOLENT_CHORD_POWER",
)
_BLOCK_GUARD_RELICS = (
    "CLOAK_CLASP", "FAKE_ORICHALCUM", "TUNGSTEN_ROD", "TORII", "FOSSILIZED_HELIX",
    "INTIMIDATING_HELMET", "PARRYING_SHIELD", "MERCURY_HOURGLASS", "BRONZE_SCALES",
    "STONE_HUMIDIFIER", "RIPPLE_BASIN", "BATH_TOWEL", "MEAT_ON_THE_BONE", "DEMON_TONGUE", "PAELS_EYE",
)
_BLOCK_GUARD_CARDS = ("BURN", "DECAY", "INFECTION", "TOXIC", "WITHER", "BECKON", "BAD_LUCK", "REGRET")
_TERMINAL_RELICS = (
    "LETTER_OPENER", "KUSARIGAMA", "CHARONS_ASHES", "NECRONOMICON", "UNCEASING_TOP",
    "PRISMATIC_GEM", "TWINE", "THE_BOOT", "FORGOTTEN_SOUL",
)
_BLOCK_RELICS = ("DAUGHTER_OF_THE_WIND", "INTIMIDATING_HELMET", "ORNAMENTAL_FAN", "TUNING_FORK", "TWINE")


class ResolvedMLX:
    """Stateless frozen public-state v4 feature computer in pure MLX (no trainable parameters)."""

    def __init__(self, spec):
        self.spec = spec
        plan = spec.resolved_v4
        expected = {
            k: list(v)
            for k, v in dict(
                melody=MELODY, self=SELF, scope=SCOPE, quality=QUALITY,
                arrow=ARROW, distance=DISTANCE, boundary=BOUNDARY, offer=OFFER,
            ).items()
        }
        if plan.get("version") != 1 or plan.get("columns") != expected:
            raise ValueError("unknown resolved v4 schema")
        self.support = dict(plan["support"])
        self.revisions = plan.get("support_revisions", {})
        self.rules = plan["rules"]
        self.names = plan["names"]
        self.ids = {k: {n: i for i, n in enumerate(v)} for k, v in self.names.items()}
        for kind, required in (("cards", SIMPLE + ("WAH_SYMPHONY",)), ("powers", LISTENERS), ("relics", tuple(THRESHOLDS))):
            missing = set(required) - set(self.ids[kind])
            if missing:
                raise ValueError(f"v4 missing required {kind}: {sorted(missing)}")

        ctags = spec.enum_names["CardTag"]
        tags_np = np.asarray(spec.card_tags, dtype=np.int64)[:, spec.cols["card_tags"]["tag_mask"]]
        self.tags = mx.array(
            np.stack([((tags_np >> ctags.index(t)) & 1) for t in ("Wah", "Cho", "Ki")], axis=-1).astype(np.bool_)
        )
        for label, names, kind in (
            ("simple", SIMPLE, "cards"),
            ("shots", SHOTS, "cards"),
            ("opaque", OPAQUE, "powers"),
            ("enemy_safe", ENEMY_SAFE, "powers"),
            ("terminal_relic", _TERMINAL_RELICS, "relics"),
            ("block_relic", _BLOCK_RELICS, "relics"),
        ):
            tbl = np.zeros(spec.vocab[kind], dtype=np.bool_)
            for n in names:
                if n in self.ids[kind]:
                    tbl[self.ids[kind][n]] = True
            setattr(self, label, mx.array(tbl))

        self.act = {n: i for i, n in enumerate(spec.enum_names["RunActionKind"])}
        self.target = {n: i for i, n in enumerate(spec.enum_names["TargetType"])}
        self._phase_combat = spec.enum_names["RunPhase"].index("Combat")
        self._intent_attack = spec.enum_names["IntentType"].index("Attack")
        self._intent_defend = spec.enum_names["IntentType"].index("Defend")
        self._ctype_attack = spec.enum_names["CardType"].index("Attack")
        self._ctype_skill = spec.enum_names["CardType"].index("Skill")
        self._rstat_active = spec.enum_names["RelicStatus"].index("Active")
        self._shop_card = spec.enum_names["ShopCategory"].index("card")
        self._shop_colorless = spec.enum_names["ShopCategory"].index("colorless_card")
        self._prompt_upgrade = spec.enum_names["ChoicePromptKind"].index("DeckUpgrade")
        self._rest_smith = spec.enum_names["RestOption"].index("SMITH")

        # Precomputed constant index arrays for zero-overhead compiled guards
        self._draw_guard_powers = self._id_arr(_DRAW_GUARD_POWERS, "powers")
        self._draw_guard_relics = self._id_arr(_DRAW_GUARD_RELICS, "relics")
        self._energy_guard_relics = self._id_arr(_ENERGY_GUARD_RELICS, "relics")
        self._energy_guard_powers = self._id_arr(_ENERGY_GUARD_POWERS, "powers")
        self._draw_boundary_relics = self._id_arr(_DRAW_BOUNDARY_RELICS, "relics")
        self._draw_boundary_powers = self._id_arr(_DRAW_BOUNDARY_POWERS, "powers")
        self._block_guard_relics = self._id_arr(_BLOCK_GUARD_RELICS, "relics")
        self._harmless_allowed = mx.array([0] + [self.ids["powers"].get(n, -1) for n in _HARMLESS_POWERS], dtype=mx.int32)
        self._melody_cols = mx.array(
            [spec.cols["arrows"]["melody_" + k] for k in ("wah", "cho", "ki")], dtype=mx.int32
        )

        # Precomputed normalize keep masks
        self._km_hand = _keep_mask(MELODY + SELF + SCOPE + QUALITY)
        self._km_pair = _keep_mask(
            MELODY + SELF + SCOPE + QUALITY + ARROW
            + ("context_self", "context_single", "context_all", "context_random", "context_none")
        )
        self._km_offer = _keep_mask(OFFER)
        self._km_row = _keep_mask(DISTANCE + BOUNDARY + BOUNDARY)
        self._km_global = _keep_mask(BOUNDARY + BOUNDARY)

    def _id_arr(self, names, kind: str) -> mx.array:
        return mx.array([self.ids[kind].get(n, -1) for n in names], dtype=mx.int32)

    def _norm(self, raw: mx.array, keep_mask: mx.array) -> mx.array:
        return mx.where(keep_mask, raw, _log(raw))

    def amount(self, x: dict, name: str) -> mx.array:
        p, c = x["powers_player"], self.spec.cols["powers_player"]
        pid = self.ids["powers"].get(name, -1)
        return (p[..., c["amount"]] * (p[..., c["power_id"]] == pid)).sum(axis=1).astype(_F)

    def owns(self, x: dict, name: str) -> mx.array:
        r, c = x["relics"], self.spec.cols["relics"]
        rid = self.ids["relics"].get(name, -1)
        return ((r[..., c["relic_id"]] == rid) & (r[..., c["used_up"]] == 0)).any(axis=1)

    def _has_any_arr(self, x: dict, selected: mx.array, kind: str = "powers") -> mx.array:
        buf, field = ("powers_player", "power_id") if kind == "powers" else ("relics", "relic_id")
        ids = x[buf][..., self.spec.cols[buf][field]].astype(mx.int32)
        return (mx.expand_dims(ids, -1) == selected).any(axis=(1, 2))

    def damage_guard(self, x: dict, hits: mx.array) -> mx.array:
        c = self.spec.cols["enemy_arrows"]
        arrows = x["enemy_arrows"][..., c["impaled_arrows"]]
        counter = x["enemy_arrows"][..., c["hit_counter"]]
        last_hit = counter + 3 * (arrows - 1)
        changes = ((arrows > 0)[:, None, :] & (last_hit[:, None, :] < hits[:, :, None])).any(axis=-1)
        return ~((self.amount(x, "SERRATED_ARROWS_POWER") != 0)[:, None] & changes)

    def draw_guard(self, x: dict, during_play: bool = True) -> mx.array:
        known = (~self._has_any_arr(x, self._draw_guard_powers, "powers")) & (
            ~self._has_any_arr(x, self._draw_guard_relics, "relics")
        )
        if during_play and self.revisions.get("motif") == "stage3-r2":
            known = known & (~self.owns(x, "IRON_CLUB"))
        return known

    def melody_features(self, x: dict):
        c = self.spec.cols
        h, a, g = x["hand"], x["arrows"], x["global_i"]
        B, H = h.shape[0], h.shape[1]
        ids = h[..., c["hand"]["card_id"]].astype(mx.int32)
        tag = self.tags[ids]                                               # [B, H, 3] bool
        old = mx.take(a, self._melody_cols, axis=1) != 0                   # [B, 3] bool
        post = old[:, None, :] | tag
        fresh = tag & (~old[:, None, :])
        complete = post.all(axis=-1) & (~old.all(axis=-1))[:, None]
        active = (g[:, c["global_i"]["is_combat"]] == 1) & (g[:, c["global_i"]["phase"]] == self._phase_combat)
        pids = x["powers_player"][..., c["powers_player"]["power_id"]].astype(mx.int32)
        epids = x["enemy_powers"][..., c["enemy_powers"]["power_id"]].astype(mx.int32)
        e = x["enemies"]
        live = e[..., c["enemies"]["present"]] != 0

        safe = active[:, None] & self.simple[ids] & (ids != 0)
        safe = safe & (h[..., c["hand"]["enchant_id"]] == 0) & (h[..., c["hand"]["affliction_id"]] == 0)
        safe = safe & (~self.opaque[pids].any(axis=1)[:, None])
        safe = safe & (~((epids != 0) & (~self.enemy_safe[epids])).any(axis=(1, 2))[:, None])
        safe = safe & (g[:, c["global_i"]["relic_n"]] <= x["relics"].shape[1])[:, None]
        safe = safe & (~(pids != 0).all(axis=1)[:, None])
        rid = x["relics"][..., c["relics"]["relic_id"]].astype(mx.int32)
        bad_relic = self.terminal_relic[rid].any(axis=1)
        safe = safe & (~bad_relic[:, None])

        vc = self.amount(x, "VIOLENT_CHORD_POWER")[:, None] * fresh[..., 0].astype(_F)
        hits = mx.maximum(x["hand_calc"][..., c["hand_calc"]["hits_preview"]].astype(_F), 1.0)
        blast = ids == self.ids["cards"].get("WAH_BLAST", -1)
        blast_hits = mx.where(old[:, 1:].any(axis=-1, keepdims=True), 2.0, 1.0)
        if self.revisions.get("melody") in ("stage3-r1", "stage3-r3"):
            blast_hits = blast_hits + self.owns(x, "THUMBSCREW")[:, None].astype(_F) * (blast_hits > 1.0).astype(_F)
        hits = mx.where(blast, blast_hits, hits)
        shot = self.shots[ids] & (a[:, c["arrows"]["retrieved"]] > 0)[:, None]
        hits = mx.where(self.shots[ids] & (~shot), 0.0, hits)
        damage = mx.maximum(x["hand_dmg"][..., : e.shape[1]].astype(_F), 0.0) * hits[..., None]
        hpblock = (e[..., c["enemies"]["hp"]] + e[..., c["enemies"]["block"]]).astype(_F)
        safe = safe & (((damage + vc[..., None] < hpblock[:, None, :]) | (~live[:, None, :])).all(axis=-1))
        safe = safe & live.any(axis=1)[:, None] & (g[:, c["global_i"]["hp"]] > 0)[:, None]
        if self.revisions.get("melody") == "stage3-r3":
            safe = safe & (self.amount(x, "SERPENT_FORM_POWER") == 0)[:, None]
        request_safe = safe
        safe = safe & (self.amount(x, "LOST_LUTE_POWER") == 0)[:, None]
        if not self.support["melody"]:
            safe = mx.zeros_like(safe)

        safe_f = safe.astype(_F)
        m = mx.concatenate([fresh.astype(_F), post.astype(_F), complete[..., None].astype(_F)], axis=-1) * safe_f[..., None]

        z = mx.zeros((B, H), dtype=_F)
        dg_hits = self.damage_guard(x, hits)
        scope0 = (vc * safe_f * dg_hits.astype(_F)) if self.support["violent"] else z
        scope = mx.stack([scope0, z, z], axis=-1)

        block_safe = safe & (~self.block_relic[rid].any(axis=1)[:, None])
        e0 = z
        if self.support["song"]:
            e0 = e0 + self.amount(x, "SONG_PATH_POWER")[:, None] * fresh[..., 1].astype(_F) * safe_f
        if self.support["lullaby"]:
            e0 = e0 + self.amount(x, "LULLABY_POWER")[:, None] * complete.astype(_F) * safe_f
        e0 = e0 * block_safe.astype(_F)

        e1 = z
        e2 = z
        if self.support["motif"]:
            e1 = self.amount(x, "MOTIF_POWER")[:, None] * fresh.sum(axis=-1).astype(_F) * safe_f * self.draw_guard(x)[:, None].astype(_F)
            supply = (g[:, c["global_i"]["draw_n"]] + g[:, c["global_i"]["discard_n"]]).astype(_F)
            capacity = mx.maximum((11 - g[:, c["global_i"]["hand_n"]]).astype(_F), 0.0)
            e2 = mx.minimum(e1, mx.minimum(supply, capacity)[:, None])
            e2 = e2 * ((self.amount(x, "NO_DRAW_POWER") == 0)[:, None] & (~self.owns(x, "FIDDLE")[:, None])).astype(_F)
            if not self.support.get("motif_realized", False):
                e2 = z

        e13 = (
            self.amount(x, "LOST_LUTE_POWER")[:, None] * fresh.sum(axis=-1).astype(_F) * request_safe.astype(_F)
            if self.support["lost_lute"] else z
        )
        song_proc = fresh[..., 1] & (self.amount(x, "SONG_PATH_POWER") != 0)[:, None] & bool(self.support["song"])
        lullaby_proc = complete & (self.amount(x, "LULLABY_POWER") != 0)[:, None] & bool(self.support["lullaby"])
        e14 = (
            ((scope0 != 0) & bool(self.support["violent"])).astype(_F)
            + (song_proc.astype(_F) + lullaby_proc.astype(_F)) * block_safe.astype(_F)
            + (e1 != 0).astype(_F)
        )

        unknown = ((~safe) & (ids != 0) & active[:, None]).astype(_F)
        for family, power in (
            ("violent", "VIOLENT_CHORD_POWER"), ("motif", "MOTIF_POWER"),
            ("lullaby", "LULLABY_POWER"), ("lost_lute", "LOST_LUTE_POWER"),
        ):
            if not self.support[family]:
                unknown = unknown + (self.amount(x, power) > 0)[:, None].astype(_F) * fresh.any(axis=-1).astype(_F)
        if self.support["violent"]:
            unknown = unknown + ((vc != 0) & safe & (~dg_hits)).astype(_F)
        if self.support["motif"]:
            unknown = unknown + (
                (self.amount(x, "MOTIF_POWER") > 0)[:, None]
                & fresh.any(axis=-1) & safe & (~self.draw_guard(x)[:, None])
            ).astype(_F)
        e15 = unknown * active[:, None].astype(_F) * (ids != 0).astype(_F)

        extra = mx.stack([e0, e1, e2, z, z, z, z, z, z, z, z, z, z, e13, e14, e15], axis=-1)

        q3 = (block_safe & ((self.amount(x, "LULLABY_POWER") == 0) | bool(self.support["lullaby"]))[:, None]).astype(_F)
        if not self.support["song"]:
            q3 = q3 * (self.amount(x, "SONG_PATH_POWER") == 0)[:, None].astype(_F)
        q = mx.stack([safe_f, z, z, q3, z, z, z, z], axis=-1)
        return m, extra, scope, q, safe, hits

    def boundary_predictions(self, x: dict) -> dict:
        c = self.spec.cols
        g = x["global_i"]
        active = (g[:, c["global_i"]["is_combat"]] == 1) & (g[:, c["global_i"]["phase"]] == self._phase_combat)
        settled = active & self.draw_guard(x, during_play=False)
        deck = x["deck"]
        marked = (deck[..., c["deck"]["enchant_id"]] != 0).any(axis=1) | (deck[..., c["deck"]["affliction_id"]] != 0).any(axis=1)
        hand = x["hand"]
        marked = marked | (hand[..., c["hand"]["enchant_id"]] != 0).any(axis=1) | (hand[..., c["hand"]["affliction_id"]] != 0).any(axis=1)
        settled = settled & (~marked)
        settled = settled & ((hand[..., c["hand"]["keyword_mask"]].astype(mx.int32) & (1 << 6)) == 0).all(axis=1)
        roots_guard = settled
        aim_guard = settled & (~self.owns(x, "WHITTLING_KNIFE"))
        energy_guard = settled & (~self._has_any_arr(x, self._energy_guard_relics, "relics"))
        void = self.ids["cards"].get("VOID", -1)
        supply_counts = x["draw_counts"].astype(mx.int32) + x["discard_counts"].astype(mx.int32)
        if void >= 0:
            energy_guard = energy_guard & (supply_counts[:, 2 * void : 2 * void + 2].sum(axis=1) == 0)
        energy_guard = energy_guard & (~self._has_any_arr(x, self._energy_guard_powers, "powers"))

        draw_guard = settled & (~self._has_any_arr(x, self._draw_boundary_relics, "relics"))
        draw_guard = draw_guard & (~self._has_any_arr(x, self._draw_boundary_powers, "powers"))
        if self.revisions.get("boundary_draw") == "stage3-r2":
            draw_guard = draw_guard & (~self.owns(x, "JOSS_PAPER"))
        draw_guard = draw_guard & (~self.owns(x, "RUNIC_PYRAMID"))
        all_counts = supply_counts + x["exhaust_counts"].astype(mx.int32)
        for card in ("THRUMMING_HATCHET", "BOLAS", "BOUNCE"):
            cid = self.ids["cards"].get(card, -1)
            if cid >= 0:
                draw_guard = draw_guard & (all_counts[:, 2 * cid : 2 * cid + 2].sum(axis=1) == 0)
                draw_guard = draw_guard & (hand[..., c["hand"]["card_id"]] != cid).all(axis=1)
        draw_guard = draw_guard & ((hand[..., c["hand"]["keyword_mask"]].astype(mx.int32) & (1 << 5)) == 0).all(axis=1)

        intents = x["enemy_intents"][..., c["enemy_intents"]["type"]]
        plain = (intents == self._intent_attack) | (intents == self._intent_defend) | (intents == 0)
        epids = x["enemy_powers"][..., c["enemy_powers"]["power_id"]].astype(mx.int32)
        enemy_clean = plain.all(axis=(1, 2)) & (~((epids != 0) & (~self.enemy_safe[epids])).any(axis=(1, 2)))
        energy_guard = energy_guard & enemy_clean
        draw_guard = draw_guard & enemy_clean
        draw_guard = draw_guard & (x["enemy_intents"][..., c["enemy_intents"]["card_count"]] == 0).all(axis=(1, 2))

        pid = x["powers_player"][..., c["powers_player"]["power_id"]].astype(mx.int32)
        index = mx.arange(pid.shape[1], dtype=mx.int32)[None, :]
        rot_index = mx.max(mx.where(pid == self.ids["powers"].get("MIND_ROT_POWER", -1), index, -1), axis=1)
        add = (pid == self.ids["powers"].get("DRAW_CARDS_NEXT_TURN_POWER", -1)) | (
            pid == self.ids["powers"].get("CLARITY_POWER", -1)
        )
        add_index = mx.max(mx.where(add, index, -1), axis=1)
        draw_guard = draw_guard & ((rot_index < 0) | (rot_index > add_index))

        draw_before_rot = (
            5.0 + self.amount(x, "DRAW_CARDS_NEXT_TURN_POWER") + (self.amount(x, "CLARITY_POWER") > 0).astype(_F)
        )
        draw_request = mx.maximum(draw_before_rot - self.amount(x, "MIND_ROT_POWER"), 0.0)
        supply = (
            g[:, c["global_i"]["draw_n"]] + g[:, c["global_i"]["discard_n"]] + g[:, c["global_i"]["hand_n"]]
        ).astype(_F)
        ethereal = (hand[..., c["hand"]["keyword_mask"]].astype(mx.int32) & (1 << 2)) != 0
        supply = supply - ethereal.sum(axis=1).astype(_F)
        hand_size = mx.clip(mx.minimum(draw_request, supply), 0.0, 10.0)
        energy = (
            g[:, c["global_i"]["max_energy"]].astype(_F)
            + self.amount(x, "ENERGY_NEXT_TURN_POWER")
            + (self.amount(x, "RADIANCE_POWER") > 0).astype(_F)
        )

        block_guard = settled & enemy_clean & (mx.expand_dims(pid, -1) == self._harmless_allowed).any(axis=-1).all(axis=1)
        block_guard = block_guard & (g[:, c["global_i"]["orb_slots"]] == 0)
        block_guard = block_guard & (g[:, c["global_i"]["ally_n"]] == 0)
        block_guard = block_guard & (~self._has_any_arr(x, self._block_guard_relics, "relics"))
        for name in _BLOCK_GUARD_CARDS:
            block_guard = block_guard & (hand[..., c["hand"]["card_id"]] != self.ids["cards"].get(name, -1)).all(axis=1)
        plating = self.amount(x, "PLATING_POWER")
        orichalcum = 6.0 * self.owns(x, "ORICHALCUM").astype(_F) * (g[:, c["global_i"]["block"]] == 0).astype(_F)
        block = g[:, c["global_i"]["block"]].astype(_F) + plating + orichalcum
        incoming = g[:, c["global_i"]["incoming_damage"]].astype(_F)
        hp = g[:, c["global_i"]["hp"]].astype(_F) - mx.maximum(incoming - block, 0.0)
        block_guard = block_guard & (incoming > block) & (hp > 0)
        return {
            "roots": (self.amount(x, "HIDDEN_ROOTS_POWER"), roots_guard),
            "archery": (self.amount(x, "ARCHERY_POWER") + 3.0 * self.owns(x, "STORYTELLER").astype(_F), aim_guard),
            "energy": (energy, energy_guard),
            "draw": (hand_size, draw_guard),
            "draw_request": draw_request,
            "draw_before_rot": draw_before_rot,
            "block_hp": (hp, block_guard),
        }

    def ready_features(self, x: dict, safe: mx.array):
        c = self.spec.cols
        h = x["hand"]
        B, H = h.shape[0], h.shape[1]
        z = mx.zeros((B, H), dtype=_F)
        sc = mx.zeros((B, H, len(SCOPE)), dtype=_F)
        if not self.support["ready"]:
            return mx.zeros((B, H, len(SELF)), dtype=_F), sc
        attack = h[..., c["hand"]["type"]] == self._ctype_attack
        rl, rc = x["relics"], c["relics"]
        found = (rl[..., rc["relic_id"]] == self.ids["relics"]["NUNCHAKU"]) & (rl[..., rc["used_up"]] == 0)
        ready = rl[..., rc["counter"]] == (self.spec.resolved_v4["thresholds"]["NUNCHAKU"] - 1)
        proc = (found & ready).any(axis=1)[:, None] & attack & safe
        proc_f = proc.astype(_F)
        amount = float(self.rules["relics"]["NUNCHAKU"]["c0.amount"])
        cols_se = [z] * len(SELF)
        cols_se[SELF.index("energy")] = amount * proc_f
        cols_se[SELF.index("fired_effects")] = proc_f
        return mx.stack(cols_se, axis=-1), sc

    def offer_features(self, x: dict) -> mx.array:
        c = self.spec.cols
        ca = x["cand"]
        B, C = ca.shape[0], ca.shape[1]
        if not self.support["offer"]:
            return mx.zeros((B, C, N_OFFER), dtype=_F)
        dk = x["deck"]
        ids = dk[..., c["deck"]["card_id"]].astype(mx.int32)
        count = self.tags[ids].any(axis=-1).sum(axis=1).astype(_F)[:, None]
        kind = ca[..., c["cand"]["kind"]]
        oi = ca[..., c["cand"]["option_index"]]
        cid = ca[..., c["cand"]["card_id"]]
        up = mx.zeros_like(cid)
        ok = mx.zeros(cid.shape, dtype=mx.bool_)
        for action, buf in (("TakeRewardCard", "reward_choices"), ("PickRewardCard", "card_reward"), ("BuyEntry", "shop")):
            rows = _gather(x[buf], oi)
            sc = c[buf]
            is_action = kind == self.act[action]
            if buf == "shop":
                is_action = is_action & ((rows[..., sc["category"]] == self._shop_card) | (rows[..., sc["category"]] == self._shop_colorless))
                cid = mx.where(is_action, rows[..., sc["item_id"]], cid)
            up = mx.where(is_action, rows[..., sc["upgrade"]], up)
            ok = ok | is_action
        smith_rows = _gather(x["prompt_options"], oi)
        smith = (
            (kind == self.act["PromptSelect"])
            & (x["global_i"][:, c["global_i"]["is_combat"]] == 0)[:, None]
            & (x["global_i"][:, c["global_i"]["prompt_kind"]] == self._prompt_upgrade)[:, None]
        )
        up = mx.where(smith, smith_rows[..., c["prompt_options"]["upgrade"]], up)
        deck_rows = _gather(dk, ca[..., c["cand"]["B"]])
        rest_rows = _gather(x["rest"], oi)
        smith_macro = (
            (kind == self.act["ChooseRestOption"])
            & (ca[..., c["cand"]["B"]] >= 0)
            & (rest_rows[..., c["rest"]["option_id"]] == self._rest_smith)
        )
        up = mx.where(smith_macro, deck_rows[..., c["deck"]["upgrade"]], up)
        smith = smith | smith_macro
        ok = ok | smith
        u = mx.clip(up, 0, 1).astype(_F)
        known = (
            ok
            & (cid == self.ids["cards"].get("WAH_SYMPHONY", -1))
            & (x["global_i"][:, c["global_i"]["is_combat"]] == 0)[:, None]
            & (x["global_i"][:, c["global_i"]["deck_n"]] == (ids != 0).sum(axis=1))[:, None]
        )
        not_smith_f = (~smith).astype(_F)
        smith_f = smith.astype(_F)
        after_count = count + not_smith_f
        rule = self.rules["cards"]["WAH_SYMPHONY"]
        base, mult, upgraded = float(rule["c0.amount"]), float(rule["c1.amount"]), float(rule["c1.amount_upg"])
        d_now = base + (mult + (upgraded - mult) * u) * count
        d_after = base + (mult + (upgraded - mult) * u) * after_count
        d_upg = base + upgraded * after_count
        d_delta = d_upg - d_after
        ones = mx.ones((B, C), dtype=_F)
        cnt_bc = mx.broadcast_to(count, (B, C))
        out = mx.stack(
            [cnt_bc, after_count, d_now, d_after, d_upg, d_delta, ones, not_smith_f, smith_f, known.astype(_F)],
            axis=-1,
        )
        return out * known[..., None].astype(_F)

    def arrow_features(self, x: dict, safe: mx.array, hits: mx.array):
        c = self.spec.cols
        h = x["hand"]
        B, H = h.shape[0], h.shape[1]
        E = x["enemies"].shape[1]
        if not self.support["arrow"]:
            return mx.zeros((B, H, E, len(ARROW)), dtype=_F), mx.zeros((B, H, E), dtype=mx.bool_)
        ids = h[..., c["hand"]["card_id"]].astype(mx.int32)
        target = h[..., c["hand"]["target"]] == self.target["AnyEnemy"]
        ready = x["arrows"][:, c["arrows"]["retrieved"]].astype(_F)
        shot = self.shots[ids] & (ready > 0)[:, None]
        live = x["enemies"][..., c["enemies"]["present"]] != 0
        known = safe[..., None] & target[..., None] & live[:, None, :]
        known = known & (self.amount(x, "QUIETUS_POWER") == 0)[:, None, None]
        known = known & (self.amount(x, "YAH_POWER") == 0)[:, None, None]
        known = known & (x["arrows"][:, c["arrows"]["destroyed"]] == 0)[:, None, None]
        ea = x["enemy_arrows"]
        n = ea[..., c["enemy_arrows"]["impaled_arrows"]].astype(_F)
        counter = ea[..., c["enemy_arrows"]["hit_counter"]].astype(_F)
        known = known & ((n == 0) | ((counter >= 1) & (counter <= 3)))[:, None, :]
        dis = mx.minimum(n[:, None, :], mx.maximum(mx.floor((hits[..., None] + 3.0 - counter[:, None, :]) / 3.0), 0.0))
        dis = mx.where(n[:, None, :] > 0, dis, 0.0)
        left = n[:, None, :] - dis
        shot_f = mx.broadcast_to(shot[..., None].astype(_F), (B, H, E))
        after_counter = mx.where(
            left > 0,
            mx.remainder(counter[:, None, :] - hits[..., None] - 1.0, 3.0) + 1.0,
            mx.where(shot[..., None], 3.0, 0.0),
        )
        z = mx.zeros((B, H, E), dtype=_F)
        out = mx.stack([shot_f, shot_f, dis, dis, z, left + shot_f, after_counter], axis=-1)
        return out * known[..., None].astype(_F), known

    def listener_features(self, x: dict):
        c = self.spec.cols
        g = x["global_i"]
        B = g.shape[0]
        combat = (g[:, c["global_i"]["is_combat"]] == 1).astype(_F)
        rl, pr = x["relics"], x["powers_player"]
        rc, pc = c["relics"], c["powers_player"]
        R, P = rl.shape[1], pr.shape[1]
        rid, pid = rl[..., rc["relic_id"]], pr[..., pc["power_id"]]
        amt = pr[..., pc["amount"]].astype(_F)

        zr = mx.zeros((B, R), dtype=_F)
        zp = mx.zeros((B, P), dtype=_F)
        rd = [zr] * len(DISTANCE)
        pd = [zp] * len(DISTANCE)
        if self.support["distance"]:
            count_r = rl[..., rc["counter"]].astype(_F)
            active_r = rl[..., rc["status"]] == self._rstat_active
            used_ok = rl[..., rc["used_up"]] == 0
            for name, threshold in self.spec.resolved_v4["thresholds"].items():
                if name == "PEN_NIB":
                    continue
                mask = (rid == self.ids["relics"].get(name, -1)) & used_ok
                three = name in ("SHURIKEN", "KUNAI", "ORNAMENTAL_FAN", "LETTER_OPENER", "KUSARIGAMA")
                known = mask & (active_r if three else (count_r >= 0))
                current = mx.where(active_r, 2.0, 0.0) if three else mx.remainder(count_r, float(threshold))
                remaining = float(threshold) - current
                kf, mf = known.astype(_F), mask.astype(_F)
                rd[0] = rd[0] + current * kf
                rd[1] = rd[1] + float(threshold) * mf
                rd[2] = rd[2] + remaining * kf
                rd[3] = rd[3] + kf
                rd[4] = rd[4] + mf
                rd[5] = rd[5] + kf
                rd[8] = rd[8] + mf
                if three:
                    rd[9] = rd[9] + mf
            rem_p = mx.maximum(amt, 0.0)
            for name in ("ENCORE_POWER", "SLOTH_POWER", "PANACHE_POWER", "TENDER_POWER"):
                mask = pid == self.ids["powers"].get(name, -1)
                mf = mask.astype(_F)
                pd[8] = pd[8] + mf
                pd[9] = pd[9] + mf
                if name in ("SLOTH_POWER", "TENDER_POWER"):
                    pd[0] = pd[0] + amt * mf
                    pd[3] = pd[3] + mf
                else:
                    pd[2] = pd[2] + rem_p * mf
                    pd[5] = pd[5] + mf
                if name == "PANACHE_POWER":
                    pd[0] = pd[0] + (5.0 - rem_p) * mf
                    pd[1] = pd[1] + 5.0 * mf
                    pd[3] = pd[3] + mf
                    pd[4] = pd[4] + mf

        # Boundary grids: 2 stages x len(BOUNDARY)
        nb = len(BOUNDARY)
        br_cols = [[zr] * nb, [zr] * nb]
        bp_cols = [[zp] * nb, [zp] * nb]
        if self.support["boundary"]:
            predictions = self.boundary_predictions(x)
            idx_fired = BOUNDARY.index("fired_effects")
            idx_comp = BOUNDARY.index("complete")
            rows = (
                ("boundary_roots", "HIDDEN_ROOTS_POWER", 1, "stretch", amt, "roots"),
                ("boundary_archery", "ARCHERY_POWER", 1, "aim", amt, "archery"),
                ("boundary_energy", "ENERGY_NEXT_TURN_POWER", 1, "energy", amt, "energy"),
                ("boundary_energy", "RADIANCE_POWER", 1, "energy", mx.ones_like(amt), "energy"),
                ("boundary_draw", "DRAW_CARDS_NEXT_TURN_POWER", 1, "draw_requested", amt, "draw"),
                ("boundary_draw", "CLARITY_POWER", 1, "draw_requested", mx.ones_like(amt), "draw"),
                ("boundary_draw", "MIND_ROT_POWER", 1, "draw_requested",
                 -mx.minimum(amt, predictions["draw_before_rot"][:, None]), "draw"),
                ("boundary_plating", "PLATING_POWER", 0, "block", amt, "block_hp"),
            )
            for family, name, stage, column, value, guard_name in rows:
                if self.support.get(family, False):
                    mask = (pid == self.ids["powers"].get(name, -1)) & predictions[guard_name][1][:, None]
                    mf = mask.astype(_F)
                    ci = BOUNDARY.index(column)
                    bp_cols[stage][ci] = bp_cols[stage][ci] + value * mf
                    bp_cols[stage][idx_fired] = bp_cols[stage][idx_fired] + mf
                    if guard_name != "draw":
                        bp_cols[stage][idx_comp] = bp_cols[stage][idx_comp] + mf
            for family, name, column, value, guard_name in (
                ("boundary_storyteller", "STORYTELLER", "aim", 3.0, "archery"),
                ("boundary_orichalcum", "ORICHALCUM", "block", 6.0, "block_hp"),
            ):
                if self.support.get(family, False):
                    mask = (rid == self.ids["relics"].get(name, -1)) & (rl[..., rc["used_up"]] == 0)
                    mask = mask & predictions[guard_name][1][:, None]
                    if name == "ORICHALCUM":
                        mask = mask & (g[:, c["global_i"]["block"]] == 0)[:, None]
                    mf = mask.astype(_F)
                    ci = BOUNDARY.index(column)
                    br_cols[0][ci] = br_cols[0][ci] + value * mf
                    br_cols[0][idx_fired] = br_cols[0][idx_fired] + mf
                    br_cols[0][idx_comp] = br_cols[0][idx_comp] + mf

        br = mx.stack([mx.stack(br_cols[0], axis=-1), mx.stack(br_cols[1], axis=-1)], axis=2)  # [B, R, 2, nb]
        bp = mx.stack([mx.stack(bp_cols[0], axis=-1), mx.stack(bp_cols[1], axis=-1)], axis=2)  # [B, P, 2, nb]
        relic = mx.concatenate([mx.stack(rd, axis=-1), br.reshape(B, R, 2 * nb)], axis=-1)
        power = mx.concatenate([mx.stack(pd, axis=-1), bp.reshape(B, P, 2 * nb)], axis=-1)
        total = br.sum(axis=1) + bp.sum(axis=1)                                                # [B, 2, nb]
        # Zero column 19 (complete) identically to resolved.py:858
        zero_comp = mx.arange(nb, dtype=mx.int32) != 19
        total = mx.where(zero_comp, total, 0.0)
        relic = relic * combat[:, None, None]
        power = power * combat[:, None, None]
        total = total * combat[:, None, None]
        return relic, power, total.reshape(B, 2 * nb)

    def __call__(self, x: dict) -> dict[str, mx.array]:
        c = self.spec.cols
        B, H = x["hand"].shape[0], x["hand"].shape[1]
        C = x["cand"].shape[1]
        m, se, sc, q, safe, hits = self.melody_features(x)
        ready_se, ready_sc = self.ready_features(x, safe)
        se = se + ready_se
        sc = sc + ready_sc
        hand_raw = mx.concatenate([m, se, sc, q], axis=-1)

        ca = x["cand"]
        hs = ca[..., c["cand"]["hand_slot"]].astype(mx.int32)
        valid = (ca[..., c["cand"]["kind"]] == self.act["PlayCard"]) & (hs >= 0) & (hs < H)
        valid = valid & (mx.arange(C, dtype=mx.int32)[None, :] < x["cand_n"][:, None].astype(mx.int32))

        hand_part = _gather(hand_raw, hs)                                  # [B, C, N_HAND]
        arrows, arrow_known = self.arrow_features(x, safe, hits)           # [B, H, E, 7], [B, H, E]
        E = arrows.shape[2]
        ts = ca[..., c["cand"]["target_slot"]].astype(mx.int32)
        hs_cl = mx.clip(hs, 0, H - 1)
        ts_cl = mx.clip(ts, 0, E - 1)
        flat_idx = hs_cl * E + ts_cl                                       # [B, C]
        ar = _gather(arrows.reshape(B, H * E, len(ARROW)), flat_idx)       # [B, C, 7]
        ar_known = mx.take_along_axis(arrow_known.reshape(B, H * E), flat_idx, axis=1) & (ts >= 0)
        ar_part = ar * ar_known[..., None].astype(_F)

        # Override quality[1] (complete_arrow) at index len(MELODY)+len(SELF)+len(SCOPE)+1 identically to resolved.py:878
        q_arrow_col = len(MELODY) + len(SELF) + len(SCOPE) + 1
        hand_part = mx.concatenate(
            [hand_part[..., :q_arrow_col], ar_known[..., None].astype(_F), hand_part[..., q_arrow_col + 1 :]],
            axis=-1,
        )

        tg = _gather(x["hand"], hs)[..., c["hand"]["target"]]
        ctx_parts = [(tg == self.target[n]).astype(_F) for n in ("Self", "AnyEnemy", "AllEnemies", "RandomEnemy", "None")]
        pair = mx.concatenate([hand_part, ar_part, mx.stack(ctx_parts, axis=-1)], axis=-1)
        pair = pair * valid[..., None].astype(_F)

        relic, power, glob = self.listener_features(x)
        return {
            "hand": self._norm(hand_raw, self._km_hand),
            "pair": self._norm(pair, self._km_pair),
            "offer": self._norm(self.offer_features(x), self._km_offer),
            "relic": self._norm(relic, self._km_row),
            "power": self._norm(power, self._km_row),
            "global": self._norm(glob, self._km_global),
        }
