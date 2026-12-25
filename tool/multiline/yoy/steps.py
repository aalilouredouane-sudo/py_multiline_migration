"""Year-on-year analysis: the step engine (docs/yoy.md sections 3 to 7).

Each step starts from the inputs of the previous step and switches one group of inputs from the
previous year (N-1) to N:

    0a  N-1 published      figures of the catfile of the previous year run (read, not computed)
    0b  N-1 recomputed     N-1 inputs, N-1 run settings (simulated and catfile years)
    0c  Run settings       N run settings (only when they differ from those of N-1)
    1   Deleted LoBs       LoBs of N-1 absent from N removed
    2   Frequency          mean and variance of the peril
    3   Miss factors       miss factor of each common LoB
    4   PML                PML of each common fitted LoB
    5   Threshold          threshold of each common fitted LoB
    6   Scenarios          RP1, Loss_RP1, RP2, Loss_RP2 of a fitted LoB; table of a custom LoB
    7   Severity laws      law of a fitted LoB; whole severity of a LoB switching custom <-> fitted
    8   Correlations       correlation matrix of the common LoBs
    9   New LoBs           LoBs of N absent from N-1 added, renamed LoBs under their N names: the
                           inputs are those of N

Every step uses the random numbers of the peril (common random numbers): the move between two
steps is the effect of the inputs switched, not Monte Carlo noise. The random numbers of a LoB are
addressed by its name: until step 8 the renamed LoBs are simulated under their N-1 names (step 0b is
then the run of the N-1 inputs as they are), and take their N names at step 9 (with the noise of
their new random numbers); the figures are shown under the N names. A step is measured on its catfile
(downsizing of its simulation), as the published figures.

A switch that makes the inputs of a LoB invalid (a mix of N-1 and N that neither year has, e.g. the
N PML below the N-1 loss at RP2) is deferred to the next step for that LoB, where it is switched
with the inputs of that step; the frequency, which concerns every LoB, is deferred for the whole
peril. Every deferral is reported. By step 7 every common LoB has its N inputs, which are valid.

Optimisation: a step that switches nothing is not computed (its effect is exactly 0); the LoBs are
calibrated once per distinct input (cache); a step that changes some LoBs only copies the simulated
losses of the others; step 9 is the N run itself.
"""

import math
import time
from dataclasses import dataclass, field, replace

import numpy as np
import pandas as pd

from multiline.common.issues import IssueLog
from multiline.common.model import REPORTED_RETURN_PERIODS
from multiline.downsizing.backtest import STEC_RETURN_PERIOD, r_order_statistic
from multiline.downsizing.catfile import CATFILE_KEY_COLUMNS, EVENT_ID_COLUMN, YEAR_COLUMN, Catfile, build_catfile
from multiline.frequency.laws import peril_frequency, thin
from multiline.inputs.checks import infeasible_return_periods, scenario_value_problems
from multiline.severity.fitting import LobCalibration, PerilCalibration, fit_law, fitted_return_periods, r_mean
from multiline.severity.laws import Custom
from multiline.simulation.losses import TOTAL, simulate_peril
from multiline.simulation.random_streams import peril_seed
from multiline.yoy.previous_year import rename_lobs

# Groups of inputs switched from N-1 to N
FREQUENCY = "frequency"
MISS_FACTOR = "miss factor"
PML = "PML"
THRESHOLD = "threshold"
SCENARIOS = "scenarios"
LAW = "severity law"
CORRELATION = "correlations"
LOB_GROUPS = (MISS_FACTOR, PML, THRESHOLD, SCENARIOS, LAW)


@dataclass(frozen=True)
class Step:
    id: str
    name: str
    group: str = None        # group of inputs switched (None: perimeter or settings)


PUBLISHED = Step("0a", "N-1 published")
STEPS = (
    Step("0b", "N-1 recomputed"),
    Step("0c", "Run settings"),
    Step("1", "Deleted LoBs"),
    Step("2", "Frequency", FREQUENCY),
    Step("3", "Miss factors", MISS_FACTOR),
    Step("4", "PML", PML),
    Step("5", "Threshold", THRESHOLD),
    Step("6", "Scenarios", SCENARIOS),
    Step("7", "Severity laws", LAW),
    Step("8", "Correlations", CORRELATION),
    Step("9", "New LoBs"),
)

