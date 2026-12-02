import os
import time

from pathlib import Path
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

from playwright.sync_api import (
    sync_playwright,
    TimeoutError as PlaywrightTimeoutError,
)


# ============================================================
# 1. НАЛАШТУВАННЯ ПРОЄКТУ
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

# Завантаження змінних із .env у папці проєкту
load_dotenv(BASE_DIR / ".env")

# Часовий пояс України
TIMEZONE = ZoneInfo("Europe/Kyiv")

# GIS
LOGIN_URL = "https://geo.kr.gov.ua/login?redirect=/gis/"
REPORT_URL = "https://geo.kr.gov.ua/gis/ee.reports?report=control_data"

# Папка для завантажених звітів
DOWNLOAD_DIR = BASE_DIR / "reports"

# Параметри звіту
DAYS_WITHOUT_CONSUMPTION = 1

# Індекси списків:
# 0 — групування
# 1 — формат звіту
GROUPING_DROPDOWN_INDEX = 0
FORMAT_DROPDOWN_INDEX = 1

# За замовчуванням браузер видимий.
# Для серверного запуску можна встановити GIS_HEADLESS=true у .env
GIS_HEADLESS = os.getenv("GIS_HEADLESS", "false").lower() in (
    "true",
    "1",
    "yes",
)


# ============================================================
# 2. ПЕРІОД ЗВІТУ
# ============================================================

def get_report_period():
    """
    Визначає період формування звіту.

    Понеділок:
        попередня п'ятниця — поточний понеділок.

    Інші дні:
        вчора — сьогодні.

    Усі дати визначаються за часовим поясом Europe/Kyiv.

    Повертає:
        tuple[str, str] у форматі ДД.ММ.РРРР.
    """

    today = datetime.now(TIMEZONE).date()

    if today.weekday() == 0:
        start_date = today - timedelta(days=3)
    else:
        start_date = today - timedelta(days=1)

    return (
        start_date.strftime("%d.%m.%Y"),
        today.strftime("%d.%m.%Y"),
    )


def normalize_report_date(value):
    """
    Перевіряє дату та приводить її до формату ДД.ММ.РРРР.

    Підтримує:
    - datetime;
    - date;
    - рядок ДД.ММ.РРРР.
    """

    if isinstance(value, datetime):
        return value.strftime("%d.%m.%Y")

    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")

    if isinstance(value, str):
        try:
            parsed_date = datetime.strptime(
                value,
                "%d.%m.%Y",
            )
            return parsed_date.strftime("%d.%m.%Y")

        except ValueError:
            raise ValueError(
                f"Некоректний формат дати: {value}. "
                "Очікується ДД.ММ.РРРР."
            )

    raise TypeError(
        "Дата повинна бути об'єктом date, datetime або рядком."
    )


# ============================================================
# 3. ВИБІР ПУНКТІВ У КАСТОМНИХ СПИСКАХ GIS
# ============================================================

def select_custom_option(page, dropdown_index, option_text):
    """
    Відкриває кастомний список GIS
    і вибирає потрібний пункт за точним текстом.
    """

    dropdowns = page.get_by_role("combobox")

    if dropdown_index >= dropdowns.count():
        raise RuntimeError(
            f"Не знайдено список №{dropdown_index}. "
            f"Кількість доступних списків: {dropdowns.count()}."
        )

    dropdown = dropdowns.nth(dropdown_index)

    dropdown.click()
    page.wait_for_timeout(500)

    # Спочатку шукаємо стандартний ARIA option
    option = page.get_by_role(
        "option",
        name=option_text,
        exact=True,
    )

    for i in range(option.count()):
        candidate = option.nth(i)

        if candidate.is_visible():
            candidate.click()

            print(f"Вибрано: {option_text}")
            return

    # Якщо список не використовує role="option",
    # шукаємо видимий елемент за точним текстом
    text_elements = page.get_by_text(
        option_text,
        exact=True,
    )

    for i in range(text_elements.count()):
        candidate = text_elements.nth(i)

        if candidate.is_visible():
            candidate.click()

            print(f"Вибрано: {option_text}")
            return

    raise RuntimeError(
        f"Не вдалося знайти пункт '{option_text}' "
        f"у списку №{dropdown_index}."
    )


# ============================================================
# 4. ФОРМУВАННЯ ТА ЗАВАНТАЖЕННЯ ЗВІТУ
# ============================================================

