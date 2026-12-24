"""Consistency checks of the inputs.

Each check has a stable code (used in the messages, in input_checks.csv and in the
tests). ERROR blocks the peril, WARNING is reported and the run continues.

    CHK-LOB-SETS           same LoBs in every file (keyed by name, any order)
    CHK-LOB-BOTH           a LoB cannot be both a scenario LoB and a custom LoB
    CHK-MISS-FACTOR        miss factor in [0, 1)
    CHK-CORR-SHAPE         correlation rows and columns list the same LoBs
    CHK-CORR-SYMMETRY      correlation matrix symmetric
    CHK-CORR-DIAGONAL      diagonal equal to 1
    CHK-CORR-RANGE         values in [-1, 1]
    CHK-CORR-PSD           positive semi-definite (needed by the Gaussian copula)
    CHK-SCENARIO-VALUES    threshold >= 0, 1 < RP1 < RP2, threshold < loss 1 < loss 2 <= PML
    CHK-FEASIBILITY        scenario return periods reachable with the LoB frequency
    CHK-LAW                severity law known (Distributions_LoB.csv)
    CHK-PARETO-RT          warning: Pareto Right Truncated kept for compatibility only
    CHK-CUSTOM-TABLE       custom percentile table well formed
    CHK-FREQUENCY          warning: variance below the mean (Poisson used)
    CHK-EVENT-IDS          event ID range valid and large enough
    CHK-LEGACY-AOC         warning: legacy AoC request ignored
    CHK-CATFILE-NAME       two perils would write the same catfile
"""

import math

import numpy as np

from multiline.common.model import SeverityLaw, parse_severity_law
from multiline.frequency.laws import minimum_return_period, peril_frequency, thin

MISS_FACTORS_FILE = "Multiline_miss_factors.csv"
CORRELATION_FILE = "Multiline_severity_correlation_matrix.csv"
SCENARIOS_FILE = "Multiline_loss_scenarios.csv"
DISTRIBUTIONS_FILE = "Distributions_LoB.csv"
CUSTOM_FILE = "Multiline_loss_custom.csv"

SYMMETRY_TOLERANCE = 1e-9
PSD_TOLERANCE = 1e-10


def _names(items):
    return ", ".join(sorted(items))


def check_lob_sets(raw, log):
    if raw.miss_factors is None:
        return
    reference = set(raw.miss_factors)
    scenario_lobs = set(raw.scenarios or ())
    custom_lobs = set(raw.custom_losses or ())
    both = scenario_lobs & custom_lobs
    if both:
        log.error("CHK-LOB-BOTH", f"LoB(s) {_names(both)} are in both the scenario and the custom file",
                  hint="keep each LoB in one severity file only")

    sets = []
    if raw.correlation is not None:
        sets.append((CORRELATION_FILE + " (rows)", set(raw.correlation.index)))
        sets.append((CORRELATION_FILE + " (columns)", set(raw.correlation.columns)))
    if raw.scenarios is not None or raw.custom_losses is not None:
        sets.append((f"{SCENARIOS_FILE} + {CUSTOM_FILE}", scenario_lobs | custom_lobs))
    if raw.scenarios is not None and raw.laws is not None:
        # Distributions_LoB.csv lists the scenario LoBs only
        missing, extra = scenario_lobs - set(raw.laws), set(raw.laws) - scenario_lobs
        if missing or extra:
            details = []
            if missing:
                details.append(f"missing: {_names(missing)}")
            if extra:
                details.append(f"not in {SCENARIOS_FILE}: {_names(extra)}")
            log.error("CHK-LOB-SETS", f"LoBs differ from {SCENARIOS_FILE} ({'; '.join(details)})", DISTRIBUTIONS_FILE)
    for file, lobs in sets:
        missing, extra = reference - lobs, lobs - reference
        if missing or extra:
            details = []
            if missing:
                details.append(f"missing: {_names(missing)}")
            if extra:
                details.append(f"not in {MISS_FACTORS_FILE}: {_names(extra)}")
            log.error("CHK-LOB-SETS", f"LoBs differ from {MISS_FACTORS_FILE} ({'; '.join(details)})", file,
                      hint="every LoB must appear in every input file (the order does not matter)")


def check_miss_factors(raw, log):
    for lob, value in sorted((raw.miss_factors or {}).items()):
        if value is not None and not 0.0 <= value < 1.0:
            log.error("CHK-MISS-FACTOR", f"miss factor {value:g} outside [0, 1)", MISS_FACTORS_FILE, lob,
                      hint="0 = the LoB is hit by every event; 1 would mean never hit")


def is_positive_semidefinite(values):
    """True when the symmetric matrix values has no eigenvalue below -PSD_TOLERANCE."""
    return float(np.linalg.eigvalsh(np.asarray(values, dtype=float)).min()) >= -PSD_TOLERANCE