# Indicators of each step (docs/yoy.md section 6)
INDICATORS = ("mean", "aep_200", "oep_200", "stec")     # figures of each column at each step
DEFERRED_FROM = "deferred from an earlier step"
SUM_TOLERANCE = 1e-9                                     # relative, sum of the effects = N - N-1 recomputed
REPORT_TOLERANCE = 1e-9                                  # relative, published catfile against its stec.csv
STEP_EVENT_IDS = (1, 2 ** 62)                             # step catfiles are not written: no event ID limit


class YoyError(Exception):
    """The year-on-year analysis of a peril cannot be done (reported, the N run is not affected)."""


# ------------------------------------------------------------------------------------ results

@dataclass
class Change:
    """One input switched at a step: what changed, for the report (docs/yoy.md "what changed")."""

    step: str
    lob: str                 # "" for the peril
    item: str                # group of inputs, or "LoB removed" / "LoB added" / "LoB renamed" / "run settings"
    previous: object         # N-1 value (None for an added LoB)
    current: object          # N value (None for a removed LoB)
    note: str = ""           # e.g. "deferred from step 4: ..."


@dataclass
class StepResult:
    """Figures of one year-on-year step and what changed at this step."""
    step: Step
    computed: bool                       # False: nothing switched, figures of the previous step
    figures: dict                        # column (Total_Loss, LoBs) -> {mean, aep_200, oep_200, stec}
    total_aep: dict                      # return period -> total AEP
    diversification: float               # sum of the LoB STECs - total STEC
    changes: list = field(default_factory=list)
    simulated_years: int = 0
    catfile_years: int = 0
    seconds: float = 0.0
    recalibrated: list = field(default_factory=list)   # LoBs calibrated at this step (not in the cache)
    resimulated: list = field(default_factory=list)    # LoBs whose losses were recomputed
    inputs: object = None                # PerilInputs of the step

    def value(self, column, indicator):
        return self.figures.get(column, {}).get(indicator, 0.0)


@dataclass
class YoyResult:
    """Every year-on-year step of one peril."""
    previous_name: str
    steps: list                         # StepResult: 0a (when the published figures are found), then STEPS
    seconds: float = 0.0

    def step(self, step_id):
        return next(result for result in self.steps if result.step.id == step_id)

    def effects(self, column="Total_Loss", indicator="stec"):
        """[(step id, effect)] of every step but the first: its figure minus that of the step before."""
        return [(after.step.id, after.value(column, indicator) - before.value(column, indicator))
                for before, after in zip(self.steps, self.steps[1:])]


# ------------------------------------------------------------------------------------ inputs of a step

@dataclass
class State:
    """Inputs of a step, as switches applied to the N-1 inputs."""

    lobs: tuple                          # LoBs of the perimeter, sorted by name
    frequency: bool = False              # frequency of N
    correlation: bool = False            # correlations of N
    groups: dict = field(default_factory=dict)   # LoB -> frozenset of LoB groups of N
    names_n: bool = False                # renamed LoBs simulated under their N names (step 9)

    def copy(self):
        return replace(self, groups=dict(self.groups))


def applicable_groups(previous, current):
    """LoB groups that apply to a common LoB (previous, current: LobInputs of N-1 and N)."""
    if previous.is_custom != current.is_custom:
        return (MISS_FACTOR, LAW)                      # custom <-> fitted: whole severity at step 7
    if previous.is_custom:
        return (MISS_FACTOR, SCENARIOS)                # new table at step 6
    return LOB_GROUPS


def group_values(lob, group):
    """Values of a LoB for one group (to tell whether the group changes and to describe it)."""
    if group == MISS_FACTOR:
        return lob.miss_factor
    if group == LAW:
        return "Custom" if lob.is_custom else lob.severity_law.value
    if lob.is_custom:
        return (tuple(np.asarray(lob.custom_losses, dtype=float)),
                tuple(np.asarray(lob.custom_percentiles, dtype=float)))
    s = lob.scenario
    return {PML: s.pml, THRESHOLD: s.threshold,
            SCENARIOS: (s.return_period_1, s.loss_1, s.return_period_2, s.loss_2)}[group]


