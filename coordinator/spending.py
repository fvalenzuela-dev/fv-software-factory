"""What each agent cost and whether another one may be launched.

``agent_cost`` prices one ``AgentRun`` and ``RunMeter`` adds the charges of a run, measures
its time and says what the next agent may spend. Money is kept as whole micro-USD (each
charge rounded up) so floats never add up to a false excess. Nothing here launches
processes or touches git, ``board.json`` or ``traces.db``. The reasons a person reads are
in Spanish; internal ``ValueError`` messages stay in English.
"""

import math
import time
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Callable, List, Optional, Tuple

import agent_runner
import pricing
import session_usage as session_usage_module
from request import Limits
from sandbox_config import check_positive_number

STOP_BUDGET = "tope de gasto"
STOP_TIME = "tope de tiempo"

SOURCE_REPORTED = "reported"
SOURCE_ESTIMATED = "estimated"
SOURCE_SESSION = "session"
SOURCE_ASSUMED = "assumed"
SOURCE_NOT_STARTED = "not_started"

MICRO_USD_PER_USD = 1_000_000
MICRO_USD_PER_CENT = 10_000
CENTS_PER_USD = 100
MIN_ALLOWANCE_CENTS = 1
MIN_ALLOWANCE_SECONDS = 1
NO_COST = 0.0

TOKEN_FIELDS = ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
INVALID_LIMIT_MESSAGE = "{name} must be a finite number greater than 0"