def check_correlation(raw, log):
    matrix = raw.correlation
    if matrix is None:
        return
    if set(matrix.index) != set(matrix.columns) or len(matrix.index) != len(matrix.columns):
        log.error("CHK-CORR-SHAPE", "rows and columns do not list the same LoBs", CORRELATION_FILE,
                  hint="square matrix with the same LoB names in the first column and the first line")
        return
    if matrix.isna().to_numpy().any():
        return  # invalid cells already reported
    names = sorted(matrix.index)
    values = matrix.loc[names, names].to_numpy(dtype=float)

    asymmetric = [
        f"{names[i]}/{names[j]} ({values[i, j]:g} vs {values[j, i]:g})"
        for i in range(len(names))
        for j in range(i + 1, len(names))
        if abs(values[i, j] - values[j, i]) > SYMMETRY_TOLERANCE
    ]
    if asymmetric:
        log.error("CHK-CORR-SYMMETRY", f"matrix not symmetric: {', '.join(asymmetric)}", CORRELATION_FILE)
    bad_diagonal = [f"{names[i]} ({values[i, i]:g})" for i in range(len(names)) if values[i, i] != 1.0]
    if bad_diagonal:
        log.error("CHK-CORR-DIAGONAL", f"diagonal must be 1: {', '.join(bad_diagonal)}", CORRELATION_FILE)
    out_of_range = np.argwhere(np.abs(values) > 1.0)
    if len(out_of_range):
        cells = ", ".join(f"{names[i]}/{names[j]} ({values[i, j]:g})" for i, j in out_of_range)
        log.error("CHK-CORR-RANGE", f"values outside [-1, 1]: {cells}", CORRELATION_FILE)
    if asymmetric or bad_diagonal or len(out_of_range):
        return
    smallest = float(np.linalg.eigvalsh(values).min())
    if smallest < -PSD_TOLERANCE:
        log.error(
            "CHK-CORR-PSD",
            f"matrix not positive semi-definite (smallest eigenvalue {smallest:.3g}): these correlations "
            "cannot hold together",
            CORRELATION_FILE,
            hint="reduce the inconsistent correlations (e.g. A~B and A~C high but B~C low)",
        )


def scenario_value_problems(s):
    """Problems of the values of one scenario ({threshold, return_period_1, loss_1, return_period_2,
    loss_2, pml}); also used for the intermediate inputs of the year-on-year analysis."""
    problems = []
    if s["threshold"] < 0:
        problems.append("threshold must be >= 0")
    if s["return_period_1"] <= 1:
        problems.append("RP1 must be > 1")
    if s["return_period_2"] <= s["return_period_1"]:
        problems.append("RP2 must be greater than RP1")
    if s["loss_1"] <= s["threshold"]:
        problems.append("loss at RP1 must be greater than the threshold")
    if s["loss_2"] <= s["loss_1"]:
        problems.append("loss at RP2 must be greater than the loss at RP1")
    if s["pml"] < s["loss_2"]:
        problems.append("PML (Limit) must be at least the loss at RP2")
    return problems


def infeasible_return_periods(s, lob_model):
    """[(label, return period, smallest feasible return period)] of the scenario return periods that the
    LoB frequency model (thinned by its miss factor) cannot reach."""
    rp_min = minimum_return_period(lob_model)
    return [(label, s[key], rp_min) for key, label in (("return_period_1", "RP1"), ("return_period_2", "RP2"))
            if s.get(key) is not None and s[key] <= rp_min]


def check_scenarios(raw, log):
    for lob, s in sorted((raw.scenarios or {}).items()):
        if any(value is None for value in s.values()):
            continue
        problems = scenario_value_problems(s)
        for problem in problems:
            log.error("CHK-SCENARIO-VALUES", problem, SCENARIOS_FILE, lob)
        if not problems and s["pml"] == s["loss_2"]:
            log.warning("CHK-SCENARIO-VALUES", "PML equals the loss at RP2: every loss beyond RP2 is capped",
                        SCENARIOS_FILE, lob)


def check_feasibility(raw, log):
    p = raw.parameters
    mean, variance = p.get("frequency_mean"), p.get("frequency_variance")
    if not raw.scenarios or mean is None or variance is None:
        return
    peril_model = peril_frequency(mean, variance)
    for lob, s in sorted(raw.scenarios.items()):
        miss_factor = (raw.miss_factors or {}).get(lob)
        if miss_factor is None or not 0.0 <= miss_factor < 1.0:
            continue
        lob_model = thin(peril_model, miss_factor)
        for label, rp, rp_min in infeasible_return_periods(s, lob_model):
            log.error(
                "CHK-FEASIBILITY",
                f"{label} = {rp:g} is impossible: the LoB is hit {lob_model.mean:.4g} times a year on average "
                f"(frequency {mean:g} x (1 - miss factor {miss_factor:g})), so even the smallest loss has a "
                f"return period of at least {rp_min:.1f} years",
                SCENARIOS_FILE,
                lob,
                hint=f"use {label} > {rp_min:.1f}, or increase the frequency, or decrease the miss factor",
            )


