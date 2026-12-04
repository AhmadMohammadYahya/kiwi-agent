"""Browser Use (Playwright + HTTP fallback) and Computer Use controller for Kiwi."""

from __future__ import annotations

import html.parser
import platform
import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Any

from .sandbox import WorkspaceSandbox


class _SimpleHTMLTextExtractor(html.parser.HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self._skip = False
        self.title = ""
        self._in_title = False
        self.chunks: list[str] = []
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript"}:
            self._skip = True
        elif t == "title":
            self._in_title = True
        elif t == "a":
            for k, v in attrs:
                if k.lower() == "href" and v and v.startswith(("http://", "https://")):
                    self.links.append(v)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"script", "style", "noscript"}:
            self._skip = False
        elif t == "title":
            self._in_title = False

    def handle_data(self, data: str) -> None:
        text = data.strip()
        if not text or self._skip:
            return
        if self._in_title:
            self.title += text
        else:
            self.chunks.append(text)


class BrowserComputerController:
    """Provides browser automation (Playwright or HTTP fallback) and computer-use actions."""

    def __init__(self, sandbox: WorkspaceSandbox) -> None:
        self.sandbox = sandbox
        self._last_url: str = ""
        self._last_text: str = ""

    def browser_action(
        self,
        action: str,
        *,
        url: str | None = None,
        selector: str | None = None,
        text: str | None = None,
        path: str | None = None,
        timeout_ms: int = 15_000,
    ) -> tuple[bool, str]:
        """Execute a browser action using Playwright if available, else HTTP fallback for open/extract."""
        act = action.strip().lower()
        if act not in {"open", "click", "type", "screenshot", "extract"}:
            return False, f"Unsupported browser action '{action}'. Use: open, extract, click, type, screenshot."

        # Try Playwright first for full headless browser rendering & DOM interaction
        try:
            from playwright.sync_api import sync_playwright  # type: ignore[import-not-found]

            return self._run_playwright(
                sync_playwright,
                act,
                url=url or self._last_url,
                selector=selector,
                text=text,
                path=path,
                timeout_ms=timeout_ms,
            )
        except ImportError:
            pass
        except Exception as exc:  # noqa: BLE001
            return False, f"Playwright browser error: {exc}"

        # Graceful HTTP/HTML fallback when Playwright is not installed
        if act in {"open", "extract"}:
            target_url = (url or self._last_url or "").strip()
            if not target_url.startswith(("http://", "https://")):
                return False, "A valid http:// or https:// URL is required."
            try:
                req = urllib.request.Request(target_url, headers={"User-Agent": "KiwiAgent/0.2"})
                with urllib.request.urlopen(req, timeout=timeout_ms / 1000.0) as resp:
                    raw = resp.read(250_000).decode("utf-8", errors="replace")
                parser = _SimpleHTMLTextExtractor()
                parser.feed(raw)
                self._last_url = target_url
                self._last_text = " ".join(parser.chunks)
                preview = self._last_text[:4000]
                links_block = "\n".join(f"- {u}" for u in parser.links[:10])
                out = f"URL: {target_url}\nTitle: {parser.title or '(no title)'}\n\n{preview}"
                if links_block:
                    out += f"\n\nTop Links:\n{links_block}"
                return True, out
            except Exception as exc:  # noqa: BLE001
                return False, f"HTTP fetch failed for '{target_url}': {exc}"

        return (
            False,
            f"Browser action '{act}' requires Playwright. Install with: pip install playwright && playwright install chromium",
        )

    def _run_playwright(
        self,
        sync_playwright: Any,
        action: str,
        *,
        url: str,
        selector: str | None,
        text: str | None,
        path: str | None,
        timeout_ms: int,
    ) -> tuple[bool, str]:
        if not url or not url.startswith(("http://", "https://")):
            return False, "A valid http:// or https:// URL is required."
        self._last_url = url

        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(url, timeout=timeout_ms, wait_until="domcontentloaded")

            if action == "open":
                title = page.title()
                body = page.inner_text("body")[:4000]
                browser.close()
                return True, f"URL: {url}\nTitle: {title}\n\n{body}"

            if action == "extract":
                sel = selector or "body"
                extracted = page.inner_text(sel, timeout=timeout_ms)[:4000]
                browser.close()
                return True, f"Extracted ({sel}) from {url}:\n{extracted}"

            if action == "click":
                if not selector:
                    browser.close()
                    return False, "selector is required for browser click."
                page.click(selector, timeout=timeout_ms)
                title = page.title()
                browser.close()
                return True, f"Clicked '{selector}' on {url} (page title: {title})."

            if action == "type":
                if not selector or text is None:
                    browser.close()
                    return False, "selector and text are required for browser type."
                page.fill(selector, text, timeout=timeout_ms)
                browser.close()
                return True, f"Typed into '{selector}' on {url}."

            if action == "screenshot":
                rel_out = path or "browser_screenshot.png"
                target = self.sandbox.resolve_path(rel_out, must_exist=False)
                target.parent.mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(target), full_page=True)
                browser.close()
                return True, f"Saved browser screenshot to '{self.sandbox.rel_path(target)}'."

            browser.close()
            return False, f"Unknown browser action '{action}'."

    def computer_action(
        self,
        action: str,
        *,
        x: int | None = None,
        y: int | None = None,
        text: str | None = None,
        path: str | None = None,
    ) -> tuple[bool, str]:
        """Execute a computer-use action (screenshot, or OS-level GUI interaction)."""
        act = action.strip().lower()
        if act == "screenshot":
            rel_out = path or "desktop_screenshot.png"
            target = self.sandbox.resolve_path(rel_out, must_exist=False)
            target.parent.mkdir(parents=True, exist_ok=True)

            if platform.system() == "Darwin" and shutil.which("screencapture"):
                proc = subprocess.run(
                    ["screencapture", "-x", str(target)],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )
                if proc.returncode == 0 and target.exists():
                    return True, f"Captured desktop screenshot to '{self.sandbox.rel_path(target)}'."
                return False, f"screencapture failed: {proc.stderr.strip()}"
            return False, "Desktop screenshot capture requires macOS screencapture."

        if act in {"click", "type", "key"}:
            if platform.system() == "Darwin" and shutil.which("osascript"):
                if act == "type" and text:
                    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
                    script = f'tell application "System Events" to keystroke "{escaped}"'
                    proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10)
                    if proc.returncode == 0:
                        return True, f"Typed text via System Events ({len(text)} chars)."
                    return False, f"Computer type failed: {proc.stderr.strip()}"
                if act == "key" and text:
                    escaped = text.replace("\\", "\\\\").replace('"', '\\"')
                    script = f'tell application "System Events" to keystroke "{escaped}"'
                    proc = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=10)
                    if proc.returncode == 0:
                        return True, f"Pressed key '{text}'."
                    return False, f"Computer key failed: {proc.stderr.strip()}"
                if act == "click" and x is not None and y is not None:
                    if shutil.which("cliclick"):
                        proc = subprocess.run(["cliclick", f"c:{x},{y}"], capture_output=True, text=True, timeout=10)
                        if proc.returncode == 0:
                            return True, f"Clicked at ({x}, {y})."
                        return False, f"cliclick failed: {proc.stderr.strip()}"
                    return False, "Desktop coordinate click requires 'cliclick' (brew install cliclick)."
            return False, f"Computer action '{act}' is not supported on this OS or missing arguments."

        return False, f"Unsupported computer action '{action}'. Use: screenshot, click, type, key."