def as_amount(value: Any) -> Optional[float]:
    """Return ``value`` as a float if it is a real, finite number that is not negative.

    This is the only reader of the figures of a Claude output: a ``bool``, text, ``None``,
    a negative, ``NaN``, ``inf`` or an integer too large for a float all give ``None``.

    Args:
        value: Figure read from the output of Claude Code.

    Returns:
        The amount, or ``None`` if it cannot be trusted.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        amount = float(value)
    except OverflowError:
        return None
    return amount if math.isfinite(amount) and amount >= 0 else None


def _micro_usd(amount: float, rounding: Callable[[Fraction], int]) -> int:
    """Return ``amount`` USD as whole micro-USD using its decimal text, not its binary value."""
    return rounding(Fraction(repr(amount)) * MICRO_USD_PER_USD)


def _usd(micro_usd: int) -> float:
    """Return whole micro-USD as USD, or ``inf`` if the amount does not fit in a float."""
    try:
        return micro_usd / MICRO_USD_PER_USD
    except OverflowError:
        return math.inf


@dataclass(frozen=True)
class AgentCharge:
    """What one agent cost.

    Attributes:
        agent: Agent name.
        cost_usd: Cost in USD before rounding.
        cost_micro_usd: Cost in whole micro-USD, rounded up.
        source: ``reported``, ``estimated``, ``session``, ``assumed`` or ``not_started``.
    """

    agent: str
    cost_usd: float
    cost_micro_usd: int
    source: str


@dataclass(frozen=True)
class Allowance:
    """What an agent may spend.

    Attributes:
        budget_usd: Spending cap in USD, truncated to cents.
        timeout_s: Timeout in whole seconds.
    """

    budget_usd: float
    timeout_s: int


@dataclass(frozen=True)
class LaunchDecision:
    """Answer to "may another agent be launched?".

    Attributes:
        allowance: What the next agent may spend, or ``None`` if none may be launched.
        stop_reason: ``STOP_BUDGET`` or ``STOP_TIME`` when ``allowance`` is ``None``.
    """

    allowance: Optional[Allowance]
    stop_reason: Optional[str]


def _token_amounts(source: Any) -> Optional[Tuple[float, ...]]:
    """Return the four token counters of ``source`` with a missing one as 0.

    Args:
        source: A ``ModelUsage`` or an ``AgentRun``.

    Returns:
        The counters, or ``None`` if none of them is a valid amount.
    """
    amounts = [as_amount(getattr(source, field)) for field in TOKEN_FIELDS]
    if all(amount is None for amount in amounts):
        return None
    return tuple(NO_COST if amount is None else amount for amount in amounts)


def _model_usage_cost(run: agent_runner.AgentRun, table: pricing.PriceTable) -> Optional[float]:
    """Return the sum of the cost of each model, or ``None`` if any of them is unusable."""
    if not run.model_usage:
        return None
    costs: List[float] = []
    for item in run.model_usage:
        cost = as_amount(item.cost_usd)
        if cost is None:
            tokens = _token_amounts(item)
            if tokens is None:
                return None
            cost = pricing.estimate_cost_usd(pricing.price_for(table, item.model), *tokens)
            if cost is None:
                return None
        costs.append(cost)
    total = sum(costs)
    return total if math.isfinite(total) else None


def _top_level_cost(run: agent_runner.AgentRun, table: pricing.PriceTable) -> Optional[float]:
    """Return the cost of the top level ``usage`` at the maximum price, or ``None``."""
    tokens = _token_amounts(run)
    if tokens is None:
        return None
    return pricing.estimate_cost_usd(pricing.max_price(table), *tokens)


def _session_cost(
    session_usage: Optional[session_usage_module.SessionUsage], table: pricing.PriceTable
) -> Optional[float]:
    """Return the cost of the tokens of the session at the maximum price, or ``None``."""
    if session_usage is None:
        return None
    return pricing.estimate_cost_usd(
        pricing.max_price(table),
        session_usage.input_tokens,
        session_usage.output_tokens,
        session_usage.cache_read_tokens,
        session_usage.cache_write_tokens,
    )


def _charge(run: agent_runner.AgentRun, cost: float, source: str) -> AgentCharge:
    """Build the charge of ``run``, rounding its cost up to whole micro-USD."""
    return AgentCharge(run.agent, cost, _micro_usd(cost, math.ceil), source)


def agent_cost(
    run: agent_runner.AgentRun,
    table: pricing.PriceTable,
    allowance_usd: float,
    session_usage: Optional[session_usage_module.SessionUsage] = None,
) -> AgentCharge:
    """Return what ``run`` cost, never underestimating.

    Order: the cost reported by Claude Code; the sum of ``modelUsage`` (each model by its
    own cost or, without one, its tokens by the table); the top level ``usage`` at the
    maximum price; the tokens of its session (``session_usage``, read from the traces when
    the output was lost) at the maximum price, so a cut agent is not underestimated; and, if
    nothing is usable, the whole ``allowance_usd`` the agent received. A process that never
    started costs 0.

    Args:
        run: Outcome of the agent launch.
        table: Fallback price table.
        allowance_usd: Spending cap the agent received.
        session_usage: Tokens of the session of the agent, or ``None`` if there is no data.

    Returns:
        The charge, with the source of the figure.
    """
    if run.error == agent_runner.ERROR_BINARY_MISSING:
        return _charge(run, NO_COST, SOURCE_NOT_STARTED)
    reported = as_amount(run.total_cost_usd)
    if reported is not None:
        return _charge(run, reported, SOURCE_REPORTED)
    for cost in (_model_usage_cost(run, table), _top_level_cost(run, table)):
        if cost is not None:
            return _charge(run, cost, SOURCE_ESTIMATED)
    session_cost = _session_cost(session_usage, table)
    if session_cost is not None:
        return _charge(run, session_cost, SOURCE_SESSION)
    return _charge(run, as_amount(allowance_usd) or NO_COST, SOURCE_ASSUMED)


class RunMeter:
    """Money and time of one run, and what the next agent may spend.

    Args:
        limits: Budget and timeouts of the run.
        table: Fallback price table.
        clock: Monotonic clock in seconds, injected so tests control time.

    Raises:
        ValueError: If a limit is not a finite number greater than 0.
    """

    def __init__(self, limits: Limits, table: pricing.PriceTable, clock: Callable[[], float] = time.monotonic) -> None:
        for name in ("budget_usd", "agent_timeout_s", "total_timeout_s"):
            check_positive_number(getattr(limits, name), INVALID_LIMIT_MESSAGE.format(name=name))
        self._limits = limits
        self._table = table
        self._clock = clock
        self._started = clock()
        self._budget_micro_usd = _micro_usd(limits.budget_usd, math.floor)
        self._charges: List[AgentCharge] = []
        self.spent_micro_usd = 0

    @property
    def spent_usd(self) -> float:
        """USD spent so far."""
        return _usd(self.spent_micro_usd)

    @property
    def remaining_usd(self) -> float:
        """USD left of the budget, never negative."""
        return _usd(max(self._budget_micro_usd - self.spent_micro_usd, 0))

    @property
    def elapsed_s(self) -> float:
        """Seconds since the run started, never negative."""
        return max(self._clock() - self._started, 0)

    @property
    def charges(self) -> Tuple[AgentCharge, ...]:
        """Every charge, in order."""
        return tuple(self._charges)

    def next_allowance(self) -> LaunchDecision:
        """Return what the next agent may spend, or why none may be launched.

        The budget is truncated to cents and the time to whole seconds, and the time is
        also limited by the agent timeout; less than one second of either is a stop. With nothing left of both, the reason is the
        budget.

        Returns:
            The allowance, or ``None`` with ``STOP_BUDGET`` or ``STOP_TIME``.
        """
        cents = (self._budget_micro_usd - self.spent_micro_usd) // MICRO_USD_PER_CENT
        timeout_s = math.floor(
            min(self._limits.agent_timeout_s, self._limits.total_timeout_s - self.elapsed_s)
        )
        if cents < MIN_ALLOWANCE_CENTS:
            return LaunchDecision(None, STOP_BUDGET)
        if timeout_s < MIN_ALLOWANCE_SECONDS:
            return LaunchDecision(None, STOP_TIME)
        return LaunchDecision(Allowance(cents / CENTS_PER_USD, timeout_s), None)

    def charge(
        self,
        run: agent_runner.AgentRun,
        allowance: Allowance,
        session_usage: Optional[session_usage_module.SessionUsage] = None,
    ) -> Optional[str]:
        """Charge ``run`` and say whether the run went over a limit.

        Reaching a limit exactly is not exceeding it.

        Args:
            run: Outcome of the agent that just ended.
            allowance: What that agent received.
            session_usage: Tokens of the session of the agent when its output was lost, or ``None``.

        Returns:
            ``STOP_BUDGET`` or ``STOP_TIME`` if a limit was exceeded (the budget first),
            otherwise ``None``.
        """
        cap = allowance.budget_usd if as_amount(allowance.budget_usd) is not None else self.remaining_usd
        charge = agent_cost(run, self._table, cap, session_usage)
        self._charges.append(charge)
        self.spent_micro_usd += charge.cost_micro_usd
        if self.spent_micro_usd > self._budget_micro_usd:
            return STOP_BUDGET
        if self.elapsed_s > self._limits.total_timeout_s:
            return STOP_TIME
        return None
