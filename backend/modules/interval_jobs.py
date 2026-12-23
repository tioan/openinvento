"""Extension point: jobs of modules that run every few seconds or minutes, in the scheduler process.

A module registers its jobs in the ready() of its AppConfig, and the scheduler command starts them.
"""

from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class ModuleIntervalJob:
    name: str
    job: Callable[[], object]
    seconds: float


_jobs = {}


def register_module_interval_job(name, job, seconds):
    """Run job() again and again, with a pause of the given seconds after each run.

    The name shows up in the log and has to be unique. Each job has its own thread, so a slow one
    delays neither the daily jobs nor the other modules. It also runs while its module is disabled; a
    job that should pause then checks InstanceSettings.enabled_modules itself.
    """
    if seconds < 1:
        raise ValueError("An interval job needs a pause of at least 1 second.")
    registered = _jobs.get(name)
    if registered is not None and registered.job is not job:
        raise ValueError(f"There already is an interval job named {name!r}.")
    _jobs[name] = ModuleIntervalJob(name, job, seconds)


def get_module_interval_jobs():
    return tuple(_jobs.values())
