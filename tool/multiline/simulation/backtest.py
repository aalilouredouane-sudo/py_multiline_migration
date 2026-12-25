"""Scenario backtest: simulated against exact OEP loss of each LoB at its scenario return periods."""

import math
from dataclasses import dataclass

import numpy as np

from multiline.severity.oep import oep_loss, oep_return_period
from multiline.simulation.losses import r_quantile_type4

CRITERION_RETURN_PERIOD = 200.0             # R RP_Criterion, checked for every LoB
CUSTOM_RETURN_PERIODS = (100.0, 200.0)      # R RP_tmp: return periods checked for a custom LoB
CONFIDENCE_Z = 1.959963984540054            # 95 % two-sided normal quantile
PRECISION_WARNING = 0.10                    # relative half-width of the 95 % band of a simulated scenario loss


@dataclass(frozen=True)
class BacktestRow:
    """One point of the backtest: target, exact and simulated OEP loss of a LoB."""
    lob: str
    kind: str                     # "RP1", "RP2", "criterion" (scenario LoBs) or "custom"
    return_period: float
    target_loss: float            # scenario loss (RP1 / RP2) or exact OEP loss of the calibrated law
    exact_loss: float             # exact OEP loss of the calibrated law, capped at the PML
    simulated_loss: float         # empirical OEP quantile of the simulation
    simulated_return_period: float  # years / years whose largest loss reaches exact_loss
    z_score: float                # (years reaching exact_loss - expected) / binomial standard deviation
    band_low: float               # 95 % Monte Carlo band of the simulated loss
    band_high: float

    @property
    def gap(self):
        return self.simulated_loss / self.target_loss - 1.0

    @property
    def precision(self):
        """Relative half-width of the 95 % band of the simulated loss."""
        return (self.band_high - self.band_low) / (2.0 * self.exact_loss)


def backtest_return_periods(lob_inputs):
    if lob_inputs.is_custom:
        return [("custom", rp, None) for rp in CUSTOM_RETURN_PERIODS]
    scenario = lob_inputs.scenario
    rows = [("RP1", scenario.return_period_1, scenario.loss_1), ("RP2", scenario.return_period_2, scenario.loss_2)]
    if CRITERION_RETURN_PERIOD not in (scenario.return_period_1, scenario.return_period_2):
        rows.append(("criterion", CRITERION_RETURN_PERIOD, None))
    return rows


def scenario_backtest(peril, calibration, result):
    """Simulated vs exact OEP loss of each LoB at its scenario return periods (and RP 200)."""
    _, oep = result.annual()
    rows = []
    for column, name in enumerate(result.lob_names, start=1):
        lob_inputs, lob = peril.lobs[name], calibration.lobs[name]
        sample = oep[:, column]
        for kind, rp, scenario_loss in backtest_return_periods(lob_inputs):
            exact = float(oep_loss(lob.frequency, lob.severity, rp, lob_inputs.pml))
            probability = 1.0 / rp
            reached = int(np.count_nonzero(sample >= exact))
            # exact probability of reaching exact_loss: 1 / RP, more at the PML (losses capped at the PML)
            level_probability = 1.0 / float(oep_return_period(lob.frequency, lob.severity, exact))
            z_score = (reached - result.years * level_probability) / math.sqrt(
                result.years * level_probability * (1.0 - level_probability))
            half_width = CONFIDENCE_Z * math.sqrt(probability * (1.0 - probability) / result.years)
            low_rp = 1.0 / (probability + half_width)
            high_rp = 1.0 / (probability - half_width) if probability > half_width else math.inf
            band = oep_loss(lob.frequency, lob.severity, [low_rp, high_rp], lob_inputs.pml)
            band_low = float(band[0]) if np.isfinite(band[0]) else 0.0
            rows.append(BacktestRow(
                name, kind, rp, scenario_loss if scenario_loss is not None else exact, exact,
                float(r_quantile_type4(sample, [1.0 - probability])[0]),
                result.years / reached if reached else math.inf, z_score, band_low,
                float(band[1]) if np.isfinite(band[1]) else lob_inputs.pml))
    return rows


def check_backtest(rows, years, log):
    """Warning SIM-PRECISION when the simulation is too short to check a scenario precisely."""
    by_lob = {}
    for row in rows:
        if row.kind in ("RP1", "RP2") and row.precision > PRECISION_WARNING:
            by_lob.setdefault(row.lob, []).append(row)
    for lob, lob_rows in by_lob.items():
        details = "; ".join(f"RP {row.return_period:g}: {row.simulated_loss:,.0f} (95 % band "
                            f"{row.band_low:,.0f} to {row.band_high:,.0f}, +/-{row.precision:.0%})" for row in lob_rows)
        log.warning("SIM-PRECISION",
                    f"with {years:,} simulated years the simulated scenario losses are imprecise: {details}",
                    location=lob,
                    hint="increase the number of simulated years in parameters.xlsx (the band shrinks as "
                         "1 / sqrt(years))")


def describe_backtest(row):
    target = "scenario" if row.kind in ("RP1", "RP2") else "exact"
    return (f"RP {row.return_period:g}: simulated {row.simulated_loss:,.0f} vs {target} {row.target_loss:,.0f} "
            f"({row.gap:+.1%}; 95 % band {row.band_low:,.0f} to {row.band_high:,.0f})")
