from __future__ import annotations

from collections import defaultdict
import re

from .models import ContentGap, CortexResult, DiscussionItem, ProfessionalProfileInput, TopicRecommendation, TrendTheme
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
        
        # Detect content gaps
        past_post_token_sets = [set(keywords(post)) for post in profile.posts if post.strip()]
        content_gaps = self._detect_content_gaps(trends, past_post_token_sets)
        
        recommendations = self._rank_topics(profile, expertise, trends, top_n, content_gaps)
        return CortexResult(expertise=expertise, recommendations=recommendations, content_gaps=content_gaps)

    def _detect_content_gaps(
        self,
        trends: list[TrendTheme],
        past_post_token_sets: list[set[str]],
    ) -> list[ContentGap]:
        """Detect themes with high momentum but low coverage in past posts."""
        content_gaps: list[ContentGap] = []
        
        for theme in trends:
            if theme.momentum < 0.3:
                continue
                
            # Calculate coverage in past posts
            if not past_post_token_sets:
                coverage = 0.0
            else:
                max_overlap = max(
                    jaccard_similarity(theme.keywords, post_terms) 
                    for post_terms in past_post_token_sets
                )
                coverage = max_overlap
            
            # High momentum + low coverage = opportunity
            if coverage < 0.25:
                opportunity_score = clamp(theme.momentum * (1.0 - coverage))
                content_gaps.append(ContentGap(
                    theme=theme.name,
                    momentum=round(theme.momentum, 2),
                    coverage_in_posts=round(coverage, 2),
                    opportunity_score=round(opportunity_score, 2),
                ))
        
        # Sort by opportunity score descending
        content_gaps.sort(key=lambda g: g.opportunity_score, reverse=True)
        return content_gaps[:5]

    def _rank_topics(
        self,
        profile: ProfessionalProfileInput,
        expertise,
        trends: list[TrendTheme],
        top_n: int,
        content_gaps: list[ContentGap],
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
            
            # Find matching expertise themes
            matching_expertise = [term for term in theme.keywords if term in expertise_weights][:3]
            is_content_gap = any(g.theme == theme.name for g in content_gaps)
            
            reason = self._reason(
                relevance, momentum, novelty, engagement_potential, theme,
                matching_expertise, is_content_gap, expertise.primary_expertise
            )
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
        matching_expertise: list[str],
        is_content_gap: bool,
        primary_expertise: str,
    ) -> str:
        parts = []
        
        # Expertise alignment
        if matching_expertise:
            expertise_str = ", ".join(matching_expertise[:2])
            if relevance >= 0.6:
                parts.append(f"Strong alignment with your expertise in {expertise_str}")
            elif relevance >= 0.3:
                parts.append(f"Connects to your focus on {expertise_str}")
        elif relevance >= 0.3:
            parts.append(f"Relates to your profile as {primary_expertise[:40]}")
        
        # Trending status
        if momentum >= 0.7:
            parts.append(f"Currently trending with high momentum ({int(momentum*100)}%)")
        elif momentum >= 0.4:
            parts.append(f"Rising in ecosystem discussions ({int(momentum*100)}% momentum)")
        
        # Content gap
        if is_content_gap and novelty >= 0.6:
            parts.append("Fills a clear content gap in your posting history")
        elif novelty >= 0.7:
            parts.append("Fresh angle you haven't covered recently")
        
        # Engagement potential
        if engagement_potential >= 0.7:
            parts.append("High engagement potential based on discussion patterns")
        
        if not parts:
            parts.append(f"Emerging theme from {theme.evidence_count} recent signals")
        
        reason = ". ".join(parts[:3])
        reason += f". Based on {theme.evidence_count} discussion signals."
        return reason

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
