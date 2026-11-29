"""Evidence collection and assessment for workflow efficiency."""

import os


def collection_enabled():
    """Allow a baseline or rollback to keep the original execution logs only."""
    return os.environ.get("ROUTINEKEEL_EFFICIENCY_COLLECTION") != "0"
