import asyncio
import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any

from dotenv import load_dotenv
from pathlib import Path

from telegram import Update
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)


# ============================================================
# 1. CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")

TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID_RAW = os.getenv("TELEGRAM_CHAT_ID")
GH_ACTIONS_TOKEN = os.getenv("GH_ACTIONS_TOKEN")

# Public repository settings: these are not secrets.
GITHUB_OWNER = os.getenv("GITHUB_OWNER", "printAngeli007")
GITHUB_REPO = os.getenv("GITHUB_REPO", "EnergomonitoringKR")
GITHUB_WORKFLOW_FILE = os.getenv("GITHUB_WORKFLOW_FILE", "gis-report.yml")
GITHUB_REF = os.getenv("GITHUB_REF", "main")
GITHUB_API_VERSION = "2022-11-28"


# ============================================================
# 2. LOGGING
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)

# Avoid logging HTTP URLs that can contain credentials or tokens.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)
logging.getLogger("telegram").setLevel(logging.WARNING)


# ============================================================
# 3. CONFIG VALIDATION
# ============================================================

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN is missing from environment variables.")

if not TELEGRAM_CHAT_ID_RAW:
    raise RuntimeError("TELEGRAM_CHAT_ID is missing from environment variables.")

try:
    TELEGRAM_CHAT_ID = int(TELEGRAM_CHAT_ID_RAW)
except ValueError as exc:
    raise RuntimeError("TELEGRAM_CHAT_ID must be an integer, e.g. -1001234567890.") from exc

if TELEGRAM_CHAT_ID == 0:
    raise RuntimeError("TELEGRAM_CHAT_ID cannot be zero.")

if not GH_ACTIONS_TOKEN:
    raise RuntimeError("GH_ACTIONS_TOKEN is missing from environment variables.")

if not GITHUB_OWNER or not GITHUB_REPO or not GITHUB_WORKFLOW_FILE or not GITHUB_REF:
    raise RuntimeError("GitHub repository/workflow settings are incomplete.")


# Prevent multiple manual dispatches from being submitted simultaneously.
report_dispatch_lock = asyncio.Lock()


# ============================================================
# 4. GITHUB ACTIONS DISPATCH
# ============================================================

def dispatch_github_workflow_sync() -> dict[str, Any]:
    """Trigger the configured GitHub Actions workflow via GitHub REST API."""

    url = (
        f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}"
        f"/actions/workflows/{GITHUB_WORKFLOW_FILE}/dispatches"
    )

    payload = json.dumps({"ref": GITHUB_REF}).encode("utf-8")

    request = urllib.request.Request(
        url=url,
        data=payload,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {GH_ACTIONS_TOKEN}",
            "X-GitHub-Api-Version": GITHUB_API_VERSION,
            "Content-Type": "application/json",
            "User-Agent": "EnergomonitoringKR-TelegramBot",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            raw_body = response.read().decode("utf-8", errors="replace")
            if response.status not in (200, 201, 202, 204):
                raise RuntimeError(
                    f"GitHub API returned HTTP {response.status}."
                )

            if not raw_body:
                return {"status": response.status}

            try:
                return json.loads(raw_body)
            except json.JSONDecodeError:
                return {"status": response.status}

    except urllib.error.HTTPError as exc:
        # Do not log the request headers/token. GitHub's response body is
        # useful for diagnosing missing permissions or an incorrect workflow path.
        details = exc.read().decode("utf-8", errors="replace")
        details = details[:700] if details else "No response details."
        raise RuntimeError(
            f"GitHub API returned HTTP {exc.code}: {details}"
        ) from exc

    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Could not connect to GitHub API: {exc.reason}"
        ) from exc


async def dispatch_github_workflow() -> dict[str, Any]:
    """Run the blocking GitHub API request outside the asyncio event loop."""
    return await asyncio.to_thread(dispatch_github_workflow_sync)


# ============================================================
# 5. TELEGRAM COMMANDS
# ============================================================

