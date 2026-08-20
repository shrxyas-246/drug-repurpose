"""Time weighting.

The brief is explicit that recency must be a defined transformation, not an
invented number: no "recency = 72" without saying where 72 came from. So every
time-dependent quantity in this system passes through one of these two
functions, both of which have exactly one parameter with a stated meaning.

    weight(age) = exp(-lambda * age_days),  lambda = ln(2) / half_life_days

At the default half-life of 365 days, evidence from a year ago counts half as
much as evidence from today, and evidence from three years ago counts one
eighth. That is the entire recency model, and it is visible in the score
breakdown of every signal.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone


def lambda_for_half_life(half_life_days: float) -> float:
    return math.log(2.0) / max(half_life_days, 1e-9)


def decay_weight(age_days: float, half_life_days: float = 365.0) -> float:
    """Exponential decay in [0, 1]. Future-dated input is clamped to weight 1."""
    if age_days <= 0:
        return 1.0
    return math.exp(-lambda_for_half_life(half_life_days) * age_days)


def age_days(when: datetime, as_of: datetime | None = None) -> float:
    as_of = as_of or datetime.now(timezone.utc)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (as_of - when).total_seconds() / 86400.0


def decayed_mass(
    dates: list[datetime], as_of: datetime | None = None, half_life_days: float = 365.0
) -> float:
    """Sum of decay weights: 'how much live evidence is there right now'."""
    return sum(decay_weight(age_days(d, as_of), half_life_days) for d in dates)


def growth_ratio(
    dates: list[datetime], as_of: datetime | None = None, window_days: int = 365
) -> float:
    """Evidence in the recent window vs the window before it.

    Add-one smoothed, so a pair going from 0 to 3 documents scores as growth
    without dividing by zero, and a pair sitting at 20 documents in both windows
    scores as flat.
    """
    as_of = as_of or datetime.now(timezone.utc)
    if as_of.tzinfo is None:
        as_of = as_of.replace(tzinfo=timezone.utc)
    recent_start = as_of - timedelta(days=window_days)
    prior_start = as_of - timedelta(days=2 * window_days)

    recent = sum(1 for d in dates if d > recent_start)
    prior = sum(1 for d in dates if prior_start < d <= recent_start)
    return (recent + 1.0) / (prior + 1.0)
