"""BUG-50: artistic review frames cover the opening hook, the closing reveal and the storyboard beats."""
from core.artistic import REVIEW_FRAME_COUNT, review_times
from core.schemas import Plan, Shot


def _plan(durs):
    return Plan(plan_id="p", brief_id="b", concept="c", format="ad", duration_s=sum(durs),
                shots=[Shot(shot_id=f"s{i}", duration_s=d, description="x") for i, d in enumerate(durs)])


def test_hook_and_brand_reveal_are_sampled():
    t = review_times(30.0, _plan([1, 28, 1]))
    assert len(t) == REVIEW_FRAME_COUNT
    assert any(x < 1.0 for x in t) and any(x > 29.0 for x in t)       # 0-1 s hook, 29-30 s reveal


def test_every_shot_is_sampled_when_slots_allow():
    durs = [4, 4, 4, 4]
    t, starts = review_times(16.0, _plan(durs)), [0, 4, 8, 12, 16]
    assert all(any(a <= x < b for x in t) for a, b in zip(starts, starts[1:]))


def test_without_a_plan_budget_and_edges_hold():
    t = review_times(30.0)
    assert len(t) == REVIEW_FRAME_COUNT and t[0] < 1 and t[-1] > 29


def test_storyboard_longer_than_cut_never_samples_past_the_end():
    from types import SimpleNamespace as NS
    from core.artistic import review_times
    plan = NS(shots=[NS(duration_s=2.0), NS(duration_s=2.0)])      # 4 s storyboard, 2 s delivered cut
    times = review_times(2.0, plan)
    assert len(times) == 6 and all(0 < t < 2.0 for t in times)