def check_laws(raw, log):
    for lob, name in sorted((raw.laws or {}).items()):
        law = parse_severity_law(name)
        if law is None or law is SeverityLaw.CUSTOM:
            log.error("CHK-LAW", f"unknown severity law '{name}'", DISTRIBUTIONS_FILE, lob,
                      hint="allowed: Lognormal, Weibull, Generalized Pareto, Pareto Right Truncated "
                           "(custom LoBs go in Multiline_loss_custom.csv)")
        elif law is SeverityLaw.PARETO_RT:
            log.warning("CHK-PARETO-RT",
                        "Pareto Right Truncated has one free parameter and generally cannot match both "
                        "scenarios; it is kept for compatibility and will be removed",
                        DISTRIBUTIONS_FILE, lob, hint="prefer Generalized Pareto")


def check_custom(raw, log):
    percentiles = raw.custom_percentiles
    if raw.custom_losses is None or percentiles is None:
        return
    if len(percentiles) < 2:
        log.error("CHK-CUSTOM-TABLE", "at least two percentile levels are needed", CUSTOM_FILE)
        return
    if np.any(np.diff(percentiles) <= 0):
        log.error("CHK-CUSTOM-TABLE", "percentile levels must be strictly increasing", CUSTOM_FILE, "Percentile")
    if percentiles[0] != 0.0 or percentiles[-1] != 1.0:
        log.error("CHK-CUSTOM-TABLE",
                  f"percentile levels must go from 0 to 1 (found {percentiles[0]:g} to {percentiles[-1]:g})",
                  CUSTOM_FILE, "Percentile",
                  hint="first level 0 (loss = threshold), last level 1 (loss = PML)")
    for lob, losses in sorted(raw.custom_losses.items()):
        if losses is None:
            continue
        if losses[0] < 0:
            log.error("CHK-CUSTOM-TABLE", "losses must be >= 0", CUSTOM_FILE, lob)
        if np.any(np.diff(losses) < 0):
            log.error("CHK-CUSTOM-TABLE", "losses must not decrease when the percentile increases", CUSTOM_FILE, lob)


def check_parameters(raw, log):
    p = raw.parameters
    file = "peril parameters"
    mean, variance = p.get("frequency_mean"), p.get("frequency_variance")
    if mean is not None and variance is not None and variance < mean:
        log.warning("CHK-FREQUENCY", f"variance ({variance:g}) below the mean ({mean:g}): Poisson is used and the "
                    "variance is ignored", file)
    first, last = p.get("first_event_id"), p.get("last_event_id")
    if first is not None and last is not None and last <= first:
        log.error("CHK-EVENT-IDS", f"last event ID ({last}) must be greater than the first ({first})", file)
    aoc = raw.legacy_values.get("AoC_bool")
    if isinstance(aoc, str) and aoc.strip().lower() == "yes":
        log.warning("CHK-LEGACY-AOC", "AoC_bool = Yes is not used: the year-on-year analysis is run when the cell "
                    "'Previous year input folder' of the Run sheet of parameters.xlsx is filled",
                    "user_choice_parameters.xlsx", hint="fill this cell with the input folder of the previous year")


def check_peril(raw, log):
    """Run every per-peril check on the raw inputs (missing parts are skipped)."""
    check_parameters(raw, log)
    check_lob_sets(raw, log)
    check_miss_factors(raw, log)
    check_correlation(raw, log)
    check_scenarios(raw, log)
    check_laws(raw, log)
    check_custom(raw, log)
    check_feasibility(raw, log)


def catfile_name(parameters):
    """ReMetrica catfile name: R name without the legal entity (removed by the migration).

    R: <year>_<entity>_<legal entity>_<peril>_XX_<currency>_<zone>.csv
    """
    return (f"{parameters.target_year}_{parameters.entity_code}_{parameters.peril_code}_XX_"
            f"{parameters.currency_code}_{parameters.zone_code}.csv")


def check_run_inputs(settings, perils):
    """Cross-peril checks. perils: {name: (PerilInputs or None, IssueLog)}; issues go to each peril log."""
    by_catfile = {}
    for name, (peril, log) in perils.items():
        if peril is None:
            continue
        by_catfile.setdefault(catfile_name(peril.parameters), []).append(name)

        parameters = peril.parameters
        id_range = parameters.last_event_id - parameters.first_event_id + 1
        frequency = peril_frequency(parameters.frequency_mean, parameters.frequency_variance)
        # mean + 6 standard deviations of the number of catfile events
        needed = settings.catfile_years * frequency.mean + 6 * math.sqrt(settings.catfile_years * frequency.variance)
        if id_range < needed:
            log.error("CHK-EVENT-IDS", f"event ID range ({id_range:,} IDs) too small for about {needed:,.0f} catfile "
                      "events", "peril parameters", hint="increase the last event ID")
    for catfile, names in by_catfile.items():
        if len(names) > 1:
            for name in names:
                perils[name][1].error(
                    "CHK-CATFILE-NAME",
                    f"perils {', '.join(names)} would all write the catfile {catfile}",
                    "peril parameters",
                    hint="entity, peril, currency, zone and year must differ between perils",
                )


def peril_status(peril, log):
    if peril is None or log.has_errors:
        return "ERROR"
    return "WARNING" if log.warnings else "OK"

