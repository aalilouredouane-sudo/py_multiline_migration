"""Decision helper: what each severity law implies for a scenario LoB, and the law proposed.

For a scenario LoB, the Lognormal, the Weibull and the Generalized Pareto (GPD) have two parameters
for two scenario points: each of them goes exactly through both scenarios (285 LoBs out of 285 in the
sample folder). The fitting error of the R decision helper is then 0 for the three laws and cannot
tell them apart. The laws differ outside the two points: below RP1, beyond RP2 and on the mean.
The decision helper therefore shows, for every law:

    reproduces      the OEP of the LoB goes through both scenarios (within 1e-6)
    mean event loss mean loss of an event, capped at the PML as in the simulation
    mean annual     LoB frequency x mean event loss (the contribution of the LoB to the mean)
    OEP             loss at RP 2, 3 and the return periods of the reports (5 to 2000), capped at the PML
                    (every value in details/ and in the full table of the page)
    PML RP          return period at which the OEP of the LoB reaches the PML (inf if never)
    shape           GPD only: xi, the tail index implied by the two scenarios

and, for the LoB, the share of its events beyond each scenario loss ("1 event in N exceeds Loss1"):
the scenarios are points of the OEP (largest loss of the year), the frequency of the LoB decides which
share of the events they leave above them, hence the shape of the severity. The same for every law
that reproduces the scenarios: P(X > Loss) = 1 - pgf^-1(1 - 1 / RP).

It proposes the Lognormal (DEFAULT_LAW) for every scenario LoB it reproduces. The Lognormal is
the middle law of the three at RP 200 and 1000 in about half of the LoBs, it never degenerates
(no upper bound, finite mean), and its tail moves less than the GPD one when a scenario moves
(study of the sample folder in docs/decision_helper.md). The proposal is a default, not a
verdict: the flags below say where the choice matters or where the scenarios look inconsistent.

Flags (warnings of the peril, location = the LoB):

    DH-LAW-MATTERS   the three laws differ by more than SPREAD_LIMIT at RP 200: the choice changes
                     the result, it must be looked at and justified
    DH-GPD-HEAVY     GPD xi >= 1: the scenarios imply an infinite mean (Loss2 very large against Loss1)
    DH-GPD-BOUNDED   GPD xi < 0 with an upper bound below the PML: the scenarios imply that losses
                     stop before the PML
    DH-PML-REACHED   the proposed law or the current law reaches the PML at or before RP 200: the cap
                     at the PML acts in the STEC (a very bad sign: the PML looks too low for the scenarios)
    DH-NO-PROPOSAL   the default law does not reproduce the scenarios: no law proposed
"""

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.integrate import quad

from multiline.common.issues import IssueLog
from multiline.common.layout import DISTRIBUTIONS_FILE, SCENARIOS_FILE
from multiline.common.model import REPORTED_RETURN_PERIODS, SeverityLaw
from multiline.frequency.laws import peril_frequency, thin
from multiline.severity.fitting import FITTED_LAWS, fit_law, reproduces_scenarios
from multiline.severity.oep import oep_loss, oep_return_period

DEFAULT_LAW = SeverityLaw.LOGNORMAL
COMPARED_LAWS = (SeverityLaw.LOGNORMAL, SeverityLaw.WEIBULL, SeverityLaw.GPD)   # the two-parameter laws
KEY_RETURN_PERIOD = 200
TAIL_RETURN_PERIOD = 1000
SPREAD_LIMIT = 0.10          # DH-LAW-MATTERS when the compared laws differ by more at RP 200
LOW_RETURN_PERIODS = (2, 3)  # low return periods, kept in the tables (empty below the smallest RP of the LoB)
RETURN_PERIODS = LOW_RETURN_PERIODS + tuple(REPORTED_RETURN_PERIODS)


@dataclass
class LawView:
    """What one fitted law implies for a LoB."""

    law: SeverityLaw
    ok: bool                         # the fit succeeded
    reproduces: bool = False         # goes through both scenarios
    message: str = ""                # why the fit failed
    severity: object = None
    mean_event_loss: float = math.nan     # capped at the PML
    mean_annual_loss: float = math.nan
    oep: tuple = ()                  # loss at RETURN_PERIODS, capped at the PML (NaN below the smallest RP)
    pml_return_period: float = math.nan   # inf when the law never reaches the PML
    shape: float = math.nan          # GPD xi


