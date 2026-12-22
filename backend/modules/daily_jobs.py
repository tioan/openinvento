"""Extension point: jobs of modules that run once a day, next to the daily jobs of core.

A module registers its jobs in the ready() of its AppConfig, and the scheduler command picks them up.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import time


@dataclass(frozen=True)
class ModuleJob:
    name: str
    job: Callable[[], object]
    run_at: time


_jobs = {}


def register_module_daily_job(name, job, run_at=time(0, 0)):
    """Run job() once a day at run_at, server time, and once after each start if that time has passed.

    The name shows up in the log and has to be unique. The job runs in the scheduler process, also while
    its module is disabled: the module's data is still there then, and deleting what is too old can't
    wait. A job that should pause checks InstanceSettings.enabled_modules itself.
    """
    registered = _jobs.get(name)
    if registered is not None and registered.job is not job:
        raise ValueError(f"There already is a daily job named {name!r}.")
    _jobs[name] = ModuleJob(name, job, run_at)


def get_module_daily_jobs():
    return tuple(_jobs.values())
