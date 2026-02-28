from __future__ import annotations

from collections import defaultdict
import re

from .models import CortexResult, DiscussionItem, ProfessionalProfileInput, TopicRecommendation, TrendTheme
from .profiler import IdentityProfiler
from .text_utils import clamp, jaccard_similarity, keywords
from .trend_analyzer import TrendAnalyzer


class CortexEngine:
    def __init__(self) -> None:
        self.profiler = IdentityProfiler()
        self.trend_analyzer = TrendAnalyzer()

    def analyze(
        self,
        profile: ProfessionalProfileInput,
        discussions: list[DiscussionItem],
        top_n: int = 5,
    ) -> CortexResult:
        expertise = self.profiler.analyze(profile)
        trends = self.trend_analyzer.extract_themes(discussions, max_themes=max(10, top_n * 3))
        recommendations = self._rank_topics(profile, expertise, trends, top_n)
        return CortexResult(expertise=expertise, recommendations=recommendations)

    def _rank_topics(
        self,
        profile: ProfessionalProfileInput,
        expertise,
        trends: list[TrendTheme],
        top_n: int,
    ) -> list[TopicRecommendation]:
        if not trends:
            return []

        past_post_token_sets = [set(keywords(post)) for post in profile.posts if post.strip()]
        primary_tokens = set(keywords(expertise.primary_expertise))
        expertise_weights = expertise.keyword_weights
        scored: list[TopicRecommendation] = []

        for theme in trends:
            weighted_overlap = sum(expertise_weights.get(term, 0.0) for term in theme.keywords) / max(1, len(theme.keywords))
            primary_overlap = jaccard_similarity(primary_tokens, theme.keywords)
            relevance = clamp(0.7 * weighted_overlap + 0.3 * primary_overlap)
            momentum = clamp(theme.momentum)
            novelty = self._novelty(theme.keywords, past_post_token_sets)
            engagement_potential = self._engagement_potential(theme, relevance, momentum, novelty)
            score = clamp(
                0.35 * relevance
                + 0.30 * momentum
                + 0.20 * novelty
                + 0.15 * engagement_potential
            )
            reason = self._reason(relevance, momentum, novelty, engagement_potential, theme)
            scored.append(
                TopicRecommendation(
                    topic=self._topic_title(theme, expertise.primary_expertise),
                    score=round(score, 2),
                    reason=reason,
                    relevance=round(relevance, 2),
                    momentum=round(momentum, 2),
                    novelty=round(novelty, 2),
                    engagement_potential=round(engagement_potential, 2),
                )
            )

        deduped = self._dedupe_by_topic(scored)
        deduped.sort(key=lambda item: item.score, reverse=True)
        return deduped[:top_n]

    def _novelty(self, theme_keywords: set[str], past_post_token_sets: list[set[str]]) -> float:
        if not past_post_token_sets:
            return 0.9
        max_similarity = max(jaccard_similarity(theme_keywords, post_terms) for post_terms in past_post_token_sets)
        return clamp(1.0 - max_similarity)

    def _engagement_potential(
        self,
        theme: TrendTheme,
        relevance: float,
        momentum: float,
        novelty: float,
    ) -> float:
        debate_markers = {"debate", "ethics", "regulation", "risk", "tradeoff", "controversy", "governance"}
        has_debate_signal = 1.0 if debate_markers & theme.keywords else 0.0
        breadth = clamp(len(theme.keywords) / 7.0)
        return clamp(
            0.45 * momentum + 0.30 * relevance + 0.15 * novelty + 0.10 * max(has_debate_signal, breadth)
        )

    def _reason(
        self,
        relevance: float,
        momentum: float,
        novelty: float,
        engagement_potential: float,
        theme: TrendTheme,
    ) -> str:
        factors = {
            "strong expertise alignment": relevance,
            "rising ecosystem momentum": momentum,
            "clear content gap vs past posts": novelty,
            "high conversation potential": engagement_potential,
        }
        top_factors = sorted(factors.items(), key=lambda item: item[1], reverse=True)[:2]
        factor_text = " + ".join(label for label, _ in top_factors)
        return f"{factor_text}; drawn from {theme.evidence_count} recent discussion signals."

    def _topic_title(self, theme: TrendTheme, primary_expertise: str) -> str:
        theme_label = theme.name
        if not theme_label:
            theme_label = "Emerging Professional Theme"
        if primary_expertise:
            cleaned_expertise = re.sub(
                r"\b(researcher|scientist|professor|consultant|advisor|leader|executive)\b",
                "",
                primary_expertise,
                flags=re.IGNORECASE,
            )
            cleaned_expertise = re.sub(r"\s{2,}", " ", cleaned_expertise).strip()
            if cleaned_expertise:
                return f"How {theme_label} Impacts {cleaned_expertise}"
            return f"How {theme_label} Impacts {primary_expertise}"
        return theme_label

    def _dedupe_by_topic(self, items: list[TopicRecommendation]) -> list[TopicRecommendation]:
        groups: dict[str, TopicRecommendation] = defaultdict(lambda: None)
        for item in items:
            key = " ".join(sorted(set(keywords(item.topic))))
            existing = groups.get(key)
            if existing is None or item.score > existing.score:
                groups[key] = item
        return [item for item in groups.values() if item is not None]
