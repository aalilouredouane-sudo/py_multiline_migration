"""Data model of the inputs.

Every per-LoB value is keyed by the LoB name, never by a row position: this removes
by construction the R bug where severities were assigned to the wrong LoBs when
Distributions_LoB.csv and the correlation matrix listed the LoBs in different orders.
LoBs are always stored sorted by name.
"""

from dataclasses import dataclass
from enum import Enum
from pathlib import Path

import numpy as np
import pandas as pd


class SeverityLaw(str, Enum):
    LOGNORMAL = "Lognormal"
    WEIBULL = "Weibull"
    GPD = "Generalized Pareto"
    PARETO_RT = "Pareto Right Truncated"
    CUSTOM = "Custom"


# Accepted spellings in Distributions_LoB.csv (lower case) -> law. R matched the
# names "Lognormale", "Weibull", "Pareto Right Truncated", "Generalized Pareto".
SEVERITY_LAW_ALIASES = {
    "lognormale": SeverityLaw.LOGNORMAL,
    "lognormal": SeverityLaw.LOGNORMAL,
    "lnorm": SeverityLaw.LOGNORMAL,
    "weibull": SeverityLaw.WEIBULL,
    "generalized pareto": SeverityLaw.GPD,
    "generalised pareto": SeverityLaw.GPD,
    "gpd": SeverityLaw.GPD,
    "gpareto": SeverityLaw.GPD,
    "pareto right truncated": SeverityLaw.PARETO_RT,
    "right truncated pareto": SeverityLaw.PARETO_RT,
    "rtpareto": SeverityLaw.PARETO_RT,
}


def parse_severity_law(text):
    """Severity law from its name in Distributions_LoB.csv, None if unknown."""
    if text is None:
        return None
    return SEVERITY_LAW_ALIASES.get(" ".join(str(text).split()).lower())


@dataclass(frozen=True)
class Scenario:
    """Two-point OEP scenario of a LoB (amounts in the input currency)."""

    threshold: float
    return_period_1: float
    loss_1: float
    return_period_2: float
    loss_2: float
    pml: float


@dataclass
class LobInputs:
    """Inputs of one line of business: miss factor, severity law and scenario or custom table."""
    name: str
    miss_factor: float
    severity_law: SeverityLaw
    scenario: Scenario = None               # scenario LoBs
    custom_percentiles: np.ndarray = None   # custom LoBs: probability levels, 0 -> 1
    custom_losses: np.ndarray = None        # custom LoBs: loss at each probability level

    @property
    def is_custom(self):
        return self.severity_law is SeverityLaw.CUSTOM

    @property
    def threshold(self):
        return float(self.custom_losses[0]) if self.is_custom else self.scenario.threshold

    @property
    def pml(self):
        return float(self.custom_losses[-1]) if self.is_custom else self.scenario.pml


@dataclass
class PerilParameters:
    """Parameters of one peril (Perils sheet of parameters.xlsx)."""
    entity: str
    entity_code: str
    peril: str
    peril_code: str
    zone: str
    zone_code: str
    currency: str
    currency_code: str
    amount_unit: str
    target_year: int
    frequency_mean: float
    frequency_variance: float
    first_event_id: int
    last_event_id: int


@dataclass
class PerilInputs:
    """Checked inputs of one peril, ready for the calibration."""
    name: str                 # peril folder name
    folder: Path
    parameters: PerilParameters
    lobs: dict                # LoB name -> LobInputs, sorted by name
    correlation: pd.DataFrame  # index and columns = LoB names, sorted by name
    input_order: list = None   # LoB names in the order of the correlation matrix file (catfile columns, as R)
    current_laws: dict = None  # decision helper only: LoB -> law of Distributions_LoB.csv (SeverityLaw, None if
                               # the LoB is not in the file or its law is unknown); None in a model run

    @property
    def lob_names(self):
        return list(self.lobs)

    @property
    def catfile_lob_names(self):
        """LoB columns of the catfile: order of the correlation matrix file, as R; by name if unknown."""
        if self.input_order and sorted(self.input_order) == sorted(self.lobs):
            return list(self.input_order)
        return self.lob_names


@dataclass
class RunSettings:
    run_name: str = "run"
    simulated_years: int = 1_000_000
    catfile_years: int = 50_000
    full_size_catfile: bool = False
    previous_year_inputs: Path = None    # input folder of the previous year (year-on-year analysis)
    previous_year_outputs: Path = None   # output folder of the previous year run (published figures, step 0a)
    source: str = "defaults"             # "parameters.xlsx" or "defaults"


# Seed of the simulation: fixed, not a user setting, independent of the target year
# (identical inputs must always give identical results).
SIMULATION_SEED = 20240101

# Return periods shown in the reports (report.html, result report, year-on-year total AEP, decision helper)
REPORTED_RETURN_PERIODS = (5, 10, 20, 50, 100, 200, 500, 1000, 2000)
