"""Perils in parallel: one worker process per peril, as many as the processors and the memory
allow; the log messages of each peril are replayed in the run log in the order of the perils."""

import logging
import multiprocessing
import os
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

from multiline.common.issues import IssueLog
from multiline.common.logs import log_issues
from multiline.run.peril import simulate_and_write

BYTES_PER_VALUE = 8
YOY_MEMORY_FACTOR = 1.5      # peak memory of a peril with year-on-year analysis / without
MEMORY_SHARE = 0.5           # share of the physical memory the parallel perils may use together


class _RecordList(logging.Handler):
    """Keeps the log messages of a peril run in a worker process, to replay them in the run log."""

    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append((record.levelno, record.getMessage()))


def _peril_job(job):
    """Simulate and write one peril (in a worker process): (details, issues, log messages)."""
    name, peril, calibration, settings, output_dir, previous = job
    logger = logging.getLogger(f"multiline.worker.{os.getpid()}")
    logger.handlers.clear()
    logger.propagate = False
    logger.setLevel(logging.DEBUG)
    records = _RecordList()
    logger.addHandler(records)
    peril_log = IssueLog()
    details = simulate_and_write(name, peril, calibration, settings, output_dir, peril_log, logger, previous)
    return details, peril_log, records.records


def physical_memory():
    """Physical memory of the computer in bytes, or None if unknown."""
    try:
        if os.name == "nt":
            import ctypes

            class MemoryStatus(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return int(status.ullTotalPhys)
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (AttributeError, OSError, ValueError):
        return None


def peril_memory(peril, settings, yoy=False):
    """Rough peak memory of one peril run: event losses (a few copies) and annual AEP / OEP samples;
    x 1.5 with a year-on-year analysis (the simulation of the previous step is kept while a step is
    simulated: +50 % measured on the sample folder)."""
    columns = len(peril.lobs) + 1
    events = settings.simulated_years * max(peril.parameters.frequency_mean, 0.0)
    return (YOY_MEMORY_FACTOR if yoy else 1) * BYTES_PER_VALUE * (4 * events * columns
                                                                  + 6 * settings.simulated_years * columns)


def worker_count(names, perils, settings, memory=None, cpus=None, previous=None):
    """Number of perils simulated at once: one per processor (one processor left free), bounded by memory."""
    cpus = cpus if cpus is not None else (os.cpu_count() or 1)
    memory = memory if memory is not None else physical_memory()
    if len(names) < 2 or cpus < 2:
        return 1
    previous = previous or {}
    largest = max(peril_memory(perils[name][0], settings, name in previous) for name in names)
    by_memory = int(MEMORY_SHARE * memory // largest) if memory else 2
    return max(1, min(cpus - 1, len(names), by_memory))


def simulate_perils(names, perils, calibrations, settings, output_dir, logger, workers=None, previous=None):
    """simulate_and_write for every peril, several at once in worker processes.

    The log messages of each peril are replayed in the run log in the order of the perils, so that run.log
    is the same as with one peril at a time; the results do not depend on the number of workers (each
    peril has its own random numbers). If the worker processes fail (e.g. out of memory), the perils not
    done yet are simulated one at a time.
    """
    previous = previous or {}
    workers = workers if workers is not None else worker_count(names, perils, settings, previous=previous)
    results = {}
    if workers > 1:
        logger.info(f"  {workers} perils at a time ({os.cpu_count()} processors)")
        order = sorted(names, key=lambda name: -peril_memory(perils[name][0], settings, name in previous))
        try:
            with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
                futures = {name: pool.submit(_peril_job, (name, perils[name][0], calibrations[name], settings,
                                                          output_dir, previous.get(name))) for name in order}
                for name in names:
                    results[name] = futures[name].result()
                    _replay(name, results[name], perils, logger)
        except BrokenProcessPool:
            logger.debug("Worker process stopped", exc_info=True)
            logger.warning("  a worker process stopped (not enough memory?): the remaining perils are "
                           "simulated one at a time")
    for name in names:
        if name not in results:
            results[name] = _peril_job((name, perils[name][0], calibrations[name], settings, output_dir,
                                        previous.get(name)))
            _replay(name, results[name], perils, logger)
    return {name: results[name][0] for name in names}


def _replay(name, result, perils, logger):
    _, peril_log, records = result
    for level, message in records:
        logger.log(level, message)
    log_issues(logger, name, peril_log)
    perils[name][1].extend(peril_log)
