from pathlib import Path
from datetime import datetime


def validate_report(report_path: str | Path) -> Path:
    """
    Перевіряє, чи існує файл звіту та чи готовий він до відправлення.

    Перевірки:
    - файл існує;
    - це файл, а не папка;
    - формат XLS або XLSX;
    - файл не порожній.
    """

    path = Path(report_path)

    if not path.exists():
        raise FileNotFoundError(
            f"Файл звіту не знайдено: {path}"
        )

    if not path.is_file():
        raise ValueError(
            f"Вказаний шлях не є файлом: {path}"
        )

    if path.suffix.lower() not in (".xls", ".xlsx"):
        raise ValueError(
            f"Непідтримуваний формат файлу: {path.suffix}"
        )

    if path.stat().st_size == 0:
        raise ValueError(
            f"Файл звіту порожній: {path.name}"
        )

    return path


def get_report_caption(report_path: str | Path) -> str:
    """
    Формує текст підпису до звіту для Telegram.
    """

    path = validate_report(report_path)

    file_size_mb = path.stat().st_size / (1024 * 1024)

    modified_time = datetime.fromtimestamp(
        path.stat().st_mtime
    ).strftime("%d.%m.%Y %H:%M")

    caption = (
        "📊 Звіт «Контроль за внесенням даних»\n"
        f"📅 Файл: {path.name}\n"
        f"🕒 Сформовано: {modified_time}\n"
        f"📦 Розмір: {file_size_mb:.2f} MB"
    )

    return caption


def prepare_report(report_path: str | Path) -> tuple[Path, str]:
    """
    Готує звіт до відправлення в Telegram.

    Повертає:
    - абсолютний шлях до файлу;
    - текст підпису.
    """

    path = validate_report(report_path)
    caption = get_report_caption(path)

    return path, caption