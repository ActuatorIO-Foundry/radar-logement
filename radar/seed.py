"""Independent defaults for a new, empty rental radar."""

from . import preferences


def load_baseline():
    """Public installations contain no third-party advertisements or personal records."""
    return []


def default_settings():
    return {
        'budgetTarget': 750,
        'budgetMax': 850,
        'communes': [],
        'zones': {},
        'criteria': {**preferences.defaults(), 'minBedrooms': 0, 'groundFloor': 'allow'},
    }