def change_value(lob, group):
    """Value of a group for "what changed": a number, a law name, a tuple of scenario values or, for a
    custom table, a short description."""
    if group == SCENARIOS and lob.is_custom:
        losses = np.asarray(lob.custom_losses, dtype=float)
        return f"table of {len(losses)} levels, {losses[0]:,.0f} to {losses[-1]:,.0f}"
    if group == LAW and lob.is_custom:
        return "Custom"
    value = group_values(lob, group)
    return tuple(float(v) for v in value) if isinstance(value, tuple) else value


def changed_groups(previous, current):
    """Groups of a common LoB whose value differs between N-1 and N."""
    changed = []
    for group in applicable_groups(previous, current):
        if group == LAW and previous.is_custom != current.is_custom:
            changed.append(group)
        elif group_values(previous, group) != group_values(current, group):
            changed.append(group)
    return frozenset(changed)


def lob_inputs(previous, current, groups):
    """LobInputs of a common LoB with the groups of N switched on the N-1 inputs."""
    lob = previous
    if MISS_FACTOR in groups:
        lob = replace(lob, miss_factor=current.miss_factor)
    if previous.is_custom != current.is_custom:
        return replace(current, miss_factor=lob.miss_factor) if LAW in groups else lob
    if previous.is_custom:
        if SCENARIOS in groups:
            lob = replace(lob, custom_percentiles=current.custom_percentiles, custom_losses=current.custom_losses)
        return lob
    old, new = previous.scenario, current.scenario
    scenario = replace(
        old,
        pml=new.pml if PML in groups else old.pml,
        threshold=new.threshold if THRESHOLD in groups else old.threshold,
        **({"return_period_1": new.return_period_1, "loss_1": new.loss_1, "return_period_2": new.return_period_2,
            "loss_2": new.loss_2} if SCENARIOS in groups else {}),
    )
    law = current.severity_law if LAW in groups else previous.severity_law
    return replace(lob, scenario=scenario, severity_law=law)


def build_inputs(state, previous, current):
    """PerilInputs of a step (previous: N-1 PerilInputs under the N LoB names; current: N PerilInputs)."""
    lobs = {}
    for name in state.lobs:
        if name in previous.lobs and name in current.lobs:
            lobs[name] = lob_inputs(previous.lobs[name], current.lobs[name], state.groups.get(name, frozenset()))
        else:
            lobs[name] = previous.lobs[name] if name in previous.lobs else current.lobs[name]
    names = list(lobs)
    # correlations of N-1 until step 8 (perimeter within N-1), of N from step 8 (perimeter within N)
    matrix = (current if state.correlation else previous).correlation.loc[names, names].copy()
    source = current.parameters if state.frequency else previous.parameters
    parameters = replace(current.parameters, frequency_mean=source.frequency_mean,
                         frequency_variance=source.frequency_variance)
    # catfile columns in the order of N (the catfile total, hence the downsizing, depends on it)
    order = current.catfile_lob_names
    input_order = [name for name in order if name in lobs] + [name for name in names if name not in order]
    return replace(current, lobs=lobs, correlation=matrix, parameters=parameters, input_order=input_order)


# ------------------------------------------------------------------------------------ validity

def lob_problems(lob, frequency):
    """Why the inputs of a LoB cannot be calibrated (empty when they can): scenario values and
    return periods reachable with the LoB frequency (same rules as the input checks)."""
    if lob.is_custom:
        return []
    s = lob.scenario
    values = {"threshold": s.threshold, "return_period_1": s.return_period_1, "loss_1": s.loss_1,
              "return_period_2": s.return_period_2, "loss_2": s.loss_2, "pml": s.pml}
    problems = scenario_value_problems(values)
    problems += [f"{label} = {rp:g} cannot be reached (smallest return period {rp_min:.1f})"
                 for label, rp, rp_min in infeasible_return_periods(values, thin(frequency, lob.miss_factor))]
    return problems


