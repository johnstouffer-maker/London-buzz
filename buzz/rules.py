"""Idea 5: keep some rules secret and rotate them.

The code is public, so the principles are public. What is hidden is a seed (the
RULES_SEED secret) that, each day, nudges thresholds up or down by up to 15%, picks which
stories pillar 3 samples, and picks which outlets get a random full-article audit.
Without the seed, anyone could recompute these from the code, so the page says when
the seed is missing."""
import hashlib
import hmac
import os

_DEFAULT = "public-default-seed"


def seed():
    return (os.environ.get("RULES_SEED") or "").strip() or _DEFAULT


def has_secret_seed():
    return seed() != _DEFAULT


def unit(*parts):
    """Deterministic pseudo-random number in [0, 1) from the secret seed and the parts."""
    h = hmac.new(seed().encode(), "|".join(map(str, parts)).encode(), hashlib.sha256).digest()
    return int.from_bytes(h[:8], "big") / 2 ** 64


def jitter(name, value, now, spread=0.15):
    """value moved by up to +-spread, changing each day."""
    return value * (1 + spread * (2 * unit("jitter", name, now[:10]) - 1))


def sampled(name, key, now, fraction):
    """Is `key` in today's sample for `name`? (Weekly rotation for slow-moving samples.)"""
    return unit("sample", name, key, now[:10]) < fraction
