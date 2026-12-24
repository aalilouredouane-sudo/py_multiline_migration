"""Random numbers of a peril at fixed addresses, and the number of events of each year."""

import hashlib
import zlib

import numpy as np
from scipy import stats

from multiline.common.model import SIMULATION_SEED


def peril_seed(parameters):
    """Seed sequence of a peril: SIMULATION_SEED and a stable key of the peril (not the target year)."""
    key = "|".join([parameters.entity_code, parameters.peril_code, parameters.zone_code, parameters.currency_code])
    return np.random.SeedSequence([SIMULATION_SEED, zlib.crc32(key.encode("utf-8"))])


# Random numbers at fixed addresses (counter-based generator). Each random number is a function of
# the seed of the peril and of its address: (stream, year), or (stream, year, rank of the event in the
# year, LoB). It does not depend on how many other numbers were drawn before it: a year keeps its
# random numbers whatever happens in the other years, an event keeps its numbers when another event is
# added to its year, a LoB keeps its numbers when another LoB is added or removed. This makes the steps
# of a year-on-year analysis use common random numbers, so that the change between two steps is the
# effect of the input that changed, not Monte Carlo noise; and a run with or without year-on-year
# analysis gives the same results.
#
# The address is mixed into 64 bits by the SplitMix64 finaliser (a bijection of the 64-bit integers with
# full avalanche, the output function of the SplitMix64 generator), field by field, and the 53 upper
# bits give a uniform number in (0, 1), never 0 or 1.

STREAM_COUNTS = 1        # number of events of a year
STREAM_SEVERITY = 2      # normal variate of an event for a LoB (copula)
STREAM_MISS = 3          # uniform of an event for a LoB, compared with 1 - miss factor
_GOLDEN = np.uint64(0x9E3779B97F4A7C15)
_MIX_1, _MIX_2 = np.uint64(0xBF58476D1CE4E5B9), np.uint64(0x94D049BB133111EB)
_SHIFTS = (np.uint64(30), np.uint64(27), np.uint64(31), np.uint64(11))


def _mix(x):
    """SplitMix64 finaliser, vectorised (wrap-around 64-bit arithmetic)."""
    with np.errstate(over="ignore"):
        x = (x ^ (x >> _SHIFTS[0])) * _MIX_1
        x = (x ^ (x >> _SHIFTS[1])) * _MIX_2
        return x ^ (x >> _SHIFTS[2])


def _absorb(state, values):
    """State after adding one field of the address (an integer array)."""
    with np.errstate(over="ignore"):
        return _mix(state + (np.asarray(values).astype(np.uint64) + np.uint64(1)) * _GOLDEN)


def _to_uniform(state):
    """Uniform numbers in (0, 1) from the 53 upper bits: (k + 0.5) / 2^53."""
    return ((state >> _SHIFTS[3]).astype(np.float64) + 0.5) * 2.0 ** -53


def lob_key(name):
    """64-bit key of a LoB name: its random numbers depend on its name, not on its position."""
    return np.uint64(int.from_bytes(hashlib.blake2b(name.encode("utf-8"), digest_size=8).digest(), "little"))


class RandomStreams:
    """Random numbers of a peril at fixed addresses."""

    def __init__(self, seed):
        sequence = seed if isinstance(seed, np.random.SeedSequence) else np.random.SeedSequence(seed)
        self.base = np.uint64(sequence.generate_state(1, np.uint64)[0])

    def year_uniforms(self, stream, years):
        """One uniform per year (years: array of year numbers)."""
        return _to_uniform(_absorb(_absorb(self.base, stream), years))

    def event_states(self, stream, years, ranks):
        """State of each event (year, rank of the event in its year, from 0)."""
        return _absorb(_absorb(_absorb(self.base, stream), years), ranks)

    @staticmethod
    def lob_uniforms(event_states, keys):
        """(events, LoBs) uniforms: one per event and LoB key."""
        keys = np.asarray(keys, dtype=np.uint64)
        return _to_uniform(_absorb(event_states[:, None], keys[None, :]))


def frequency_cdf(frequency):
    """cdf of the number of events per year at 0, 1, ..., up to where it reaches 1 - 2^-54."""
    if frequency.distribution == "Poisson":
        law = stats.poisson(frequency.mean)
    else:
        law = stats.nbinom(frequency.r, frequency.p)
    top = 16
    while law.sf(top) > 2.0 ** -55:      # beyond every uniform: (k + 0.5) / 2^53 <= 1 - 2^-54
        top *= 2
    return law.cdf(np.arange(top + 1))


def simulate_counts(frequency, uniforms):
    """Number of events of each year by inversion of the frequency cdf: N = min{k : F(k) >= u}.

    The count is an increasing function of the uniform: a higher frequency never removes an event from
    a year, it can only add some (common random numbers between frequencies).
    """
    if frequency.mean <= 0:
        return np.zeros(len(uniforms), dtype=np.int64)
    return np.searchsorted(frequency_cdf(frequency), uniforms, side="left").astype(np.int64)
