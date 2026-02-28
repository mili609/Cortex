from __future__ import annotations

import math
from collections import Counter
from datetime import datetime, timezone

from .models import DiscussionItem, TrendTheme
from .text_utils import clamp, keywords, ngrams, titleize_phrase


class TrendAnalyzer:
    _GENERIC_THEME_TOKENS = {
        "after",
        "around",
        "center",
        "comparing",
        "continues",
        "continuing",
        "draft",
        "grows",
        "guidance",
        "intensifying",
        "moved",
        "recent",
        "reports",
        "stage",
        "team",
        "teams",
        "this",
        "week",
        "whether",
    }
    _WEAK_THEME_TOKENS = {
        "adaptive",
        "debate",
        "pathways",
        "regulatory",
        "risk",
        "scalable",
    }

    def extract_themes(self, discussions: list[DiscussionItem], max_themes: int = 12) -> list[TrendTheme]:
        if not discussions:
            return []

        now = datetime.now(timezone.utc)
        unigram_scores: Counter[str] = Counter()
        bigram_scores: Counter[str] = Counter()
        discussion_tokens: list[list[str]] = []
        discussion_weights: list[float] = []

        for item in discussions:
            tokens = keywords(item.text)
            discussion_tokens.append(tokens)
            age_days = max(0.0, (now - self._ensure_tz(item.published_at)).total_seconds() / 86400)
            recency_weight = math.exp(-age_days / 30.0)
            engagement_weight = 1.0 + math.log1p(max(0.0, item.engagement))
            weight = recency_weight * engagement_weight
            discussion_weights.append(weight)

            for token in set(tokens):
                unigram_scores[token] += weight
            for phrase in set(ngrams(tokens, 2)):
                bigram_scores[phrase] += weight

        candidates = [phrase for phrase, _ in bigram_scores.most_common(max_themes * 4)]
        if not candidates:
            candidates = [token for token, _ in unigram_scores.most_common(max_themes * 2)]
        candidates = [candidate for candidate in candidates if self._is_valid_candidate(candidate)]
        if not candidates:
            return []

        raw_scores = {
            candidate: bigram_scores[candidate]
            if candidate.count(" ") == 1
            else unigram_scores[candidate]
            for candidate in candidates
        }
        ranked_candidates = sorted(
            candidates,
            key=lambda candidate: (raw_scores[candidate], self._candidate_quality(candidate)),
            reverse=True,
        )
        max_raw = max(raw_scores.values()) if raw_scores else 1.0

        themes: list[TrendTheme] = []
        for candidate in ranked_candidates:
            candidate_terms = set(candidate.split())
            matched_idx = [
                idx
                for idx, terms in enumerate(discussion_tokens)
                if candidate_terms.issubset(set(terms))
            ]
            if not matched_idx:
                continue

            related_scores: Counter[str] = Counter()
            for idx in matched_idx:
                for token in set(discussion_tokens[idx]):
                    related_scores[token] += discussion_weights[idx]

            ranked_related = [token for token, _ in related_scores.most_common(6)]
            theme_keywords = set(ranked_related[:5])
            theme_keywords |= candidate_terms
            momentum = clamp(raw_scores[candidate] / max_raw)
            theme_name = self._build_theme_name(candidate, ranked_related)
            if not theme_name:
                continue

            theme = TrendTheme(
                name=theme_name,
                keywords=theme_keywords,
                momentum=momentum,
                evidence_count=len(matched_idx),
            )
            if not self._is_duplicate(theme, themes):
                themes.append(theme)

            if len(themes) >= max_themes:
                break

        return themes

    def _ensure_tz(self, value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def _is_duplicate(self, candidate: TrendTheme, existing: list[TrendTheme]) -> bool:
        for theme in existing:
            overlap = len(candidate.keywords & theme.keywords) / max(1, len(candidate.keywords | theme.keywords))
            if overlap >= 0.65:
                return True
        return False

    def _build_theme_name(self, candidate: str, ranked_related: list[str]) -> str:
        if " " in candidate:
            return titleize_phrase(candidate)

        compact_related = [term for term in ranked_related if term != candidate][:3]
        if not compact_related:
            return titleize_phrase(candidate)
        top_pair = [candidate, compact_related[0]]
        return titleize_phrase(" ".join(top_pair))

    def _is_valid_candidate(self, candidate: str) -> bool:
        parts = candidate.split()
        if not parts:
            return False
        if any(part in self._GENERIC_THEME_TOKENS for part in parts):
            return False
        if any(part.isdigit() for part in parts):
            return False
        if not all(len(part) >= 3 for part in parts):
            return False
        return any(part not in self._WEAK_THEME_TOKENS for part in parts)

    def _candidate_quality(self, candidate: str) -> int:
        return sum(1 for part in candidate.split() if part not in self._WEAK_THEME_TOKENS)