def generate_report(start_date=None, end_date=None):
    """
    Авторизується в GIS, формує звіт
    «Контроль за внесенням даних» і завантажує XLS.

    Параметри:
        start_date — початок періоду;
        end_date — кінець періоду.

    Якщо обидві дати не передані,
    автоматично визначається стандартний період.

    Повертає:
        Абсолютний шлях до завантаженого файлу.
    """

    # --------------------------------------------------------
    # Перевірка облікових даних
    # --------------------------------------------------------

    username = os.getenv("GIS_USERNAME")
    password = os.getenv("GIS_PASSWORD")

    if not username or not password:
        raise ValueError(
            "Не знайдено GIS_USERNAME або GIS_PASSWORD "
            "у файлі .env."
        )

    # --------------------------------------------------------
    # Визначення та перевірка періоду
    # --------------------------------------------------------

    if start_date is None and end_date is None:
        start_date, end_date = get_report_period()

    elif start_date is None or end_date is None:
        raise ValueError(
            "Потрібно передати обидві дати: start_date та end_date."
        )

    start_date = normalize_report_date(start_date)
    end_date = normalize_report_date(end_date)

    start_date_obj = datetime.strptime(
        start_date,
        "%d.%m.%Y",
    ).date()

    end_date_obj = datetime.strptime(
        end_date,
        "%d.%m.%Y",
    ).date()

    if start_date_obj > end_date_obj:
        raise ValueError(
            "Дата початку звіту не може бути пізнішою за дату завершення."
        )

    # --------------------------------------------------------
    # Підготовка папки
    # --------------------------------------------------------

    DOWNLOAD_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    print("\n" + "=" * 55)
    print("ФОРМУВАННЯ GIS-ЗВІТУ")
    print("=" * 55)

    print(f"Період: {start_date} — {end_date}")
    print(
        f"Діб без споживання: "
        f"{DAYS_WITHOUT_CONSUMPTION}"
    )
    print("Групування: За галузями")
    print("Формат: XLS")
    print(f"Папка збереження: {DOWNLOAD_DIR}")

    # --------------------------------------------------------
    # Запуск Playwright
    # --------------------------------------------------------

    with sync_playwright() as p:

        browser = p.chromium.launch(
            headless=GIS_HEADLESS,
        )

        try:
            page = browser.new_page(
                accept_downloads=True,
            )

            page.set_default_timeout(15000)

            # =================================================
            # КРОК 1. АВТОРИЗАЦІЯ
            # =================================================

            print("\n[1/9] Відкриваємо GIS...")

            page.goto(
                LOGIN_URL,
                wait_until="domcontentloaded",
            )

            print("[2/9] Авторизуємося...")

            page.locator(
                "#LoggingEmailAddress"
            ).fill(username)

            page.locator(
                "#loggingPassword"
            ).fill(password)

            page.locator(
                'button[type="submit"]'
            ).click()

            page.wait_for_url(
                "**/gis/**",
                timeout=30000,
            )

            print("Авторизація успішна.")

            # =================================================
            # КРОК 2. ВІДКРИТТЯ ПОТРІБНОГО ЗВІТУ
            # =================================================

            print("\n[3/9] Відкриваємо звіт...")

            page.goto(
                REPORT_URL,
                wait_until="domcontentloaded",
                timeout=60000,
            )

            page.wait_for_timeout(2500)

            if "control_data" not in page.url:
                raise RuntimeError(
                    "Не вдалося відкрити звіт "
                    "«Контроль за внесенням даних»."
                )

            # =================================================
            # КРОК 3. КІЛЬКІСТЬ ДІБ БЕЗ СПОЖИВАННЯ
            # =================================================

            print(
                f"\n[4/9] Встановлюємо кількість діб: "
                f"{DAYS_WITHOUT_CONSUMPTION}"
            )

            days_input = page.locator(
                '[data-field="days"] input'
            )

            days_input.fill(
                str(DAYS_WITHOUT_CONSUMPTION)
            )

            # =================================================
            # КРОК 4. ДАТИ ЗВІТУ
            # =================================================

            print("\n[5/9] Встановлюємо період...")

            page.locator(
                'input[name="date_from"]'
            ).fill(start_date)

            page.locator(
                'input[name="date_to"]'
            ).fill(end_date)

            # =================================================
            # КРОК 5. ГРУПУВАННЯ
            # =================================================

            print("\n[6/9] Встановлюємо групування...")

            select_custom_option(
                page,
                GROUPING_DROPDOWN_INDEX,
                "За галузями",
            )

            # =================================================
            # КРОК 6. ФОРМАТ ЗВІТУ
            # =================================================

            print("\n[7/9] Встановлюємо формат XLS...")

            select_custom_option(
                page,
                FORMAT_DROPDOWN_INDEX,
                "XLS",
            )

            print("\nУсі параметри заповнено.")
            print("Формуємо звіт...")

            # =================================================
            # КРОК 7. ФОРМУВАННЯ ТА ЗАВАНТАЖЕННЯ
            # =================================================

            with page.expect_download(
                timeout=120000,
            ) as download_info:

                page.get_by_role(
                    "button",
                    name="Сформувати",
                    exact=True,
                ).click()

            download = download_info.value

            # Перевірка помилки завантаження
            download_failure = download.failure()

            if download_failure:
                raise RuntimeError(
                    f"Помилка завантаження файлу: "
                    f"{download_failure}"
                )

            # =================================================
            # КРОК 8. ЗБЕРЕЖЕННЯ ФАЙЛУ
            # =================================================

            print("\n[8/9] Зберігаємо звіт...")

            suggested_name = download.suggested_filename

            if not suggested_name:
                current_date = datetime.now(
                    TIMEZONE
                ).date().isoformat()

                suggested_name = (
                    f"report_{current_date}.xls"
                )

            # Беремо тільки ім'я файлу, без можливих шляхів
            suggested_name = Path(
                suggested_name
            ).name

            file_path = DOWNLOAD_DIR / suggested_name

            # Не перезаписуємо файл, якщо такий уже існує
            if file_path.exists():

                timestamp = datetime.now(
                    TIMEZONE
                ).strftime("%H%M%S")

                file_path = file_path.with_name(
                    f"{file_path.stem}_{timestamp}{file_path.suffix}"
                )

            download.save_as(
                str(file_path)
            )

            # =================================================
            # КРОК 9. ПЕРЕВІРКА ФАЙЛУ
            # =================================================

            print("\n[9/9] Перевіряємо завантажений файл...")

            if not file_path.exists():
                raise FileNotFoundError(
                    "Файл не знайдено після завантаження."
                )

            if file_path.stat().st_size == 0:
                raise RuntimeError(
                    "Завантажений файл порожній."
                )

            if file_path.suffix.lower() not in (
                ".xls",
                ".xlsx",
            ):
                raise RuntimeError(
                    f"Неочікуваний формат файлу: "
                    f"{file_path.suffix}"
                )

            print("\n" + "=" * 55)
            print("ЗВІТ УСПІШНО СФОРМОВАНО!")
            print("=" * 55)

            print(f"Період: {start_date} — {end_date}")
            print(f"Файл: {file_path.resolve()}")
            print(
                f"Розмір: "
                f"{file_path.stat().st_size:,} байт"
            )

            return str(file_path.resolve())

        except PlaywrightTimeoutError as error:

            print("\nПеревищено час очікування GIS.")
            print("Поточна сторінка:", page.url)
            print("Помилка:", error)

            raise

        except Exception as error:

            print("\nПомилка під час формування звіту:")
            print(error)

            raise

        finally:

            browser.close()