# ------------------------------------------------------------------------------------ calibration cache

class CalibrationCache:
    """Calibration of a LoB once per distinct inputs and frequency. Only the chosen law is fitted
    (the run fits every law for the report): its fit is the same as in the run."""

    def __init__(self):
        self._lobs = {}
        self.fitted = []                 # LoBs calibrated since the last call of take_fitted()

    @staticmethod
    def key(lob, frequency):
        if lob.is_custom:
            severity = ("custom", np.asarray(lob.custom_percentiles, float).tobytes(),
                        np.asarray(lob.custom_losses, float).tobytes())
        else:
            severity = (lob.severity_law, lob.scenario)
        return lob.name, severity, lob.miss_factor, frequency.mean, frequency.variance

    def lob(self, lob, frequency):
        """Calibration of one LoB, computed once for each distinct set of inputs."""
        key = self.key(lob, frequency)
        if key not in self._lobs:
            lob_frequency = thin(frequency, lob.miss_factor)
            calibration = LobCalibration(lob.name, lob_frequency, lob.severity_law)
            if lob.is_custom:
                calibration.severity = Custom(lob.custom_percentiles, lob.custom_losses)
            else:
                fit = fit_law(lob.severity_law, lob.scenario, lob_frequency)
                calibration.fits[lob.severity_law] = fit
                if fit.ok:
                    calibration.severity = fit.severity
                    calibration.fitted_return_periods = fitted_return_periods(
                        lob_frequency, fit.severity, [lob.scenario.loss_1, lob.scenario.loss_2])
            self._lobs[key] = calibration
            self.fitted.append(lob.name)
        return self._lobs[key]

    def peril(self, peril):
        frequency = peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance)
        return PerilCalibration(frequency, {name: self.lob(lob, frequency) for name, lob in peril.lobs.items()})

    def take_fitted(self):
        fitted, self.fitted = self.fitted, []
        return fitted


def invalid_lobs(peril, cache):
    """{LoB: problems} of the LoBs of a step that cannot be calibrated."""
    frequency = peril_frequency(peril.parameters.frequency_mean, peril.parameters.frequency_variance)
    invalid = {}
    for name, lob in peril.lobs.items():
        problems = lob_problems(lob, frequency)
        calibration = None if problems else cache.lob(lob, frequency)
        if calibration is not None and calibration.severity is None:
            fit = calibration.fits.get(lob.severity_law)
            problems = [f"the {lob.severity_law.value} law cannot be fitted"
                        + (f" ({fit.message})" if fit is not None and fit.message else "")]
        if problems:
            invalid[name] = problems
    return invalid


# ------------------------------------------------------------------------------------ figures

def step_figures(catfile):
    """(figures by column, total AEP by return period, diversification benefit) of a catfile."""
    aep, oep = catfile.annual()
    figures = {}
    for column, name in enumerate(catfile.curve_names):
        mean = float(r_mean(aep[:, column]))
        aep_200 = float(r_order_statistic(aep[:, column], [STEC_RETURN_PERIOD], catfile.years)[0])
        oep_200 = float(r_order_statistic(oep[:, column], [STEC_RETURN_PERIOD], catfile.years)[0])
        figures[name] = {"mean": mean, "aep_200": aep_200, "oep_200": oep_200, "stec": aep_200 - mean}
    total_aep = dict(zip(REPORTED_RETURN_PERIODS,
                         map(float, r_order_statistic(aep[:, 0], REPORTED_RETURN_PERIODS, catfile.years))))
    lob_stecs = sum(values["stec"] for name, values in figures.items() if name != TOTAL)
    diversification = lob_stecs - figures[TOTAL]["stec"]
    return figures, total_aep, diversification


def same_simulation_frame(a, b):
    """True when two step inputs have the same frequency, LoBs and correlations (losses can be reused)."""
    return (a.parameters.frequency_mean == b.parameters.frequency_mean
            and a.parameters.frequency_variance == b.parameters.frequency_variance
            and list(a.lobs) == list(b.lobs)
            and a.correlation.loc[list(a.lobs), list(a.lobs)].equals(b.correlation.loc[list(b.lobs), list(b.lobs)]))


