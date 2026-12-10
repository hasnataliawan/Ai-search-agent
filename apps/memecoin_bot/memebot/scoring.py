"""Rug gates and the 0-100 score. Pure functions: same inputs, same answer."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

COMPONENTS = ("momentum", "distribution", "dev", "metadata", "social")


@dataclass
class ScoreResult:
    hard_fail: list[str] = field(default_factory=list)  # permanent reject reasons
    wait: list[str] = field(default_factory=list)  # not ready yet (data pending, mcap too low)
    components: dict[str, dict] = field(default_factory=dict)  # name -> {value, detail}
    prescore: float | None = None  # without social
    score: float | None = None  # with social when available

    @property
    def passed_gates(self) -> bool:
        return not self.hard_fail


def _clamp(x: float) -> float:
    return 0.0 if x != x else max(0.0, min(1.0, x))  # NaN -> 0


def gates(features: dict, ctx: dict, cfg: dict) -> tuple[list[str], list[str]]:
    f = cfg["filters"]
    hard: list[str] = []
    wait: list[str] = []

    onchain = ctx.get("onchain")
    if onchain is None:
        if f["require_onchain_check"]:
            wait.append("on-chain check pending")
    elif onchain.get("error"):
        if f["require_onchain_check"]:
            hard.append(f"on-chain check failed: {onchain['error']}")
    else:
        trusted = set(f["trusted_mint_authorities"])
        ma = onchain.get("mint_authority")
        if ma and ma not in trusted:
            hard.append("mint authority active")
        if onchain.get("freeze_authority"):
            hard.append("freeze authority active")
        for ext in onchain.get("extensions", []):
            name = ext.get("name", "")
            if name in f["blocked_token2022_extensions"]:
                hard.append(f"token-2022 {name}")
            elif name == "transferFeeConfig" and (ext.get("fee_bps") or 0) > 0:
                hard.append(f"transfer fee {ext.get('fee_bps')}bps")

    if features["dev_sold"] and f["reject_if_dev_sold"]:
        hard.append("dev sold")
    if features["dev_buy_pct"] > f["max_dev_buy_pct"]:
        hard.append(f"dev bought {features['dev_buy_pct']:.1f}% > {f['max_dev_buy_pct']}%")
    if features["bundle_pct"] > f["max_bundle_pct"]:
        hard.append(f"bundle {features['bundle_pct']:.1f}% > {f['max_bundle_pct']}%")
    if features["top_holder_pct"] > f["max_top_holder_pct"]:
        hard.append(f"top holder {features['top_holder_pct']:.1f}% > {f['max_top_holder_pct']}%")
    if features["top5_holders_pct"] > f["max_top5_holders_pct"]:
        hard.append(f"top5 {features['top5_holders_pct']:.1f}% > {f['max_top5_holders_pct']}%")

    launches = ctx.get("creator_launches_24h", 0)
    if launches > f["max_creator_launches_24h"]:
        hard.append(f"serial launcher ({launches} in 24h)")
    copycats = ctx.get("copycats_6h", 0)
    if copycats > f["max_copycats_6h"]:
        hard.append(f"copycat ({copycats} same ticker in 6h)")

    meta = ctx.get("metadata")
    if meta is None:
        if f["require_socials"] or f["require_image"]:
            wait.append("metadata pending")
    elif meta.get("error"):
        if f["require_socials"] or f["require_image"]:
            hard.append(f"metadata unavailable: {meta['error']}")
    else:
        if f["require_socials"] and not (meta.get("twitter") or meta.get("telegram") or meta.get("website")):
            hard.append("no socials")
        if f["require_image"] and not meta.get("image"):
            hard.append("no image")

    mcap_usd = features["mcap_usd"]
    if mcap_usd > f["max_entry_mcap_usd"]:
        hard.append(f"late: mcap ${mcap_usd:,.0f} > ${f['max_entry_mcap_usd']:,.0f}")
    elif mcap_usd < f["min_entry_mcap_usd"]:
        wait.append(f"mcap ${mcap_usd:,.0f} < ${f['min_entry_mcap_usd']:,.0f}")
    return hard, wait


def momentum(features: dict) -> dict:
    buyers = _clamp(features["unique_buyers"] / 25)
    inflow = _clamp(features["net_sol"] / 5)
    ratio = _clamp((features["buy_sell_ratio"] - 1) / 2)
    chg = features["mcap_change_pct"]
    if chg <= 0:
        growth = 0.0
    elif chg <= 150:
        growth = chg / 150
    elif chg <= 400:
        growth = 1.0
    else:
        growth = 0.3  # already ran: chasing
    value = 0.3 * buyers + 0.3 * inflow + 0.2 * ratio + 0.2 * growth
    return {"value": round(value, 4), "detail": f"{features['unique_buyers']} buyers, net {features['net_sol']:.2f} SOL, "
            f"b/s {features['buy_sell_ratio']:.2f}, mcap {chg:+.0f}%"}


def distribution(features: dict, cfg: dict) -> dict:
    f = cfg["filters"]
    dev = 1 - _clamp(features["dev_holding_pct"] / f["max_dev_buy_pct"])
    bundle = 1 - _clamp(features["bundle_pct"] / f["max_bundle_pct"])
    top1 = 1 - _clamp(features["top_holder_pct"] / f["max_top_holder_pct"])
    top5 = 1 - _clamp(features["top5_holders_pct"] / f["max_top5_holders_pct"])
    value = (dev + bundle + top1 + top5) / 4
    return {"value": round(value, 4), "detail": f"dev {features['dev_holding_pct']:.1f}%, bundle {features['bundle_pct']:.1f}%, "
            f"top1 {features['top_holder_pct']:.1f}%, top5 {features['top5_holders_pct']:.1f}%"}


def dev_component(ctx: dict) -> dict | None:
    info = ctx.get("creator_info")
    if not info or info.get("error"):
        return None
    launches = ctx.get("creator_launches_24h", 0)
    fresh = 1.0 if launches == 0 else 0.0
    txs = _clamp((info.get("tx_count") or 0) / 50)
    age_days = (info.get("wallet_age_s") or 0) / 86400
    age = _clamp(age_days / 7)
    value = 0.4 * fresh + 0.3 * txs + 0.3 * age
    return {"value": round(value, 4), "detail": f"{launches} other launches/24h, {info.get('tx_count', 0)} txs, "
            f"wallet {age_days:.1f}d old"}


def metadata_component(ctx: dict) -> dict | None:
    meta = ctx.get("metadata")
    if not meta or meta.get("error"):
        return None
    tw_kind = meta.get("twitter_kind")
    tw = 0.3 if tw_kind in ("profile", "community") else (0.15 if tw_kind == "status" else 0.0)
    value = (
        tw
        + (0.2 if meta.get("telegram") else 0.0)
        + (0.2 if meta.get("website") else 0.0)
        + (0.15 if len(meta.get("description") or "") >= 20 else 0.0)
        + (0.15 if meta.get("image") else 0.0)
    )
    parts = [p for p, ok in (("x:" + (tw_kind or "-"), True), ("tg", meta.get("telegram")), ("web", meta.get("website"))) if ok]
    return {"value": round(value, 4), "detail": ", ".join(parts)}


def social_component(ctx: dict) -> dict | None:
    soc = ctx.get("social")
    if not soc or soc.get("error") or soc.get("skipped"):
        return None
    followers = soc.get("followers")
    parts = []
    detail = []
    if followers is not None:
        parts.append(_clamp(math.log10(followers + 1) / 4))  # 10k followers -> 1.0
        detail.append(f"{followers:,} followers")
    if soc.get("account_age_days") is not None:
        parts.append(_clamp(soc["account_age_days"] / 30))
        detail.append(f"account {soc['account_age_days']:.0f}d")
    if soc.get("mention_authors") is not None:
        parts.append(_clamp(soc["mention_authors"] / 10))
        detail.append(f"{soc['mention_authors']} authors posted CA ({soc.get('mention_engagement', 0)} likes+RTs)")
    if not parts:
        return None
    value = sum(parts) / len(parts)
    if soc.get("handle_reused"):
        value *= 0.5
        detail.append("handle reused by other tokens")
    return {"value": round(value, 4), "detail": ", ".join(detail)}


def weighted(components: dict[str, dict], weights: dict[str, float], names: tuple[str, ...]) -> float | None:
    total_w = 0.0
    acc = 0.0
    for name in names:
        comp = components.get(name)
        w = float(weights.get(name, 0.0))
        if comp is None or w <= 0:
            continue
        total_w += w
        acc += w * comp["value"]
    if total_w <= 0:
        return None
    return round(acc / total_w * 100, 2)


def evaluate(features: dict, ctx: dict, cfg: dict) -> ScoreResult:
    res = ScoreResult()
    res.hard_fail, res.wait = gates(features, ctx, cfg)
    comps = {"momentum": momentum(features), "distribution": distribution(features, cfg)}
    for name, comp in (("dev", dev_component(ctx)), ("metadata", metadata_component(ctx)), ("social", social_component(ctx))):
        if comp is not None:
            comps[name] = comp
    res.components = comps
    res.prescore = weighted(comps, cfg["weights"], ("momentum", "distribution", "dev", "metadata"))
    res.score = weighted(comps, cfg["weights"], COMPONENTS)
    return res