@dataclass
class LobAdvice:
    """Decision Helper result for one LoB: the fit of every law and the proposed law."""
    name: str
    custom: bool
    miss_factor: float
    frequency: object = None         # thinned frequency of the LoB
    scenario: object = None
    current_law: SeverityLaw = None  # Distributions_LoB.csv (None: no file, LoB missing or unknown law)
    proposed_law: SeverityLaw = None
    laws: dict = field(default_factory=dict)   # SeverityLaw -> LawView
    spread_key: float = math.nan     # (max - min) / min of the compared laws at KEY_RETURN_PERIOD
    spread_tail: float = math.nan    # same at TAIL_RETURN_PERIOD
    events_per_exceedance: tuple = ()  # (N1, N2): 1 event of the LoB in N exceeds Loss1, Loss2
    flags: list = field(default_factory=list)  # codes raised for the LoB

    @property
    def changes(self):
        """The proposed law differs from the current one (a method effect in the year-on-year analysis)."""
        return (self.proposed_law is not None and self.current_law is not None
                and self.proposed_law is not self.current_law)


@dataclass
class PerilAdvice:
    frequency: object
    lobs: dict = field(default_factory=dict)   # LoB name -> LobAdvice, sorted by name


def capped_mean(severity, threshold, pml):
    """E[min(X, PML)] = threshold + integral of the survival from the threshold to min(PML, upper bound)."""
    upper = min(pml, severity.upper_bound)
    if not upper > threshold:
        return float(upper)

    def survival(x):
        return float(severity.survival(np.asarray([x], dtype=float))[0])
    # breakpoints over the decades of the range help quad on long, steep tails
    start = max(threshold, 1.0)
    points = list(np.geomspace(start, upper, 12)[1:-1]) if upper > start * 10 else None
    area, _ = quad(survival, threshold, upper, limit=200, points=points)
    return float(threshold + area)


def law_view(law, scenario, frequency):
    """Fit one law on the scenarios of a LoB and describe what it implies."""
    fit = fit_law(law, scenario, frequency)
    if not fit.ok:
        return LawView(law, ok=False, message=fit.message)
    severity, pml = fit.severity, scenario.pml
    mean_event = capped_mean(severity, scenario.threshold, pml)
    with np.errstate(divide="ignore", invalid="ignore"):
        oep = oep_loss(frequency, severity, np.asarray(RETURN_PERIODS, dtype=float), pml)
        pml_rp = float(oep_return_period(frequency, severity, pml * (1 - 1e-12)))
    if severity.upper_bound < pml:
        pml_rp = math.inf
    return LawView(law, ok=True, reproduces=reproduces_scenarios(frequency, severity, scenario), severity=severity,
                   mean_event_loss=mean_event, mean_annual_loss=frequency.mean * mean_event,
                   oep=tuple(float(v) for v in np.atleast_1d(oep)), pml_return_period=pml_rp,
                   shape=float(severity.parameters().get("ksi", math.nan)) if law is SeverityLaw.GPD else math.nan)


def _at(view, return_period):
    return view.oep[RETURN_PERIODS.index(return_period)]


def _spread(views, return_period):
    values = [_at(v, return_period) for v in views]
    values = [v for v in values if math.isfinite(v) and v > 0]
    return max(values) / min(values) - 1.0 if len(values) >= 2 else math.nan


