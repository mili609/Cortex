from __future__ import annotations

import re
from collections import Counter

from .models import ExpertiseProfile, ProfessionalProfileInput
from .text_utils import keywords


class IdentityProfiler:
    def analyze(self, profile: ProfessionalProfileInput) -> ExpertiseProfile:
        weighted_terms: Counter[str] = Counter()
        for term in keywords(profile.headline):
            weighted_terms[term] += 2.0
        for post in profile.posts:
            for term in keywords(post):
                weighted_terms[term] += 1.0

        primary_expertise = self._infer_primary_expertise(profile.headline, weighted_terms)
        primary_terms = set(keywords(primary_expertise))

        secondary_focus = [
            term
            for term, _ in weighted_terms.most_common(12)
            if term not in primary_terms
        ][:4]

        audience_type = self._infer_audience_type(profile.headline, profile.posts)
        content_style = self._infer_content_style(profile.posts)
        keyword_weights = self._normalize_terms(weighted_terms, limit=18)

        return ExpertiseProfile(
            primary_expertise=primary_expertise,
            secondary_focus=secondary_focus,
            audience_type=audience_type,
            content_style_pattern=content_style,
            keyword_weights=keyword_weights,
        )

    def _infer_primary_expertise(self, headline: str, weighted_terms: Counter[str]) -> str:
        segments = [part.strip() for part in re.split(r"[|;/,]", headline) if part.strip()]
        if segments:
            first_segment = segments[0]
            if len(keywords(first_segment)) >= 1:
                return first_segment

        top_terms = [term for term, _ in weighted_terms.most_common(3)]
        if top_terms:
            return " ".join(term.capitalize() for term in top_terms)
        return "General Professional Expertise"

    def _infer_audience_type(self, headline: str, posts: list[str]) -> str:
        corpus = f"{headline} {' '.join(posts)}".lower()
        patterns = [
            (("professor", "researcher", "scientist", "phd", "academic"), "Academic researchers"),
            (("founder", "cto", "cso", "executive", "leader", "vp"), "Industry leaders"),
            (("clinician", "physician", "doctor", "hospital"), "Clinical professionals"),
            (("student", "postdoc", "fellow", "early career"), "Early-career professionals"),
        ]
        for tokens, label in patterns:
            if any(token in corpus for token in tokens):
                return label
        return "Professional peers in adjacent domains"

    def _infer_content_style(self, posts: list[str]) -> str:
        if not posts:
            return "No post history available"

        question_ratio = sum(1 for post in posts if "?" in post) / len(posts)
        evidence_markers = ("study", "data", "trial", "evidence", "%", "meta-analysis", "paper")
        evidence_ratio = sum(
            1 for post in posts if any(marker in post.lower() for marker in evidence_markers)
        ) / len(posts)
        first_person_ratio = sum(1 for post in posts if re.search(r"\b(i|my|we|our)\b", post.lower())) / len(posts)

        if evidence_ratio >= 0.5:
            return "Evidence-backed analytical commentary"
        if question_ratio >= 0.35:
            return "Question-driven thought leadership prompts"
        if first_person_ratio >= 0.5:
            return "Reflective narrative from direct professional experience"
        return "Concise insight-led updates"

    def _normalize_terms(self, weighted_terms: Counter[str], limit: int) -> dict[str, float]:
        if not weighted_terms:
            return {}
        top_terms = weighted_terms.most_common(limit)
        max_weight = max(weight for _, weight in top_terms)
        return {term: weight / max_weight for term, weight in top_terms}

