from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request

from .models import TopicRecommendation


GROQ_CHAT_COMPLETIONS_URL = "https://api.groq.com/openai/v1/chat/completions"
DEFAULT_GROQ_MODEL = "llama-3.3-70b-versatile"


class GroqError(RuntimeError):
    pass


def refine_recommendations(
    *,
    headline: str,
    posts: list[str],
    recommendations: list[TopicRecommendation],
    api_key: str | None = None,
    model: str | None = None,
    timeout_seconds: int = 20,
) -> list[TopicRecommendation]:
    if not recommendations:
        return recommendations

    token = (api_key or os.getenv("GROQ_API_KEY", "")).strip()
    if not token:
        raise GroqError("GROQ_API_KEY is not set.")

    selected_model = (model or os.getenv("GROQ_MODEL") or DEFAULT_GROQ_MODEL).strip()
    if not selected_model:
        selected_model = DEFAULT_GROQ_MODEL

    payload = {
        "model": selected_model,
        "temperature": 0.2,
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "You are an editorial strategy assistant. "
                    "Rewrite recommendations to be concise, specific, and professional. "
                    "Keep each reason factual and under 220 characters. "
                    "Return ONLY valid JSON object with key 'recommendations'."
                ),
            },
            {
                "role": "user",
                "content": _build_user_prompt(headline=headline, posts=posts, recommendations=recommendations),
            },
        ],
    }

    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        GROQ_CHAT_COMPLETIONS_URL,
        data=body,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=max(5, timeout_seconds)) as response:
            response_text = response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        message = exc.read().decode("utf-8", errors="replace") if exc.fp else str(exc)
        raise GroqError(f"Groq HTTP {exc.code}: {message}") from exc
    except Exception as exc:
        raise GroqError(f"Groq request failed: {exc}") from exc

    try:
        completion_payload = json.loads(response_text)
        content = completion_payload["choices"][0]["message"]["content"]
    except Exception as exc:
        raise GroqError(f"Invalid Groq response payload: {exc}") from exc

    parsed = _parse_json_object(content)
    updated_rows = parsed.get("recommendations") if isinstance(parsed, dict) else None
    if not isinstance(updated_rows, list) or not updated_rows:
        raise GroqError("Groq returned no recommendation rows.")

    by_original: dict[str, dict] = {}
    for row in updated_rows:
        if not isinstance(row, dict):
            continue
        original_topic = str(row.get("original_topic", "")).strip()
        if original_topic:
            by_original[original_topic] = row

    refined: list[TopicRecommendation] = []
    for index, item in enumerate(recommendations):
        row = by_original.get(item.topic)
        if row is None and index < len(updated_rows) and isinstance(updated_rows[index], dict):
            row = updated_rows[index]

        if row is None:
            refined.append(item)
            continue

        topic = str(row.get("topic") or item.topic).strip() or item.topic
        reason = str(row.get("reason") or item.reason).strip() or item.reason
        refined.append(
            TopicRecommendation(
                topic=topic[:180],
                score=item.score,
                reason=reason[:320],
                relevance=item.relevance,
                momentum=item.momentum,
                novelty=item.novelty,
                engagement_potential=item.engagement_potential,
            )
        )

    return refined


def _build_user_prompt(
    *,
    headline: str,
    posts: list[str],
    recommendations: list[TopicRecommendation],
) -> str:
    post_samples = [entry.strip() for entry in posts if entry.strip()][:5]
    rows = [
        {
            "original_topic": rec.topic,
            "score": rec.score,
            "reason": rec.reason,
        }
        for rec in recommendations
    ]
    return json.dumps(
        {
            "task": (
                "Rewrite each recommendation to improve clarity and specificity for LinkedIn content strategy. "
                "Keep same intent and order."
            ),
            "profile": {
                "headline": headline,
                "recent_posts": post_samples,
            },
            "input_recommendations": rows,
            "output_schema": {
                "recommendations": [
                    {
                        "original_topic": "string",
                        "topic": "string",
                        "reason": "string",
                    }
                ]
            },
        },
        ensure_ascii=True,
    )


def _parse_json_object(raw: str) -> dict:
    text = raw.strip()
    try:
        value = json.loads(text)
        if isinstance(value, dict):
            return value
    except json.JSONDecodeError:
        pass

    match = re.search(r"\{.*\}", text, re.DOTALL)
    if not match:
        raise GroqError("Groq response did not contain JSON object.")

    try:
        value = json.loads(match.group(0))
    except json.JSONDecodeError as exc:
        raise GroqError(f"Failed to parse JSON object from Groq response: {exc}") from exc
    if not isinstance(value, dict):
        raise GroqError("Parsed Groq response was not a JSON object.")
    return value