def events_per_exceedance(frequency, scenario):
    """(N1, N2): one event of the LoB in N exceeds Loss1, Loss2 (any law through the scenarios)."""
    rps = np.asarray([scenario.return_period_1, scenario.return_period_2], dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        exceedance = 1.0 - np.asarray(frequency.inverse_pgf(1.0 - 1.0 / rps), dtype=float)
        return tuple(float(v) for v in 1.0 / exceedance)


def advise_lob(lob, frequency, current_law, log):
    """LobAdvice of one LoB; its flags are added to log (warnings, location = the LoB)."""
    advice = LobAdvice(lob.name, lob.is_custom, lob.miss_factor, frequency, lob.scenario, current_law)
    if lob.is_custom:
        return advice
    scenario = lob.scenario
    advice.events_per_exceedance = events_per_exceedance(frequency, scenario)
    for law in FITTED_LAWS:
        advice.laws[law] = law_view(law, scenario, frequency)
    compared = [advice.laws[law] for law in COMPARED_LAWS if advice.laws[law].ok and advice.laws[law].reproduces]
    advice.spread_key = _spread(compared, KEY_RETURN_PERIOD)
    advice.spread_tail = _spread(compared, TAIL_RETURN_PERIOD)

    def flag(code, message, hint="", file=SCENARIOS_FILE):
        advice.flags.append(code)
        log.warning(code, message, file, lob.name, hint)

    default = advice.laws[DEFAULT_LAW]
    if default.ok and default.reproduces:
        advice.proposed_law = DEFAULT_LAW
    else:
        flag("DH-NO-PROPOSAL", f"the {DEFAULT_LAW.value} does not reproduce the scenarios"
             + (f" ({default.message})" if default.message else ""),
             "choose among the laws that reproduce them, or review the scenarios", DISTRIBUTIONS_FILE)
    if advice.spread_key > SPREAD_LIMIT:
        values = sorted((_at(v, KEY_RETURN_PERIOD), v.law.value) for v in compared)
        flag("DH-LAW-MATTERS", f"the laws differ by {advice.spread_key:.0%} at RP {KEY_RETURN_PERIOD} "
             f"({values[0][1]} {values[0][0]:,.0f} to {values[-1][1]} {values[-1][0]:,.0f})",
             "the choice of law changes the result: look at the curves and justify the law chosen",
             DISTRIBUTIONS_FILE)
    gpd = advice.laws[SeverityLaw.GPD]
    if gpd.ok and gpd.reproduces:
        if gpd.shape >= 1:
            flag("DH-GPD-HEAVY", f"the GPD through the scenarios has a shape xi = {gpd.shape:.2f} >= 1 (infinite "
                 "mean): the scenarios imply an extremely heavy tail",
                 "check Loss2 against Loss1 (Loss2 may be too large, or RP2 too short)")
        elif gpd.shape < 0 and gpd.severity.upper_bound < scenario.pml:
            flag("DH-GPD-BOUNDED", f"the GPD through the scenarios has a shape xi = {gpd.shape:.2f} < 0: losses "
                 f"stop at {gpd.severity.upper_bound:,.0f}, below the PML {scenario.pml:,.0f}",
                 "check the PML and the scenarios (Loss2 may be too close to Loss1)")
    early = [(advice.laws[law].pml_return_period, law, role) for law, role in
             ((advice.proposed_law, "proposed"), (current_law, "current"))
             if law is not None and law in advice.laws and advice.laws[law].ok
             and advice.laws[law].pml_return_period <= KEY_RETURN_PERIOD]
    if early:
        roles = {}
        for rp, law, role in early:                      # the same law can be proposed and current
            roles.setdefault((rp, law), []).append(role)
        parts = [f"the {law.value} ({' and '.join(names)}) at RP {rp:,.0f}" for (rp, law), names in roles.items()]
        flag("DH-PML-REACHED", f"the PML {scenario.pml:,.0f} is reached before RP {KEY_RETURN_PERIOD}: "
             + "; ".join(parts) + ": losses are capped at the PML in the STEC",
             "check the PML against the scenarios: is it really reached that often?")
    return advice


def advise_peril(peril, log=None):
    """PerilAdvice of a peril whose inputs passed the checks (decision helper run)."""
    log = log if log is not None else IssueLog()
    frequency = peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance)
    advice = PerilAdvice(frequency)
    current = peril.current_laws or {}
    for name, lob in peril.lobs.items():
        advice.lobs[name] = advise_lob(lob, thin(frequency, lob.miss_factor), current.get(name), log)
    return advice
