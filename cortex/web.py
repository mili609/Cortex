from __future__ import annotations

import argparse
import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .engine import CortexEngine
from .groq import DEFAULT_GROQ_MODEL, GroqError, refine_recommendations
from .history import RunStore, compare_runs
from .ingestion import IngestionResult, TrendIngestionService, default_live_config
from .linkedin import LinkedInAutomationError, LinkedInAutomator
from .models import DiscussionItem, ProfessionalProfileInput
from .main import _parse_datetime
from .text_utils import keywords


class CortexWebApp:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.engine = CortexEngine()
        self.store = RunStore(data_dir / "runs.jsonl")
        self.linkedin_automator = LinkedInAutomator(data_dir=data_dir)
        self.linkedin_profile_path = data_dir / "linkedin_profile.json"

    def analyze(self, payload: dict) -> dict:
        headline = str(payload.get("headline", "")).strip()
        posts = self._normalize_posts(payload.get("posts", []))
        top_n = max(1, min(10, int(payload.get("top_n", 5))))
        if not headline:
            raise ValueError("headline is required")

        profile = ProfessionalProfileInput(headline=headline, posts=posts)
        source_mode = str(payload.get("source", "manual")).strip().lower()
        ingestion_result = IngestionResult(discussions=[], source_counts={}, errors=[])

        if source_mode == "live":
            live_cfg = payload.get("live_config") or default_live_config()
            live_query = str(payload.get("live_query", "")).strip() or None
            max_live_items = max(5, min(400, int(payload.get("max_live_items", 120))))
            max_per_connector = max(5, min(200, int(payload.get("max_items_per_connector", 60))))
            service = TrendIngestionService.from_config_dict(live_cfg, override_query=live_query)
            ingestion_result = service.fetch_discussions(
                max_items_per_connector=max_per_connector,
                max_total=max_live_items,
            )
            discussions = ingestion_result.discussions
        else:
            discussions = self._normalize_discussions(payload.get("discussions", []))

        if not discussions:
            raise ValueError("No discussions available for analysis.")

        result = self.engine.analyze(profile=profile, discussions=discussions, top_n=top_n)
        llm_meta, llm_errors = self._maybe_refine_with_groq(
            payload=payload,
            headline=headline,
            posts=posts,
            recommendations=result.recommendations,
        )
        run = self._build_run_record(
            result=result,
            headline=headline,
            posts=posts,
            source_mode=source_mode,
            source_counts=ingestion_result.source_counts,
            errors=[*ingestion_result.errors, *llm_errors],
            discussions_count=len(discussions),
            llm=llm_meta,
        )
        self.store.append(run)
        return run

    def fetch_linkedin(self, payload: dict) -> dict:
        username = str(payload.get("username", "")).strip() or os.getenv("LINKEDIN_EMAIL", "")
        password = str(payload.get("password", "")).strip() or os.getenv("LINKEDIN_PASSWORD", "")
        profile_url = str(payload.get("profile_url", "")).strip() or None
        max_posts = max(3, min(30, int(payload.get("max_posts", 12))))
        force_reauth = bool(payload.get("force_reauth", False))
        # Use visible browser by default so initial auth can complete with MFA/captcha.
        headless = bool(payload.get("headless", False))

        snapshot = self.linkedin_automator.fetch_profile(
            profile_url=profile_url,
            max_posts=max_posts,
            username=username or None,
            password=password or None,
            headless=headless,
            force_reauth=force_reauth,
        )
        output = {
            "profile_url": snapshot.profile_url,
            "headline": snapshot.headline,
            "posts": snapshot.posts,
            "posts_count": len(snapshot.posts),
            "fetched_at": snapshot.fetched_at,
            "warnings": snapshot.warnings,
        }
        self.linkedin_profile_path.write_text(json.dumps(output, ensure_ascii=True, indent=2), encoding="utf-8")
        return output

    def get_linkedin_profile(self) -> dict:
        if not self.linkedin_profile_path.exists():
            return {}
        try:
            return json.loads(self.linkedin_profile_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}

    def analyze_profile(self, payload: dict) -> dict:
        """Analyze profile without generating recommendations - just build intellectual profile."""
        stored_profile = self.get_linkedin_profile()
        headline = str(payload.get("headline") or stored_profile.get("headline") or "").strip()
        posts = self._normalize_posts(payload.get("posts") or stored_profile.get("posts") or [])
        if not headline:
            raise ValueError("No LinkedIn profile loaded. Click 'Fetch LinkedIn' first.")

        profile = ProfessionalProfileInput(headline=headline, posts=posts)
        expertise = self.engine.profiler.analyze(profile)
        
        return {
            "headline": headline,
            "posts_count": len(posts),
            "expertise": {
                "primary_expertise": expertise.primary_expertise,
                "secondary_focus": expertise.secondary_focus,
                "audience_type": expertise.audience_type,
                "content_style_pattern": expertise.content_style_pattern,
            },
            "analyzed_at": datetime.now(UTC).isoformat(),
        }

    def suggest_from_linkedin(self, payload: dict) -> dict:
        stored_profile = self.get_linkedin_profile()
        headline = str(payload.get("headline") or stored_profile.get("headline") or "").strip()
        posts = self._normalize_posts(payload.get("posts") or stored_profile.get("posts") or [])
        if not headline:
            raise ValueError("No LinkedIn profile loaded. Click 'Fetch LinkedIn' first.")

        top_n = max(1, min(10, int(payload.get("top_n", 5))))
        live_cfg = payload.get("live_config") or default_live_config()
        live_query = str(payload.get("live_query", "")).strip() or self._infer_live_query(headline)
        max_live_items = max(5, min(400, int(payload.get("max_live_items", 120))))
        max_per_connector = max(5, min(200, int(payload.get("max_items_per_connector", 60))))

        service = TrendIngestionService.from_config_dict(live_cfg, override_query=live_query)
        ingestion_result = service.fetch_discussions(
            max_items_per_connector=max_per_connector,
            max_total=max_live_items,
        )
        discussions = ingestion_result.discussions
        source_mode = "linkedin-auto-live"
        source_counts = dict(ingestion_result.source_counts)
        errors = list(ingestion_result.errors)

        if not discussions:
            fallback_discussions = self._build_fallback_discussions(headline=headline, posts=posts)
            if fallback_discussions:
                discussions = fallback_discussions
                source_mode = "linkedin-fallback-profile"
                source_counts["profile_fallback"] = len(fallback_discussions)
                errors.append("live: no live discussions available; used profile-based fallback signals")
            else:
                raise ValueError("No live discussions available, and not enough profile content for fallback.")

        profile = ProfessionalProfileInput(headline=headline, posts=posts)
        result = self.engine.analyze(profile=profile, discussions=discussions, top_n=top_n)
        llm_meta, llm_errors = self._maybe_refine_with_groq(
            payload=payload,
            headline=headline,
            posts=posts,
            recommendations=result.recommendations,
        )
        run = self._build_run_record(
            result=result,
            headline=headline,
            posts=posts,
            source_mode=source_mode,
            source_counts=source_counts,
            errors=[*errors, *llm_errors],
            discussions_count=len(discussions),
            llm=llm_meta,
        )
        run["live_query"] = live_query
        self.store.append(run)
        return run

    def _build_fallback_discussions(self, headline: str, posts: list[str]) -> list[DiscussionItem]:
        seed_texts: list[str] = []
        if headline.strip():
            seed_texts.append(headline.strip())
        seed_texts.extend(post.strip() for post in posts if post.strip())

        if not seed_texts:
            return []

        now = datetime.now(UTC)
        fallback: list[DiscussionItem] = []
        for index, text in enumerate(seed_texts[:25]):
            published_at = now - timedelta(hours=index * 6)
            engagement = max(1.0, min(100.0, float(len(text.split()))))
            fallback.append(
                DiscussionItem(
                    text=text,
                    published_at=published_at,
                    engagement=engagement,
                )
            )
        return fallback

    def _maybe_refine_with_groq(
        self,
        payload: dict,
        headline: str,
        posts: list[str],
        recommendations,
    ) -> tuple[dict, list[str]]:
        use_groq = bool(payload.get("use_groq", True))
        selected_model = str(payload.get("groq_model", "")).strip() or DEFAULT_GROQ_MODEL

        if not use_groq:
            return {"enabled": False, "provider": "groq", "applied": False, "model": selected_model}, []

        if not os.getenv("GROQ_API_KEY", "").strip():
            return {"enabled": True, "provider": "groq", "applied": False, "model": selected_model}, []

        try:
            refined = refine_recommendations(
                headline=headline,
                posts=posts,
                recommendations=recommendations,
                model=selected_model,
            )
        except GroqError as exc:
            return (
                {"enabled": True, "provider": "groq", "applied": False, "model": selected_model},
                [f"groq: {exc}"],
            )

        recommendations[:] = refined
        return {"enabled": True, "provider": "groq", "applied": True, "model": selected_model}, []

    def _build_run_record(
        self,
        result,
        headline: str,
        posts: list[str],
        source_mode: str,
        source_counts: dict[str, int],
        errors: list[str],
        discussions_count: int,
        llm: dict | None = None,
    ) -> dict:
        return {
            "id": str(uuid.uuid4()),
            "created_at": datetime.now(UTC).isoformat(),
            "source_mode": source_mode,
            "profile": {"headline": headline, "posts": posts},
            "source_counts": source_counts,
            "errors": errors,
            "llm": llm or {"enabled": False, "provider": "groq", "applied": False, "model": DEFAULT_GROQ_MODEL},
            "discussions_count": discussions_count,
            "expertise": {
                "primary_expertise": result.expertise.primary_expertise,
                "secondary_focus": result.expertise.secondary_focus,
                "audience_type": result.expertise.audience_type,
                "content_style_pattern": result.expertise.content_style_pattern,
            },
            "content_gaps": [
                {
                    "theme": gap.theme,
                    "momentum": gap.momentum,
                    "coverage_in_posts": gap.coverage_in_posts,
                    "opportunity_score": gap.opportunity_score,
                }
                for gap in result.content_gaps
            ],
            "recommendations": [
                {
                    "topic": item.topic,
                    "score": item.score,
                    "reason": item.reason,
                    "relevance": item.relevance,
                    "momentum": item.momentum,
                    "novelty": item.novelty,
                    "engagement_potential": item.engagement_potential,
                }
                for item in result.recommendations
            ],
        }

    def list_history(self, limit: int = 40) -> list[dict]:
        rows = self.store.list_runs(limit=limit)
        summary: list[dict] = []
        for row in rows:
            recommendations = row.get("recommendations", [])
            top_topic = recommendations[0]["topic"] if recommendations else ""
            top_score = recommendations[0]["score"] if recommendations else None
            summary.append(
                {
                    "id": row.get("id"),
                    "created_at": row.get("created_at"),
                    "source_mode": row.get("source_mode"),
                    "headline": row.get("profile", {}).get("headline", ""),
                    "discussions_count": row.get("discussions_count", 0),
                    "top_topic": top_topic,
                    "top_score": top_score,
                }
            )
        return summary

    def get_run(self, run_id: str) -> dict | None:
        return self.store.get_run(run_id)

    def compare(self, left_id: str, right_id: str) -> dict:
        left = self.store.get_run(left_id)
        right = self.store.get_run(right_id)
        if left is None or right is None:
            raise ValueError("One or both run IDs were not found.")
        return compare_runs(left=left, right=right)

    def _normalize_posts(self, payload: object) -> list[str]:
        if isinstance(payload, list):
            return [str(item).strip() for item in payload if str(item).strip()]
        if isinstance(payload, str):
            return [line.strip() for line in payload.splitlines() if line.strip()]
        return []

    def _normalize_discussions(self, payload: object) -> list[DiscussionItem]:
        discussions: list[DiscussionItem] = []
        if isinstance(payload, list):
            for entry in payload:
                if isinstance(entry, str):
                    text = entry.strip()
                    if text:
                        discussions.append(
                            DiscussionItem(
                                text=text,
                                published_at=datetime.now(UTC),
                                engagement=1.0,
                            )
                        )
                    continue
                if isinstance(entry, dict):
                    text = str(entry.get("text", "")).strip()
                    if not text:
                        continue
                    raw_dt = entry.get("published_at")
                    published_at = _parse_datetime(str(raw_dt)) if raw_dt else datetime.now(UTC)
                    engagement = float(entry.get("engagement", 0.0))
                    discussions.append(
                        DiscussionItem(
                            text=text,
                            published_at=published_at,
                            engagement=engagement,
                        )
                    )
        return discussions

    def _infer_live_query(self, headline: str) -> str:
        terms = [term for term in keywords(headline) if len(term) > 3][:5]
        if not terms:
            return "professional research trends"
        return " ".join(terms)