# ============================================================
# 5. ОЧИЩЕННЯ СТАРИХ ЗВІТІВ
# ============================================================

def cleanup_old_reports(retention_days=7):
    """
    Видаляє звіти, старші за retention_days.

    Правила:
    - працює тільки з файлами report*.xls та report*.xlsx;
    - зберігає найновіший звіт незалежно від його віку;
    - інші звіти старші за retention_days видаляє;
    - інші файли у папці reports не чіпає.
    """

    if retention_days < 0:
        raise ValueError(
            "retention_days не може бути від'ємним."
        )

    DOWNLOAD_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    report_files = [
        file
        for file in DOWNLOAD_DIR.iterdir()
        if (
            file.is_file()
            and file.name.lower().startswith("report")
            and file.suffix.lower() in (".xls", ".xlsx")
        )
    ]

    if not report_files:
        print("Немає звітів для очищення.")
        return

    # Сортування за часом останньої зміни
    report_files.sort(
        key=lambda file: file.stat().st_mtime,
        reverse=True,
    )

    # Найновіший звіт завжди залишається
    newest_file = report_files[0]

    cutoff_time = (
        time.time()
        - retention_days * 24 * 60 * 60
    )

    deleted_count = 0
    freed_bytes = 0

    print("\nПочинаємо очищення старих звітів...")

    for file in report_files[1:]:

        try:
            file_mtime = file.stat().st_mtime

            if file_mtime < cutoff_time:

                file_size = file.stat().st_size

                file.unlink()

                deleted_count += 1
                freed_bytes += file_size

                print(f"Видалено: {file.name}")

        except FileNotFoundError:
            # Файл міг бути видалений іншим процесом
            continue

        except OSError as error:

            print(
                f"Не вдалося видалити "
                f"{file.name}: {error}"
            )

    print("\nОчищення завершено.")
    print(
        f"Збережено найновіший звіт: "
        f"{newest_file.name}"
    )
    print(f"Видалено файлів: {deleted_count}")
    print(
        f"Звільнено: "
        f"{freed_bytes / (1024 * 1024):.2f} MB"
    )


# ============================================================
# 6. РУЧНИЙ ЗАПУСК
# ============================================================

if __name__ == "__main__":
    generate_report()