def unchanged_lobs(a, b, calibration_a, calibration_b):
    """LoBs whose simulated losses are the same in two steps with the same simulation frame."""
    return [name for name in a.lobs
            if calibration_a.lobs[name] is calibration_b.lobs[name]
            and a.lobs[name].miss_factor == b.lobs[name].miss_factor and a.lobs[name].pml == b.lobs[name].pml]


# ------------------------------------------------------------------------------------ published figures

def read_catfile(path, catfile_years, names=None, factor=1.0):
    """Catfile written by a run (ReMetrica format) as a Catfile; names: {column: LoB name} renames,
    factor: amounts multiplied (unit of N). The key columns are read whatever their case (R wrote Year
    and EventID). Raises YoyError when it cannot be used."""
    try:
        table = pd.read_csv(path, dtype=str, nrows=0)
        keys = {column: key for column in table.columns for key in CATFILE_KEY_COLUMNS
                if column.upper() == key.upper()}
        table = pd.read_csv(path, dtype={column: str for column, key in keys.items() if key == "Model_ID"})
    except (OSError, ValueError) as error:
        raise YoyError(f"cannot read {path.name} ({error})") from error
    table = table.rename(columns=keys)
    if YEAR_COLUMN not in table or EVENT_ID_COLUMN not in table:
        raise YoyError(f"{path.name}: no {YEAR_COLUMN} or {EVENT_ID_COLUMN} column")
    lobs = [column for column in table.columns if column not in CATFILE_KEY_COLUMNS]
    years = table[YEAR_COLUMN].to_numpy(dtype=np.int64)
    if len(years) and (years.min() < 1 or years.max() > catfile_years):
        raise YoyError(f"{path.name}: years from {years.min()} to {years.max()}, outside 1 to {catfile_years:,} "
                       "(catfile years of the previous year run)")
    order = np.argsort(years, kind="stable")
    losses = table[lobs].to_numpy(dtype=float)[order] * factor
    names = names or {}
    return Catfile([names.get(lob, lob) for lob in lobs], catfile_years, np.arange(1, catfile_years + 1),
                   years[order], table[EVENT_ID_COLUMN].to_numpy(dtype=np.int64)[order], losses)


def check_report(figures, report, peril, names, factor, log):
    """Warning YOY-PUBLISHED when the rows of the previous year peril in the stec.csv of the previous year
    run differ from the figures of its catfile (the catfile is used)."""
    try:
        table = pd.read_csv(report, dtype={"peril": str}, keep_default_na=False, na_values=[""])
        table = table[table["peril"] == peril]
    except (OSError, ValueError, KeyError) as error:
        log.warning("YOY-PUBLISHED", f"cannot read {report.name} of the previous year run ({error}): the catfile "
                    "is used without check")
        return
    if table.empty:
        log.warning("YOY-PUBLISHED", f"no row of the peril {peril} in {report.name} of the previous year run: the "
                    "catfile is used without check", str(report))
        return
    gaps = []
    for _, row in table.iterrows():
        column = names.get(row["column"], row["column"])
        if column not in figures:
            gaps.append(f"{row['column']} not in the catfile")
            continue
        for indicator, key in (("mean", "catfile_mean"), ("aep_200", "catfile_aep_200"), ("stec", "catfile_stec")):
            published, read = float(row[key]) * factor, figures[column][indicator]
            if not math.isclose(read, published, rel_tol=REPORT_TOLERANCE, abs_tol=REPORT_TOLERANCE * abs(published)):
                gaps.append(f"{column} {indicator} {published:,.0f} in the report, {read:,.0f} from the catfile")
    if gaps:
        log.warning("YOY-PUBLISHED", "the published report of the previous year differs from its catfile: "
                    + "; ".join(gaps[:3]) + (f" (+{len(gaps) - 3} more)" if len(gaps) > 3 else ""),
                    str(report), hint="the catfile is used (step 0a); check that the report and the catfile come "
                                      "from the same run")