class CortexRequestHandler(BaseHTTPRequestHandler):
    app: CortexWebApp
    index_html_path: Path

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        if path == "/":
            self._serve_index()
            return
        if path == "/api/history":
            self._send_json(200, {"runs": self.app.list_history(limit=80)})
            return
        if path.startswith("/api/history/"):
            run_id = path.rsplit("/", 1)[-1]
            run = self.app.get_run(run_id)
            if run is None:
                self._send_json(404, {"error": "run not found"})
                return
            self._send_json(200, run)
            return
        if path == "/api/compare":
            params = parse_qs(parsed.query)
            left_id = (params.get("left_id") or [""])[0]
            right_id = (params.get("right_id") or [""])[0]
            if not left_id or not right_id:
                self._send_json(400, {"error": "left_id and right_id are required"})
                return
            try:
                comparison = self.app.compare(left_id=left_id, right_id=right_id)
            except ValueError as exc:
                self._send_json(404, {"error": str(exc)})
                return
            self._send_json(200, comparison)
            return
        if path == "/api/default-live-config":
            self._send_json(200, default_live_config())
            return
        if path == "/api/linkedin/profile":
            self._send_json(200, self.app.get_linkedin_profile())
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        body = self._read_json_body()
        if body is None:
            self._send_json(400, {"error": "invalid JSON payload"})
            return
        try:
            if parsed.path == "/api/analyze":
                run = self.app.analyze(body)
                self._send_json(200, run)
                return
            if parsed.path == "/api/linkedin/fetch":
                profile = self.app.fetch_linkedin(body)
                self._send_json(200, profile)
                return
            if parsed.path == "/api/analyze-profile":
                analysis = self.app.analyze_profile(body)
                self._send_json(200, analysis)
                return
            if parsed.path == "/api/suggest":
                run = self.app.suggest_from_linkedin(body)
                self._send_json(200, run)
                return
        except LinkedInAutomationError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        except ValueError as exc:
            self._send_json(400, {"error": str(exc)})
            return
        except Exception as exc:  # pragma: no cover - defensive fallback
            self._send_json(500, {"error": f"request failed: {exc}"})
            return
        self._send_json(404, {"error": "not found"})

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        return

    def _serve_index(self) -> None:
        if not self.index_html_path.exists():
            self._send_json(500, {"error": "index.html not found"})
            return
        content = self.index_html_path.read_text(encoding="utf-8")
        body = content.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict | None:
        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return None
        if content_length <= 0:
            return {}
        raw = self.rfile.read(content_length)
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            return None

    def _send_json(self, status_code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=True).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run Cortex web UI")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Host to bind")
    parser.add_argument("--port", type=int, default=8080, help="Port to bind")
    parser.add_argument("--data-dir", type=Path, default=Path("data"), help="Directory for run history storage")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    app = CortexWebApp(data_dir=args.data_dir)
    index_path = Path(__file__).resolve().parent / "web_assets" / "index.html"

    handler = CortexRequestHandler
    handler.app = app
    handler.index_html_path = index_path

    server = ThreadingHTTPServer((args.host, args.port), handler)
    print(f"Cortex UI running on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
