from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(slots=True)
class LinkedInProfileSnapshot:
    profile_url: str
    headline: str
    posts: list[str]
    fetched_at: str
    warnings: list[str]


class LinkedInAutomationError(RuntimeError):
    pass


class LinkedInAutomator:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.storage_state_path = self.data_dir / "linkedin_storage_state.json"

    def fetch_profile(
        self,
        profile_url: str | None,
        max_posts: int = 12,
        username: str | None = None,
        password: str | None = None,
        headless: bool = False,
        force_reauth: bool = False,
        login_timeout_ms: int = 180000,
    ) -> LinkedInProfileSnapshot:
        playwright = self._import_playwright()
        warnings: list[str] = []

        with playwright.sync_playwright() as runner:
            browser = runner.chromium.launch(headless=headless)
            context_kwargs: dict[str, str] = {}
            if self.storage_state_path.exists() and not force_reauth:
                context_kwargs["storage_state"] = str(self.storage_state_path)
            context = browser.new_context(**context_kwargs)
            page = context.new_page()

            self._ensure_authenticated(
                page=page,
                username=username,
                password=password,
                login_timeout_ms=login_timeout_ms,
            )
            context.storage_state(path=str(self.storage_state_path))

            resolved_profile_url = self._resolve_profile_url(page, profile_url=profile_url)
            if not resolved_profile_url:
                raise LinkedInAutomationError(
                    "Could not determine LinkedIn profile URL. Pass your profile URL explicitly."
                )

            headline = self._fetch_headline(page, resolved_profile_url)
            posts = self._fetch_recent_posts(page, resolved_profile_url, max_posts=max_posts)
            if not posts:
                warnings.append("No recent post text detected from activity feed.")

            context.close()
            browser.close()

        return LinkedInProfileSnapshot(
            profile_url=resolved_profile_url,
            headline=headline,
            posts=posts,
            fetched_at=datetime.now(UTC).isoformat(),
            warnings=warnings,
        )

    def _import_playwright(self):
        try:
            from playwright import sync_api  # type: ignore
        except Exception as exc:  # pragma: no cover - environment dependency
            raise LinkedInAutomationError(
                "Playwright is required. Install with: py -3 -m pip install playwright "
                "and then run: py -3 -m playwright install chromium"
            ) from exc
        return sync_api

    def _ensure_authenticated(self, page, username: str | None, password: str | None, login_timeout_ms: int) -> None:
        page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded")
        if self._is_authenticated(page.url):
            return

        page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded")
        if username and password:
            page.locator("#username").fill(username)
            page.locator("#password").fill(password)
            page.locator("button[type='submit']").click()
            page.wait_for_load_state("domcontentloaded")
            page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded")
            if self._is_authenticated(page.url):
                return

        # Fallback: interactive login in a visible browser window.
        page.goto("https://www.linkedin.com/login", wait_until="domcontentloaded")
        try:
            page.wait_for_url(re.compile(r"https://www\.linkedin\.com/feed/?"), timeout=login_timeout_ms)
        except Exception as exc:
            raise LinkedInAutomationError(
                "LinkedIn login was not completed. Log in in the opened browser window and retry."
            ) from exc

    def _resolve_profile_url(self, page, profile_url: str | None) -> str:
        if profile_url and profile_url.strip():
            url = profile_url.strip()
            lower = url.lower()
            if not lower.startswith("http"):
                if lower.startswith("www.linkedin.com/"):
                    return f"https://{url.strip('/')}/"
                if "linkedin.com/in/" in lower:
                    return f"https://{url.strip('/')}/"
                return f"https://www.linkedin.com/in/{url.strip('/')}/"
            return url if url.endswith("/") else f"{url}/"

        page.goto("https://www.linkedin.com/feed/", wait_until="domcontentloaded")
        found = page.evaluate(
            """
            () => {
              const anchors = Array.from(document.querySelectorAll('a[href*="/in/"]'));
              for (const anchor of anchors) {
                const href = anchor.getAttribute('href') || '';
                if (href.includes('/in/')) {
                  return href.startsWith('http') ? href : `https://www.linkedin.com${href}`;
                }
              }
              return '';
            }
            """
        )
        return str(found or "").strip()

    def _fetch_headline(self, page, profile_url: str) -> str:
        page.goto(profile_url, wait_until="domcontentloaded")
        page.wait_for_timeout(1300)

        full_name = self._safe_text(page, "h1")
        tagline = self._safe_text(page, "div.text-body-medium.break-words")
        headline_candidate = " | ".join(part for part in [full_name, tagline] if part).strip(" |")
        return headline_candidate or full_name or "LinkedIn Professional"

    def _fetch_recent_posts(self, page, profile_url: str, max_posts: int) -> list[str]:
        activity_url = profile_url.rstrip("/") + "/recent-activity/all/"
        page.goto(activity_url, wait_until="domcontentloaded")
        for _ in range(4):
            page.mouse.wheel(0, 2200)
            page.wait_for_timeout(900)

        posts = page.evaluate(
            """
            (maxPosts) => {
              const selectors = [
                'div.update-components-text',
                'span.break-words',
                'div.feed-shared-update-v2__description',
                'div.feed-shared-text'
              ];
              const values = [];
              for (const selector of selectors) {
                const nodes = Array.from(document.querySelectorAll(selector));
                for (const node of nodes) {
                  const text = (node.innerText || '').replace(/\\s+/g, ' ').trim();
                  if (!text || text.length < 35) continue;
                  values.push(text);
                }
              }
              const unique = Array.from(new Set(values));
              return unique.slice(0, maxPosts);
            }
            """,
            max_posts,
        )
        return [str(item).strip() for item in (posts or []) if str(item).strip()]

    def _safe_text(self, page, selector: str) -> str:
        try:
            text = page.locator(selector).first.inner_text(timeout=4000)
        except Exception:
            return ""
        return " ".join(text.split())

    def _is_authenticated(self, url: str) -> bool:
        clean = (url or "").lower()
        return "linkedin.com/feed" in clean and "checkpoint" not in clean and "login" not in clean