def published_step(previous, log):
    """StepResult 0a from the catfile of the previous year run; None (with a warning) when not usable."""
    if previous.published is None:
        return None
    names = {old: new for new, old in previous.renamed.items()}
    try:
        catfile = read_catfile(previous.published, previous.catfile_years, names, previous.unit_factor)
    except YoyError as error:
        log.warning("YOY-PUBLISHED", f"published figures not used: {error}", str(previous.published))
        return None
    figures, total_aep, diversification = step_figures(catfile)
    if previous.published_report is not None:
        check_report(figures, previous.published_report, previous.name, names, previous.unit_factor, log)
    change = Change("0a", "", "published figures", previous.published_name or previous.published.name, None)
    return StepResult(PUBLISHED, False, figures, total_aep, diversification, [change], None, catfile.years,
                      inputs=previous.peril)


# ------------------------------------------------------------------------------------ engine

def same_inputs(a, b):
    """True when two PerilInputs give the same simulation (frequency, LoBs, severities, correlations)."""
    if list(a.lobs) != list(b.lobs) or not same_simulation_frame(a, b):
        return False
    for name, lob in a.lobs.items():
        other = b.lobs[name]
        if lob.is_custom != other.is_custom or lob.miss_factor != other.miss_factor:
            return False
        if any(group_values(lob, group) != group_values(other, group) for group in applicable_groups(lob, other)):
            return False
    return True


