"""Unit tests for ``coordinator/spending.py``: fake clock, no processes, no real prices."""

import dataclasses
import math
from pathlib import Path
from typing import Optional

import pytest

import agent_runner
import claude_command
import pricing
import request
import spending
from claude_command import AgentResult, ModelUsage

ROOT = Path(__file__).resolve().parent.parent
FIXTURE_PATH = ROOT / "tests" / "fixtures" / "prices_valid.json"

SMALL = "test-small"
LARGE = "test-large"
MILLION = 1_000_000
MICRO = 1_000_000
AGENT = "harness:implementer"
ALLOWANCE = 2.0
BAD_AMOUNTS = [None, "0.42", True, False, -0.1, float("nan"), float("inf"), -float("inf"), 10**400]


@pytest.fixture()
def table():
    """Return the table parsed from the fixture: small is 1/10/0.1/2, large is 3/30/0.3/6."""
    return pricing.load_price_table(str(FIXTURE_PATH))


class FakeClock:
    """Clock double that returns the value set by the test."""

    def __init__(self, now: float = 0.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


def usage(model=SMALL, input_tokens=None, output_tokens=None, cache_read=None, cache_write=None, cost=None):
    """Build a ``ModelUsage`` with every counter optional."""
    return ModelUsage(model, input_tokens, output_tokens, cache_read, cache_write, cost)


def make_run(
    *,
    total=None,
    models=(),
    input_tokens=None,
    output_tokens=None,
    cache_read=None,
    cache_write=None,
    error=None,
    has_result=True,
):
    """Build an ``AgentRun`` by hand."""
    result: Optional[AgentResult] = None
    if has_result:
        result = AgentResult(
            session_id="s",
            is_error=False,
            subtype=None,
            result=None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cache_read_tokens=cache_read,
            cache_write_tokens=cache_write,
            total_cost_usd=total,
            structured_output=None,
            model_usage=tuple(models),
        )
    return agent_runner.AgentRun(
        agent=AGENT, result=result, pid=1, returncode=0, timed_out=False, error=error
    )


def cost_of(run, table, allowance=ALLOWANCE):
    return spending.agent_cost(run, table, allowance)


@pytest.mark.parametrize("value,expected", [(0, 0.0), (0.0, 0.0), (3, 3.0), (0.42, 0.42), (10**300, 1e300)])
def test_as_amount_accepts_real_non_negative_finite_numbers(value, expected):
    assert spending.as_amount(value) == expected


@pytest.mark.parametrize("value", BAD_AMOUNTS + [[], {}, object()])
def test_as_amount_rejects_everything_else(value):
    assert spending.as_amount(value) is None


def test_reported_total_wins_over_model_usage(table):
    run = make_run(total=0.42, models=[usage(cost=99.0)])

    charge = cost_of(run, table)

    assert (charge.cost_usd, charge.source, charge.agent) == (0.42, spending.SOURCE_REPORTED, AGENT)
    assert charge.cost_micro_usd == 420000


def test_reported_zero_is_valid(table):
    charge = cost_of(make_run(total=0, models=[usage(cost=5.0)]), table)

    assert (charge.cost_usd, charge.cost_micro_usd, charge.source) == (0, 0, spending.SOURCE_REPORTED)


@pytest.mark.parametrize("bad", BAD_AMOUNTS)
def test_invalid_reported_total_is_not_used(table, bad):
    run = make_run(total=bad, models=[usage(cost=0.3)])

    charge = cost_of(run, table)

    assert charge.source == spending.SOURCE_ESTIMATED
    assert charge.cost_usd == pytest.approx(0.3)


def test_model_costs_are_added(table):
    run = make_run(models=[usage("a", cost=0.25), usage("b", cost=0.5)])

    charge = cost_of(run, table)

    assert charge.cost_usd == pytest.approx(0.75)
    assert charge.source == spending.SOURCE_ESTIMATED


def test_model_without_cost_uses_tokens_and_its_own_price(table):
    run = make_run(models=[usage("a", cost=0.5), usage(SMALL, input_tokens=MILLION, output_tokens=MILLION)])

    assert cost_of(run, table).cost_usd == pytest.approx(0.5 + 1 + 10)


def test_unknown_model_without_cost_pays_the_maximum_price(table):
    run = make_run(models=[usage("mystery", output_tokens=MILLION)])

    assert cost_of(run, table).cost_usd == pytest.approx(30)


def test_every_token_column_uses_its_own_price(table):
    run = make_run(
        models=[usage(SMALL, input_tokens=MILLION, output_tokens=MILLION, cache_read=MILLION, cache_write=MILLION)]
    )

    assert cost_of(run, table).cost_usd == pytest.approx(13.1)


@pytest.mark.parametrize("bad", [None, True, -0.5, float("nan"), float("inf"), 10**400])
def test_invalid_model_cost_falls_back_to_its_tokens(table, bad):
    run = make_run(models=[usage(SMALL, input_tokens=MILLION, cost=bad)])

    assert cost_of(run, table).cost_usd == pytest.approx(1)


def test_model_with_zero_cost_keeps_it_even_with_tokens(table):
    run = make_run(models=[usage(SMALL, input_tokens=MILLION, cost=0.0)])

    assert cost_of(run, table).cost_usd == 0.0


@pytest.mark.parametrize("bad", [None, True, -1, float("nan")])
def test_a_bad_token_counter_counts_as_zero_when_another_is_valid(table, bad):
    run = make_run(models=[usage(SMALL, input_tokens=MILLION, output_tokens=bad, cache_read=bad, cache_write=bad)])

    charge = cost_of(run, table)

    assert charge.cost_usd == pytest.approx(1)
    assert charge.source == spending.SOURCE_ESTIMATED


def test_model_with_no_valid_cost_or_tokens_skips_to_top_level_usage(table):
    run = make_run(
        models=[usage("a", cost=0.5), usage("b", input_tokens=-1, output_tokens=None, cost=-3)],
        input_tokens=MILLION,
    )

    charge = cost_of(run, table)

    assert charge.cost_usd == pytest.approx(3)
    assert charge.source == spending.SOURCE_ESTIMATED


def test_overflowing_model_estimate_skips_to_top_level_usage(table):
    run = make_run(models=[usage(SMALL, cache_write=1e308)], output_tokens=MILLION)

    assert cost_of(run, table).cost_usd == pytest.approx(30)


def test_sum_of_model_costs_that_overflows_skips_to_top_level_usage(table):
    run = make_run(models=[usage("a", cost=1.7e308), usage("b", cost=1.7e308)], input_tokens=MILLION)

    assert cost_of(run, table).cost_usd == pytest.approx(3)


def test_empty_model_usage_uses_top_level_usage_at_maximum_price(table):
    run = make_run(input_tokens=MILLION, output_tokens=MILLION, cache_read=MILLION, cache_write=MILLION)

    charge = cost_of(run, table)

    assert charge.cost_usd == pytest.approx(3 + 30 + 0.3 + 6)
    assert charge.source == spending.SOURCE_ESTIMATED


def test_top_level_usage_with_one_valid_counter_counts_the_rest_as_zero(table):
    run = make_run(output_tokens=MILLION, input_tokens=True, cache_read=-4)

    assert cost_of(run, table).cost_usd == pytest.approx(30)


def test_overflowing_top_level_estimate_charges_the_allowance(table):
    run = make_run(cache_write=1e308)

    charge = cost_of(run, table, 1.5)

    assert (charge.cost_usd, charge.source) == (1.5, spending.SOURCE_ASSUMED)


@pytest.mark.parametrize(
    "run_kwargs",
    [
        {"has_result": False, "error": agent_runner.ERROR_TIMEOUT},
        {"has_result": False, "error": agent_runner.ERROR_UNREADABLE_OUTPUT},
        {"models": [usage(input_tokens=None)], "input_tokens": -5},
    ],
)
def test_nothing_usable_charges_the_whole_allowance(table, run_kwargs):
    charge = cost_of(make_run(**run_kwargs), table, 1.25)

    assert (charge.cost_usd, charge.cost_micro_usd, charge.source) == (1.25, 1250000, spending.SOURCE_ASSUMED)


def session_tokens(**overrides):
    """Build a ``SessionUsage`` (imported here so each test fails on its own)."""
    import session_usage

    values = dict(input_tokens=0, output_tokens=0, cache_read_tokens=0, cache_write_tokens=0, model=None)
    values.update(overrides)
    return session_usage.SessionUsage(**values)


def test_session_usage_without_a_result_is_charged_at_the_maximum_price(table):
    run = make_run(has_result=False, error=agent_runner.ERROR_TIMEOUT)
    tokens = session_tokens(output_tokens=MILLION)

    charge = spending.agent_cost(run, table, 5.0, session_usage=tokens)

    assert (charge.cost_usd, charge.source) == (pytest.approx(30), spending.SOURCE_SESSION)
    assert spending.SOURCE_SESSION == "session"


def test_every_session_token_column_uses_its_own_maximum_price(table):
    run = make_run(has_result=False, error=agent_runner.ERROR_TIMEOUT)
    tokens = session_tokens(
        input_tokens=MILLION, output_tokens=MILLION, cache_read_tokens=MILLION, cache_write_tokens=MILLION
    )

    charge = spending.agent_cost(run, table, 100.0, session_usage=tokens)

    assert charge.cost_usd == pytest.approx(3 + 30 + 0.3 + 6)


def test_reported_cost_wins_over_session_usage(table):
    run = make_run(total=0.42)

    charge = spending.agent_cost(run, table, 5.0, session_usage=session_tokens(output_tokens=MILLION))

    assert (charge.cost_usd, charge.source) == (0.42, spending.SOURCE_REPORTED)


def test_model_usage_wins_over_session_usage(table):
    run = make_run(models=[usage(cost=0.5)])

    charge = spending.agent_cost(run, table, 5.0, session_usage=session_tokens(output_tokens=MILLION))

    assert (charge.cost_usd, charge.source) == (0.5, spending.SOURCE_ESTIMATED)


def test_without_session_usage_the_allowance_is_still_assumed(table):
    run = make_run(has_result=False, error=agent_runner.ERROR_TIMEOUT)

    charge = spending.agent_cost(run, table, 1.25, session_usage=None)

    assert (charge.cost_usd, charge.source) == (1.25, spending.SOURCE_ASSUMED)


def test_overflowing_session_estimate_falls_back_to_the_allowance(table):
    run = make_run(has_result=False, error=agent_runner.ERROR_TIMEOUT)

    charge = spending.agent_cost(run, table, 1.5, session_usage=session_tokens(cache_write_tokens=1e308))

    assert (charge.cost_usd, charge.source) == (1.5, spending.SOURCE_ASSUMED)


def test_binary_missing_ignores_session_usage(table):
    run = make_run(has_result=False, error=agent_runner.ERROR_BINARY_MISSING)

    charge = spending.agent_cost(run, table, 1.5, session_usage=session_tokens(output_tokens=MILLION))

    assert (charge.cost_usd, charge.source) == (0.0, spending.SOURCE_NOT_STARTED)


def test_meter_charge_uses_the_session_usage(table):
    meter, _ = make_meter(table, budget=100)
    run = make_run(has_result=False, error=agent_runner.ERROR_TIMEOUT)

    meter.charge(run, spending.Allowance(2.0, 600), session_usage=session_tokens(output_tokens=MILLION))

    assert meter.charges[-1].source == spending.SOURCE_SESSION
    assert meter.spent_micro_usd == 30 * MICRO


def test_binary_missing_charges_nothing(table):
    run = make_run(has_result=False, error=agent_runner.ERROR_BINARY_MISSING)

    charge = cost_of(run, table, 4.0)

    assert (charge.cost_usd, charge.cost_micro_usd, charge.source) == (0, 0, spending.SOURCE_NOT_STARTED)


@pytest.mark.parametrize(
    "cost,micro",
    [(0.0000001, 1), (0.000001, 1), (0.0000011, 2), (0, 0), (1.1, 1100000), (2.2, 2200000), (0.1, 100000)],
)
def test_cost_is_rounded_up_to_whole_micro_usd(table, cost, micro):
    assert cost_of(make_run(total=cost), table).cost_micro_usd == micro


def test_charge_is_immutable(table):
    charge = cost_of(make_run(total=1), table)

    with pytest.raises(dataclasses.FrozenInstanceError):
        charge.cost_usd = 5


def make_meter(table, budget=5, agent=900, total=3600, clock=None):
    clock = clock or FakeClock()
    limits = request.Limits(budget_usd=budget, agent_timeout_s=agent, total_timeout_s=total)
    return spending.RunMeter(limits, table, clock=clock), clock


@pytest.mark.parametrize("bad", [0, -1, float("nan"), float("inf"), True, 10**400])
@pytest.mark.parametrize("field", ["budget_usd", "agent_timeout_s", "total_timeout_s"])
def test_invalid_limits_are_rejected(table, field, bad):
    values = {"budget_usd": 5, "agent_timeout_s": 900, "total_timeout_s": 3600}
    values[field] = bad

    with pytest.raises(ValueError, match=field):
        spending.RunMeter(request.Limits(**values), table)


def test_default_clock_is_monotonic_time(table):
    meter = spending.RunMeter(request.Limits(5, 900, 3600), table)

    assert 0 <= meter.elapsed_s < 5


def test_new_run_gets_the_default_allowance(table):
    meter, _ = make_meter(table)

    decision = meter.next_allowance()

    assert decision.allowance == spending.Allowance(budget_usd=5.0, timeout_s=900)
    assert decision.stop_reason is None


def test_reasons_are_the_spanish_texts():
    assert spending.STOP_BUDGET == "tope de gasto"
    assert spending.STOP_TIME == "tope de tiempo"


def test_reaching_the_budget_exactly_is_not_exceeding_it(table):
    meter, _ = make_meter(table)
    allowance = meter.next_allowance().allowance

    results = [meter.charge(make_run(total=cost), allowance) for cost in (1.1, 2.2, 1.7)]

    assert results == [None, None, None]
    assert meter.spent_micro_usd == 5 * MICRO
    assert meter.spent_usd == 5.0
    assert meter.remaining_usd == 0.0
    decision = meter.next_allowance()
    assert decision.allowance is None
    assert decision.stop_reason == spending.STOP_BUDGET


def test_exceeding_the_budget_returns_the_reason(table):
    meter, _ = make_meter(table)

    reason = meter.charge(make_run(total=5.000001), spending.Allowance(5.0, 900))

    assert reason == spending.STOP_BUDGET


def test_remaining_budget_is_truncated_to_cents(table):
    meter, _ = make_meter(table, budget=1.239)

    assert meter.next_allowance().allowance.budget_usd == 1.23


def test_remaining_budget_of_one_cent_is_delivered(table):
    meter, _ = make_meter(table, budget=5)
    meter.charge(make_run(total=4.980001), spending.Allowance(5.0, 900))

    assert meter.next_allowance().allowance.budget_usd == 0.01


def test_remaining_budget_below_one_cent_stops(table):
    meter, _ = make_meter(table, budget=5)
    meter.charge(make_run(total=4.990001), spending.Allowance(5.0, 900))

    decision = meter.next_allowance()

    assert decision.allowance is None
    assert decision.stop_reason == spending.STOP_BUDGET


def test_remaining_usd_reflects_spending(table):
    meter, _ = make_meter(table)
    meter.charge(make_run(total=1.5), spending.Allowance(5.0, 900))

    assert meter.remaining_usd == 3.5
    assert meter.spent_usd == 1.5


def test_timeout_is_limited_by_what_is_left_of_the_run(table):
    meter, clock = make_meter(table)
    clock.now = 3000

    assert meter.next_allowance().allowance.timeout_s == 600


def test_timeout_is_limited_by_the_agent_timeout(table):
    meter, clock = make_meter(table)
    clock.now = 2000

    assert meter.next_allowance().allowance.timeout_s == 900


def test_timeout_is_truncated_to_whole_seconds(table):
    meter, clock = make_meter(table)
    clock.now = 3598.5

    assert meter.next_allowance().allowance.timeout_s == 1


def test_one_second_left_is_delivered(table):
    meter, clock = make_meter(table)
    clock.now = 3599

    decision = meter.next_allowance()

    assert decision.allowance.timeout_s == 1
    assert decision.stop_reason is None


def test_half_a_second_left_stops_for_time(table):
    meter, clock = make_meter(table)
    clock.now = 3599.5

    decision = meter.next_allowance()

    assert decision.allowance is None
    assert decision.stop_reason == spending.STOP_TIME


def test_reaching_the_total_time_exactly_is_not_exceeding_it(table):
    meter, clock = make_meter(table)
    clock.now = 3600

    assert meter.next_allowance().stop_reason == spending.STOP_TIME
    assert meter.charge(make_run(total=0.1), spending.Allowance(5.0, 900)) is None


def test_exceeding_the_total_time_returns_the_reason(table):
    meter, clock = make_meter(table)
    clock.now = 3600.001

    assert meter.charge(make_run(total=0.1), spending.Allowance(5.0, 900)) == spending.STOP_TIME


def test_no_budget_and_no_time_reports_the_budget(table):
    meter, clock = make_meter(table)
    meter.charge(make_run(total=5.0), spending.Allowance(5.0, 900))
    clock.now = 3600

    assert meter.next_allowance().stop_reason == spending.STOP_BUDGET


def test_budget_and_time_exceeded_together_report_the_budget(table):
    meter, clock = make_meter(table)
    clock.now = 4000

    assert meter.charge(make_run(total=6.0), spending.Allowance(5.0, 900)) == spending.STOP_BUDGET


def test_clock_that_goes_back_never_gives_negative_elapsed(table):
    meter, clock = make_meter(table, clock=FakeClock(10))
    clock.now = 5

    assert meter.elapsed_s == 0


def test_elapsed_is_measured_from_creation(table):
    meter, clock = make_meter(table, clock=FakeClock(10))
    clock.now = 25

    assert meter.elapsed_s == 15


def test_agent_without_readable_cost_costs_its_whole_allowance(table):
    meter, _ = make_meter(table)

    meter.charge(make_run(has_result=False, error=agent_runner.ERROR_TIMEOUT), spending.Allowance(2.0, 900))

    assert meter.spent_usd == 2.0


def test_charges_keep_order_source_and_are_a_tuple(table):
    meter, _ = make_meter(table)
    allowance = spending.Allowance(2.0, 900)

    meter.charge(make_run(total=0.5), allowance)
    meter.charge(make_run(has_result=False, error=agent_runner.ERROR_BINARY_MISSING), allowance)
    meter.charge(make_run(has_result=False, error=agent_runner.ERROR_TIMEOUT), allowance)

    assert isinstance(meter.charges, tuple)
    assert [charge.source for charge in meter.charges] == [
        spending.SOURCE_REPORTED,
        spending.SOURCE_NOT_STARTED,
        spending.SOURCE_ASSUMED,
    ]
    assert [charge.cost_micro_usd for charge in meter.charges] == [500000, 0, 2000000]


def test_huge_budget_is_delivered_finite(table):
    meter, _ = make_meter(table, budget=10**300)

    budget = meter.next_allowance().allowance.budget_usd

    assert math.isfinite(budget) and budget > 0


@pytest.mark.parametrize("spent", [0, 1.07, 2.5, 4.123, 4.9])
def test_delivered_values_have_no_scientific_notation_and_are_accepted_by_claude_args(table, spent):
    meter, clock = make_meter(table)
    meter.charge(make_run(total=spent), spending.Allowance(5.0, 900))
    clock.now = 1234.5
    allowance = meter.next_allowance().allowance

    budget_text, timeout_text = str(allowance.budget_usd), str(allowance.timeout_s)
    args = claude_command.claude_args(
        AGENT, "/factory", allowance.budget_usd, allowance.timeout_s, None, None
    )

    assert "e" not in budget_text and "e" not in timeout_text
    assert budget_text in args and timeout_text in args


def test_clean_amounts_do_not_accumulate_float_error(table):
    meter, _ = make_meter(table, budget=0.3)
    allowance = spending.Allowance(0.3, 900)

    first = meter.charge(make_run(total=0.1), allowance)
    second = meter.charge(make_run(total=0.2), allowance)

    assert (first, second) == (None, None)
    assert meter.spent_micro_usd == 300000


def test_sources_are_the_documented_words():
    assert spending.SOURCE_REPORTED == "reported"
    assert spending.SOURCE_ESTIMATED == "estimated"
    assert spending.SOURCE_ASSUMED == "assumed"
    assert spending.SOURCE_NOT_STARTED == "not_started"


def test_invalid_limit_message_names_the_limit(table):
    with pytest.raises(ValueError) as caught:
        spending.RunMeter(request.Limits(0, 900, 3600), table)

    assert str(caught.value) == "budget_usd must be a finite number greater than 0"


def test_value_objects_are_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        spending.Allowance(1.0, 1).budget_usd = 2.0
    with pytest.raises(dataclasses.FrozenInstanceError):
        spending.LaunchDecision(None, None).stop_reason = "x"


def test_meter_prices_tokens_with_its_table(table):
    meter, _ = make_meter(table)
    run = make_run(models=[usage(SMALL, input_tokens=MILLION)])

    meter.charge(run, spending.Allowance(5.0, 900))

    assert meter.spent_micro_usd == 1 * MICRO


def test_agent_timeout_under_one_second_stops_for_time(table):
    meter, _ = make_meter(table, agent=0.5)

    decision = meter.next_allowance()

    assert decision.allowance is None
    assert decision.stop_reason == spending.STOP_TIME


def test_agent_timeout_of_exactly_one_second_is_delivered(table):
    meter, _ = make_meter(table, agent=1)

    assert meter.next_allowance().allowance == spending.Allowance(5.0, 1)


def test_agent_timeout_is_truncated_to_whole_seconds(table):
    meter, _ = make_meter(table, agent=1.9)

    assert meter.next_allowance().allowance.timeout_s == 1


def test_short_agent_timeout_and_no_budget_report_the_budget(table):
    meter, _ = make_meter(table, budget=0.001, agent=0.5)

    assert meter.next_allowance().stop_reason == spending.STOP_BUDGET


def test_invalid_allowance_charges_what_is_left_of_the_budget(table):
    meter, _ = make_meter(table)
    meter.charge(make_run(total=1.5), spending.Allowance(5.0, 900))
    unusable = make_run(has_result=False, error=agent_runner.ERROR_TIMEOUT)

    meter.charge(unusable, spending.Allowance(float("nan"), 900))

    assert meter.spent_usd == 5.0
    assert meter.charges[-1].source == spending.SOURCE_ASSUMED
    assert meter.charges[-1].cost_micro_usd == 3500000


def test_absurd_spending_does_not_raise_from_the_properties(table):
    meter, _ = make_meter(table, budget=10**308)
    allowance = spending.Allowance(5.0, 900)
    meter.charge(make_run(total=1.7e308), allowance)
    meter.charge(make_run(total=1.7e308), allowance)

    try:
        spent, remaining = meter.spent_usd, meter.remaining_usd
    except OverflowError:
        pytest.fail("spent_usd and remaining_usd must not raise OverflowError")

    assert spent == math.inf
    assert remaining == 0.0
