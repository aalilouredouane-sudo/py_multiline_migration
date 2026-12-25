"""Downsizing of the simulation to the ReMetrica catfile (selection of the kept years)."""

from dataclasses import dataclass

import numpy as np

from multiline.simulation.losses import TOTAL, sequential_sums

MODEL_ID = "Local_MM_v.1"
# Key columns of the catfile, before the LoBs (R wrote Year and EventID: catfiles are read whatever the case)
YEAR_COLUMN, EVENT_ID_COLUMN = "YEAR", "EVENTID"
CATFILE_KEY_COLUMNS = ("Model_ID", YEAR_COLUMN, EVENT_ID_COLUMN)


class CatfileError(Exception):
    """The catfile cannot be written (e.g. more events than event IDs)."""


@dataclass
class Catfile:
    """Downsized event loss table written to the catfile."""
    lob_names: list            # catfile columns, order of the correlation matrix file
    years: int                 # catfile years
    kept_years: np.ndarray     # simulated year of each catfile year (1-based, increasing)
    event_years: np.ndarray    # catfile year of each event (1 to years)
    event_ids: np.ndarray
    losses: np.ndarray         # (events, LoBs)

    @property
    def events(self):
        return len(self.event_ids)

    @property
    def curve_names(self):
        return [TOTAL, *self.lob_names]

    def annual(self):
        """(AEP, OEP): (years, 1 + LoBs) arrays of the catfile, total in column 0."""
        values = np.column_stack([self.losses.sum(axis=1), self.losses])
        aep = np.zeros((self.years, values.shape[1]))
        oep = np.zeros((self.years, values.shape[1]))
        if self.events:
            starts = np.flatnonzero(np.r_[True, np.diff(self.event_years) != 0])
            rows = self.event_years[starts] - 1
            aep[rows] = sequential_sums(values, starts)
            oep[rows] = np.maximum.reduceat(values, starts, axis=0)
        return aep, oep


def kept_years(total_aep, catfile_years):
    """Simulated years kept in the catfile (1-based, increasing): R's l_order sub-sampling."""
    simulated_years = len(total_aep)
    if catfile_years > simulated_years or simulated_years % catfile_years:
        raise CatfileError(f"simulated years ({simulated_years:,}) must be a multiple of the catfile years "
                           f"({catfile_years:,})")
    step = simulated_years // catfile_years
    order = np.argsort(total_aep, kind="stable")           # R order(): ties in year order
    return np.sort(order[step - 1::step]) + 1               # ranks k, 2k, ..., n (1-based)


def build_catfile(result, catfile_years, first_event_id, last_event_id, lob_names=None):
    """Downsize a SimulationResult to the catfile (Catfile)."""
    lob_names = list(lob_names or result.lob_names)
    columns = [result.lob_names.index(name) for name in lob_names]
    aep, _ = result.annual()
    years = kept_years(aep[:, 0], catfile_years)
    position = np.searchsorted(years, result.event_years)
    position = np.minimum(position, len(years) - 1)
    in_catfile = years[position] == result.event_years
    losses = result.losses[in_catfile][:, columns]
    event_years = position[in_catfile] + 1
    with_loss = losses.sum(axis=1) > 0                       # R: rowSums > 0
    losses, event_years = losses[with_loss], event_years[with_loss]
    available = last_event_id - first_event_id + 1
    if len(losses) > available:
        raise CatfileError(f"{len(losses):,} catfile events but only {available:,} event IDs "
                           f"({first_event_id:,} to {last_event_id:,})")
    event_ids = first_event_id + np.arange(len(losses), dtype=np.int64)
    return Catfile(lob_names, catfile_years, years, event_years, event_ids, losses)