def run_yoy(previous, current, previous_settings, current_settings, current_catfile=None, log=None):
    """Steps 0b to 9 of one peril. Returns YoyResult.

    previous: PreviousYearPeril (N-1 inputs under the N LoB names, amounts in the unit of N);
    current: N PerilInputs; previous_settings / current_settings: (simulated years, catfile years);
    current_catfile: catfile of the N run (step 9 = the N run itself); step 9 computed when not given.
    Problems go to log (IssueLog); raises YoyError when the analysis cannot be done.

    The state (State) holds the switches made so far; each step builds a candidate state with its own
    switches, defers the switches that make a LoB invalid, then computes the step (or copies the
    previous one when nothing was switched).
    """
    started = time.perf_counter()
    log = log if log is not None else IssueLog()
    old, new = previous.peril, current
    seed = peril_seed(new.parameters)
    cache = CalibrationCache()
    deleted = [name for name in old.lobs if name not in new.lobs]
    added = [name for name in new.lobs if name not in old.lobs]
    common = [name for name in new.lobs if name in old.lobs]
    switches = {name: changed_groups(old.lobs[name], new.lobs[name]) for name in common}

    to_previous = dict(previous.renamed)                       # N name -> N-1 name (renamed LoBs)
    to_current = {name: n for n, name in to_previous.items()}

    def simulated_inputs(state):
        """Inputs simulated at a step: until step 9, the renamed LoBs under their N-1 names (their
        random numbers and the order of the copula are those of the N-1 run)."""
        inputs = build_inputs(state, old, new)
        return inputs if state.names_n or not to_previous else rename_lobs(inputs, to_previous)

    def n_names(names):
        return [to_current.get(name, name) for name in names]

    steps, last = [], {}
    state = State(lobs=tuple(sorted(old.lobs)))
    pending, pending_frequency = {name: frozenset() for name in common}, False

    def compute(step, state, changes, settings):
        """Calibrate, simulate and summarise the inputs of this step."""
        inputs = simulated_inputs(state)
        step_started = time.perf_counter()
        calibration = cache.peril(inputs)
        recalibrated = cache.take_fitted()
        if not calibration.complete:
            raise YoyError(f"step {step.id}: {', '.join(n for n, c in calibration.lobs.items() if c.severity is None)}"
                           " cannot be calibrated")
        simulated_years, catfile_years = settings
        reuse = None
        if last and last["years"] == simulated_years and same_simulation_frame(last["inputs"], inputs):
            reuse = (last["result"], unchanged_lobs(last["inputs"], inputs, last["calibration"], calibration))
        else:
            last.clear()        # memory: the previous simulation cannot be reused
        result = simulate_peril(inputs, calibration, simulated_years, seed=seed, reuse=reuse)
        catfile = build_catfile(result, catfile_years, *STEP_EVENT_IDS, inputs.catfile_lob_names)
        figures, total_aep, diversification = step_figures(catfile)
        figures = {to_current.get(name, name): values for name, values in figures.items()}
        resimulated = [name for name in inputs.lobs if not reuse or name not in reuse[1]]
        last.update(inputs=inputs, calibration=calibration, result=result, years=simulated_years)
        return StepResult(step, True, figures, total_aep, diversification, changes, simulated_years, catfile_years,
                          time.perf_counter() - step_started, n_names(recalibrated), n_names(resimulated), inputs)

    def skip(step, changes=(), inputs=None):
        before = steps[-1]
        return replace(before, step=step, computed=False, changes=list(changes), seconds=0.0, recalibrated=[],
                       resimulated=[], inputs=inputs if inputs is not None else before.inputs)

    settings = previous_settings
    for step in STEPS:
        changes = []
        candidate = state.copy()
        # --- 0b: the N-1 inputs as they are, with the N-1 run settings
        if step.id == "0b":
            invalid = invalid_lobs(build_inputs(state, old, new), cache)
            if invalid:
                raise YoyError("the previous year inputs cannot be calibrated: " + "; ".join(
                    f"{name}: {', '.join(problems)}" for name, problems in invalid.items()))
            steps.append(compute(step, state, [], settings))
            continue
        # --- 0c: N run settings (simulated and catfile years); computed only when they differ
        if step.id == "0c":
            if tuple(previous_settings) != tuple(current_settings):
                changes.append(Change("0c", "", "run settings", tuple(previous_settings), tuple(current_settings)))
            settings = current_settings
            steps.append(compute(step, state, changes, settings) if changes else skip(step))
            continue
        # --- 1: perimeter reduced to the LoBs common to both years
        if step.id == "1":
            candidate.lobs = tuple(sorted(common))
            changes += [Change("1", name, "LoB removed", name, None) for name in deleted]
        # --- 9: LoBs of N added, renamed LoBs under their N names: the inputs are those of N
        elif step.id == "9":
            if added:
                candidate.lobs = tuple(sorted(new.lobs))
                changes += [Change("9", name, "LoB added", None, name) for name in added]
            candidate.names_n = True
            changes += [Change("9", name, "LoB renamed", to_previous[name], name) for name in sorted(to_previous)]
        # --- 8: correlation matrix of N
        elif step.group == CORRELATION:
            candidate.correlation = True
            before = old.correlation.loc[common, common]
            after = new.correlation.loc[common, common]
            if not before.equals(after):
                pairs = [(a, b) for i, a in enumerate(common) for b in common[i + 1:]
                         if before.loc[a, b] != after.loc[a, b]]
                changes += [Change("8", f"{a} / {b}", CORRELATION, float(before.loc[a, b]), float(after.loc[a, b]))
                            for a, b in pairs]
        # --- 2 to 7: frequency, then one group of LoB inputs, plus the switches deferred so far
        else:
            new_frequency = (step.group == FREQUENCY and (old.parameters.frequency_mean != new.parameters.frequency_mean
                             or old.parameters.frequency_variance != new.parameters.frequency_variance)) \
                or pending_frequency
            if new_frequency:
                candidate.frequency = True
            added_groups = {}
            for name in common:
                groups = pending[name] | (switches[name] & {step.group})
                if groups:
                    added_groups[name] = groups
                    candidate.groups[name] = candidate.groups.get(name, frozenset()) | groups
            # Defer what makes a LoB invalid: first the switches of the invalid LoBs themselves, then (if a
            # LoB is still invalid) the new frequency, which concerns every LoB
            deferred_frequency, deferred = None, {}     # deferred_frequency: {LoB: problems}
            while True:
                invalid = invalid_lobs(build_inputs(candidate, old, new), cache)
                if not invalid:
                    break
                progress = False
                for name, problems in invalid.items():
                    if added_groups.get(name):
                        deferred[name] = (added_groups.pop(name), problems)
                        candidate.groups[name] = state.groups.get(name, frozenset())
                        progress = True
                if not progress and candidate.frequency and not state.frequency:
                    candidate.frequency = False
                    deferred_frequency = invalid
                    progress = True
                if not progress:
                    raise YoyError(f"step {step.id}: inputs not valid and nothing to defer: " + "; ".join(
                        f"{name}: {', '.join(problems)}" for name, problems in invalid.items()))
            pending_frequency = deferred_frequency is not None
            # What changed at this step ("what changed" of the report), deferrals included
            if candidate.frequency and not state.frequency:
                p, q = old.parameters, new.parameters
                note = DEFERRED_FROM if step.group != FREQUENCY else ""
                changes.append(Change(step.id, "", FREQUENCY, (p.frequency_mean, p.frequency_variance),
                                      (q.frequency_mean, q.frequency_variance), note))
            if pending_frequency:
                reasons = "; ".join(f"{name}: {', '.join(problems)}" for name, problems in deferred_frequency.items())
                changes.append(Change(step.id, "", FREQUENCY, None, None, f"deferred to the next step ({reasons})"))
            for name in common:
                switched = candidate.groups.get(name, frozenset()) - state.groups.get(name, frozenset())
                for group in [g for g in LOB_GROUPS if g in switched]:
                    note = DEFERRED_FROM if group != step.group else ""
                    changes.append(Change(step.id, name, group, change_value(old.lobs[name], group),
                                          change_value(new.lobs[name], group), note))
                if name in deferred:
                    groups, problems = deferred[name]
                    changes.append(Change(step.id, name, ", ".join(g for g in LOB_GROUPS if g in groups), None, None,
                                          f"deferred to the next step ({', '.join(problems)})"))
                    pending[name] = groups
                else:
                    pending[name] = frozenset()
        # --- Compute the step, or copy the previous one when nothing was switched (its effect is 0).
        # Step 9 is the N run itself: its figures come from the N catfile.
        computed = any(change.previous is not None or change.current is not None for change in changes)
        if step.id == "9" and not same_inputs(build_inputs(candidate, old, new), new):
            raise YoyError("internal check failed: the inputs after step 9 are not those of N")
        if step.id == "9" and current_catfile is not None:
            figures, total_aep, diversification = step_figures(current_catfile)
            steps.append(StepResult(step, computed, figures, total_aep, diversification, changes,
                                    current_settings[0], current_catfile.years, inputs=new))
            if not computed and figures != steps[-2].figures:
                log.warning("YOY-CHECK", "step 9 adds nothing but the figures of step 8 differ from those of the "
                            "N run: the gap is shown as the effect of step 9", hint="please report it to the "
                            "model owner (internal check)")
        elif computed:
            steps.append(compute(step, candidate, changes, settings))
        else:
            steps.append(skip(step, changes, simulated_inputs(candidate)))
        state = candidate
    if pending_frequency or any(pending.values()):
        raise YoyError("internal check failed: switches still deferred after the last step")
    for step in steps:
        for change in step.changes:
            if change.note.startswith("deferred to"):
                where = f"{change.lob}: " if change.lob else ""
                log.warning("YOY-DEFERRED", f"step {step.step.id} {step.step.name}: {where}{change.item} "
                            f"{change.note}", hint="a mix of previous year and N inputs is not valid: the switch is "
                                                   "made with the inputs of the next step (see docs/yoy.md)")
    published = published_step(previous, log)
    if published is not None:
        steps.insert(0, published)
    result = YoyResult(previous.name, steps, time.perf_counter() - started)
    check_sum(result)
    return result


def check_sum(result):
    """N-1 recomputed + sum of the effects = N (every column and indicator), up to rounding."""
    first, last = result.steps[0], result.steps[-1]
    for column in last.figures:
        for indicator in INDICATORS:
            total = first.value(column, indicator) + sum(effect for _, effect in result.effects(column, indicator))
            target = last.value(column, indicator)
            if not math.isclose(total, target, rel_tol=SUM_TOLERANCE, abs_tol=SUM_TOLERANCE * max(abs(target), 1.0)):
                raise YoyError(f"internal check failed: the effects do not add up ({column} {indicator})")
