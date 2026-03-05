from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(slots=True)
class ProfessionalProfileInput:
    headline: str
    posts: list[str]


@dataclass(slots=True)
class DiscussionItem:
    text: str
    published_at: datetime
    engagement: float = 0.0


@dataclass(slots=True)
class ExpertiseProfile:
    primary_expertise: str
    secondary_focus: list[str]
    audience_type: str
    content_style_pattern: str
    keyword_weights: dict[str, float] = field(default_factory=dict)


@dataclass(slots=True)
class TrendTheme:
    name: str
    keywords: set[str]
    momentum: float
    evidence_count: int


@dataclass(slots=True)
class TopicRecommendation:
    topic: str
    score: float
    reason: str
    relevance: float
    momentum: float
    novelty: float
    engagement_potential: float


@dataclass(slots=True)
class ContentGap:
    theme: str
    momentum: float
    coverage_in_posts: float
    opportunity_score: float


@dataclass(slots=True)
class CortexResult:
    expertise: ExpertiseProfile
    recommendations: list[TopicRecommendation]
    content_gaps: list[ContentGap] = field(default_factory=list)

