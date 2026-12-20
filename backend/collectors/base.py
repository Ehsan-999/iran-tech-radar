from abc import ABC, abstractmethod


class BaseCollector(ABC):
    """Fetch raw job postings from a single source."""

    source: str = ""
    # Optional FetchReport describing partial failures of the last fetch().
    report = None

    @abstractmethod
    def fetch(self, **kwargs) -> list[dict]:
        """Return a list of raw job dicts from the source API/site."""

    def collect(self, **kwargs) -> list[dict]:
        """Fetch and normalize jobs into the shared schema."""
        from collectors.normalizer import normalize_jobs

        raw_jobs = self.fetch(**kwargs)
        return normalize_jobs(raw_jobs, source=self.source)
