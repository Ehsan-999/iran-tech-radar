from collectors.base import BaseCollector
from collectors.irantalent import DEFAULT_IRANTALENT_CATEGORIES, IranTalentCollector
from collectors.e_estekhdam import EEstekhdamCollector
from collectors.jobinja import JobinjaCollector
from collectors.jobvision import JOBVISION_CATEGORIES, JobVisionCollector
from collectors.normalizer import normalize_job, normalize_jobs

COLLECTORS = {
    "jobvision": JobVisionCollector,
    "irantalent": IranTalentCollector,
    "jobinja": JobinjaCollector,
    "e_estekhdam": EEstekhdamCollector  # placeholder, not implemented
}

# Sources that actually collect data (run by the scheduler, in this order).
ACTIVE_SOURCES = ["jobvision", "irantalent","e_estekhdam"]

# Categories each source can be asked for (`collect_jobs --category ...`).
SOURCE_CATEGORIES = {
    "jobvision": JOBVISION_CATEGORIES,
    "irantalent": DEFAULT_IRANTALENT_CATEGORIES,
}


def get_collector(source: str) -> BaseCollector:
    try:
        return COLLECTORS[source]()
    except KeyError as exc:
        raise ValueError(f"Unknown source: {source}") from exc


__all__ = [
    "ACTIVE_SOURCES",
    "BaseCollector",
    "COLLECTORS",
    "EEstekhdamCollector"
    "IranTalentCollector",
    "JobVisionCollector",
    "JobinjaCollector",
    "SOURCE_CATEGORIES",
    "get_collector",
    "normalize_job",
    "normalize_jobs",
]
