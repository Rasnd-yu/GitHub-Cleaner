"""One detector per abuse behavior; the order of CATEGORIES is the column order of the output."""

import importlib
from typing import Dict

CATEGORIES = {
    'fake_stars': ('spread.detectors.fake_stars', 'FakeStars'),
    'automatic_updates': ('spread.detectors.automatic_updates', 'AutomaticUpdates'),
    'keyword_stuffing': ('spread.detectors.keyword_stuffing', 'KeywordStuffing'),
    'typo_squatting': ('spread.detectors.typo_squatting', 'TypoSquatting'),
    'issue_spam': ('spread.detectors.issue_spam', 'IssueSpam'),
    'reputation_farming': ('spread.detectors.reputation_farming', 'ReputationFarming'),
    'spoofed_contributor': ('spread.detectors.spoofed_contributor', 'SpoofedContributor'),
    'fake_stats': ('spread.detectors.fake_stats', 'FakeStats'),
}


def create(category: str, params: Dict, ctx):
    module, cls = CATEGORIES[category]
    return getattr(importlib.import_module(module), cls)(params, ctx)
