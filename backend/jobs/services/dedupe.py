"""Find the same job posted on several sites and mark the extra copies.

Principles (a wrong merge hides a real job, a missed duplicate only shows it twice):

* Nothing is deleted or merged: every posting keeps its own row (so collection stays
  idempotent and no data is lost). Extra copies get ``duplicate_of`` and are hidden from
  lists and statistics; the best copy stays visible and links to the others.
* Only postings from DIFFERENT sources can be duplicates of each other. Two ads with the
  same title on the same site may be two real openings.
* A certain match needs the same company (companies are already unified by name key),
  the same title key, a compatible city and publish dates that are close.
* A merely similar title never merges. It only sets ``possible_duplicate_of`` as a hint.

The result is a pure function of the stored data, so running it again changes nothing.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone as dt_timezone

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Q

from companies.models import Company
from config.textnorm import title_similarity
from jobs.models import Job

logger = logging.getLogger(__name__)

CERTAIN_WINDOW = timedelta(days=60)   # same title + company + city: a re-post after months is a new opening
SIMILAR_WINDOW = timedelta(days=45)
SIMILARITY_THRESHOLD = 0.88
_FAR_FUTURE = datetime.max.replace(tzinfo=dt_timezone.utc)


def source_priority() -> list[str]:
    return list(getattr(settings, "JOB_SOURCE_PRIORITY", ["jobvision", "irantalent"]))


def _source_rank(source: str) -> int:
    order = source_priority()
    return order.index(source) if source in order else len(order)


def quality(job) -> tuple:
    """Sort key: the better posting sorts first (fuller text, more skills, preferred source, older, lower id)."""
    return (
        -len(job.description or ""),
        -int(getattr(job, "tech_count", 0) or 0),
        _source_rank(job.source),
        job.published_at or _FAR_FUTURE,
        job.id,
    )


def _cities_compatible(a, b) -> bool:
    return not a.city_key or not b.city_key or a.city_key == b.city_key


def _dates_close(a, b, window: timedelta) -> bool:
    if a.published_at is None or b.published_at is None:
        return True  # a missing date must not prevent a match
    return abs(a.published_at - b.published_at) <= window


def is_certain_match(a, b) -> bool:
    return (
        a.source != b.source
        and bool(a.title_key)
        and a.title_key == b.title_key
        and _cities_compatible(a, b)
        and _dates_close(a, b, CERTAIN_WINDOW)
    )


def is_possible_match(a, b) -> bool:
    return (
        a.source != b.source
        and _cities_compatible(a, b)
        and _dates_close(a, b, SIMILAR_WINDOW)
        and title_similarity(a.title_key, b.title_key) >= SIMILARITY_THRESHOLD
    )


class _Groups:
    """Tiny union-find over job ids."""

    def __init__(self):
        self.parent: dict[int, int] = {}

    def find(self, x):
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        self.parent[self.find(a)] = self.find(b)


@dataclass
class Decision:
    duplicate_of: int | None = None
    possible_duplicate_of: int | None = None


def decide(jobs: list) -> dict[int, Decision]:
    """Decide the duplicate flags of every job of ONE company."""
    decisions = {job.id: Decision() for job in jobs}
    if len({job.source for job in jobs}) < 2:
        return decisions

    groups = _Groups()
    certain_pairs, possible_pairs = [], []
    for index, a in enumerate(jobs):
        for b in jobs[index + 1:]:
            if is_certain_match(a, b):
                groups.union(a.id, b.id)
                certain_pairs.append((a, b))
            elif is_possible_match(a, b):
                possible_pairs.append((a, b))

    components: dict[int, list] = {}
    for a, b in certain_pairs:
        for job in (a, b):
            members = components.setdefault(groups.find(job.id), [])
            if job not in members:
                members.append(job)

    for members in components.values():
        # best posting of each source; the best of those is the one that stays visible
        best_per_source: dict[str, object] = {}
        for job in sorted(members, key=quality):
            best_per_source.setdefault(job.source, job)
        canonical = min(best_per_source.values(), key=quality)
        for job in best_per_source.values():
            if job.id != canonical.id:
                decisions[job.id].duplicate_of = canonical.id

    # hints only: never for a job that was already merged, always pointing at the better posting
    for a, b in possible_pairs:
        if groups.find(a.id) == groups.find(b.id):
            continue
        better, worse = sorted((a, b), key=quality)
        if decisions[worse.id].duplicate_of is None and decisions[worse.id].possible_duplicate_of is None:
            decisions[worse.id].possible_duplicate_of = better.id
    return decisions


@transaction.atomic
def refresh_duplicates(company_ids=None, dry_run: bool = False) -> dict:
    """
    Recompute the duplicate flags. Only companies with postings from 2+ sources can have
    duplicates, so only those are examined; flags elsewhere are cleared.

    Returns {"duplicates": n, "possible": n, "changed": n, "companies": n}.
    """
    multi = Company.objects.annotate(source_count=Count("jobs__source", distinct=True)).filter(source_count__gte=2)
    if company_ids is not None:
        multi = multi.filter(id__in=list(company_ids))
    checked = list(multi.values_list("id", flat=True))

    changed = duplicates = possible = 0
    to_update: list[Job] = []
    for company_id in checked:
        jobs = list(Job.objects.filter(company_id=company_id).annotate(tech_count=Count("technologies")).order_by("id"))
        decisions = decide(jobs)
        for job in jobs:
            decision = decisions[job.id]
            duplicates += bool(decision.duplicate_of)
            possible += bool(decision.possible_duplicate_of)
            if (job.duplicate_of_id, job.possible_duplicate_of_id) != (decision.duplicate_of, decision.possible_duplicate_of):
                job.duplicate_of_id = decision.duplicate_of
                job.possible_duplicate_of_id = decision.possible_duplicate_of
                to_update.append(job)
                changed += 1

    # flags on companies that are not (or no longer) multi-source are stale
    stale = Job.objects.filter(Q(duplicate_of__isnull=False) | Q(possible_duplicate_of__isnull=False))
    if company_ids is not None:
        stale = stale.filter(company_id__in=list(company_ids))
    stale = stale.exclude(company_id__in=checked)
    stale_count = stale.count()
    changed += stale_count

    if not dry_run:
        if to_update:
            Job.objects.bulk_update(to_update, ["duplicate_of", "possible_duplicate_of"], batch_size=500)
        if stale_count:
            stale.update(duplicate_of=None, possible_duplicate_of=None)
    logger.info("Duplicate detection: %s duplicate(s), %s possible, %s changed", duplicates, possible, changed)
    return {"duplicates": duplicates, "possible": possible, "changed": changed, "companies": len(checked)}