async def start_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    chat = update.effective_chat
    if chat is None:
        return

    await context.bot.send_message(
        chat_id=chat.id,
        text=(
            "Вітаю! Я — асистент системи Енергомоніторинг.\n\n"
            "Доступні команди:\n"
            "/report — запустити формування звіту\n"
            "/status — перевірити стан бота\n"
            "/chatid — отримати ID поточного чату"
        ),
    )


async def status_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    chat = update.effective_chat
    if chat is None:
        return

    await context.bot.send_message(
        chat_id=chat.id,
        text=(
            "🟢 Telegram-бот працює.\n"
            "☁️ GitHub Actions використовується для формування GIS-звітів.\n"
            "🕔 Автоматичний запуск: Пн–Пт о 17:00 (Europe/Kyiv)."
        ),
    )


async def chatid_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    chat = update.effective_chat
    if chat is None:
        return

    logger.info("Chat ID requested. Chat type: %s", chat.type)

    await context.bot.send_message(
        chat_id=chat.id,
        text=(
            f"ID цього чату: {chat.id}\n"
            f"Тип чату: {chat.type}\n"
            f"Цільова група звітів: {TELEGRAM_CHAT_ID}"
        ),
    )


async def report_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    """Trigger the GIS report workflow on GitHub Actions."""

    chat = update.effective_chat
    if chat is None:
        return

    # Keep report generation restricted to the configured target group.
    if chat.id != TELEGRAM_CHAT_ID:
        await context.bot.send_message(
            chat_id=chat.id,
            text="⛔ Команду /report можна запускати лише з цільової Support-групи.",
        )
        return

    if report_dispatch_lock.locked():
        await context.bot.send_message(
            chat_id=chat.id,
            text="⏳ Запит на формування звіту вже передається до GitHub Actions. Спробуйте трохи пізніше.",
        )
        return

    async with report_dispatch_lock:
        await context.bot.send_message(
            chat_id=chat.id,
            text="⏳ Передаю запит на формування GIS-звіту до GitHub Actions...",
        )

        try:
            result = await dispatch_github_workflow()

            run_url = result.get("html_url")
            message = (
                "✅ GitHub Actions прийняв запит на формування звіту.\n"
                "Після завершення GIS-звіт буде надіслано сюди автоматично."
            )

            if run_url:
                message += f"\n\nПереглянути виконання: {run_url}"

            await context.bot.send_message(
                chat_id=chat.id,
                text=message,
                disable_web_page_preview=True,
            )

            logger.info("GitHub Actions workflow dispatch accepted.")

        except Exception as exc:
            logger.exception("Could not dispatch GitHub Actions workflow.")

            await context.bot.send_message(
                chat_id=chat.id,
                text=(
                    "❌ Не вдалося запустити GitHub Actions.\n"
                    f"Причина: {str(exc)[:500]}"
                ),
            )


# ============================================================
# 6. ERROR HANDLER
# ============================================================

async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
) -> None:
    logger.error(
        "Unhandled Telegram update error:",
        exc_info=context.error,
    )


# ============================================================
# 7. APPLICATION LIFECYCLE
# ============================================================

async def post_init(application: Application) -> None:
    logger.info("Telegram bot initialized.")
    logger.info("Target chat ID configured: %s", TELEGRAM_CHAT_ID)
    logger.info(
        "GitHub workflow configured: %s/%s/actions/workflows/%s (ref: %s)",
        GITHUB_OWNER,
        GITHUB_REPO,
        GITHUB_WORKFLOW_FILE,
        GITHUB_REF,
    )


async def post_shutdown(application: Application) -> None:
    logger.info("Telegram bot stopped.")


# ============================================================
# 8. MAIN
# ============================================================

def main() -> None:
    application = (
        Application.builder()
        .token(TELEGRAM_BOT_TOKEN)
        .connect_timeout(30)
        .read_timeout(60)
        .write_timeout(60)
        .pool_timeout(30)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("status", status_command))
    application.add_handler(CommandHandler("chatid", chatid_command))
    application.add_handler(CommandHandler("report", report_command))
    application.add_error_handler(error_handler)

    logger.info("Starting Telegram bot...")
    application.run_polling(bootstrap_retries=5)


if __name__ == "__main__":
    main()
