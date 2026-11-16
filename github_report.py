
import os
import asyncio
import logging

from pathlib import Path

from telegram import Bot

from gis_client import generate_report, get_report_period
from report import prepare_report


# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)


# ============================================================
# ENVIRONMENT
# ============================================================

def get_required_env(name: str) -> str:
    value = os.getenv(name)

    if not value:
        raise RuntimeError(
            f"Required environment variable is missing: {name}"
        )

    return value


GIS_USERNAME = get_required_env("GIS_USERNAME")
GIS_PASSWORD = get_required_env("GIS_PASSWORD")

TELEGRAM_BOT_TOKEN = get_required_env("TELEGRAM_BOT_TOKEN")
TELEGRAM_CHAT_ID = int(get_required_env("TELEGRAM_CHAT_ID"))


# ============================================================
# TELEGRAM
# ============================================================

async def send_report(
    report_path: Path,
    caption: str,
) -> None:
    """
    Sends the generated XLS report to the configured Telegram group.
    """

    bot = Bot(token=TELEGRAM_BOT_TOKEN)

    await bot.initialize()

    try:
        with report_path.open("rb") as report_file:
            await bot.send_document(
                chat_id=TELEGRAM_CHAT_ID,
                document=report_file,
                filename=report_path.name,
                caption=caption,
                read_timeout=120,
                write_timeout=120,
                connect_timeout=30,
                pool_timeout=30,
            )

        logger.info("Report successfully sent to Telegram.")

    finally:
        await bot.shutdown()


# ============================================================
# MAIN
# ============================================================

def main() -> None:
    logger.info("Starting GIS report workflow.")

    # Determine the reporting period once.
    start_date, end_date = get_report_period()

    logger.info(
        "Report period: %s - %s",
        start_date,
        end_date,
    )

    # Generate and download the GIS report.
    report_path = generate_report(
        start_date=start_date,
        end_date=end_date,
    )

    # Validate the downloaded file.
    path, _ = prepare_report(report_path)

    caption = (
        "Звіт «Контроль за внесенням даних» "
        f"з {start_date} по {end_date}"
    )

    logger.info("Generated file: %s", path.name)
    logger.info("Sending report to Telegram...")

    # Send the report.
    asyncio.run(
        send_report(
            report_path=path,
            caption=caption,
        )
    )

    logger.info("GIS report workflow completed successfully.")


if __name__ == "__main__":
    main()
