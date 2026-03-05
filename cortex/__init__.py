"""Cortex package for strategic LinkedIn topic recommendation."""

from .engine import CortexEngine
from .ingestion import TrendIngestionService
from .models import CortexResult, DiscussionItem, ProfessionalProfileInput, TopicRecommendation

__all__ = [
    "CortexEngine",
    "CortexResult",
    "DiscussionItem",
    "ProfessionalProfileInput",
    "TrendIngestionService",
    "TopicRecommendation",
]
