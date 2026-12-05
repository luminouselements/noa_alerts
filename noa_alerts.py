#!/usr/bin/python3
import os
import time
import logging
import atexit
import random
from datetime import datetime, timedelta

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None

try:
    import requests
except ImportError:  # pragma: no cover - dependency validation
    raise SystemExit("Missing dependency: requests")

try:
    import meshtastic
    import meshtastic.tcp_interface
except ImportError:  # pragma: no cover - optional runtime dependency
    meshtastic = None

try:
    from dotenv import load_dotenv, find_dotenv
except ImportError:  # pragma: no cover - optional dependency
    def load_dotenv(*args, **kwargs):
        return False

    def find_dotenv(*args, **kwargs):
        return ""

load_dotenv(find_dotenv())

# NOAA Configuration
NOAA_ZONE = ",".join(z.strip() for z in os.environ.get("NOAA_ZONE", "FLC057").split(",") if z.strip())

NOAA_URL = (
    f"https://api.weather.gov/alerts/active"
    f"?status=actual&zone={NOAA_ZONE}"
)

# Meshtastic Configuration
NODE_IP = os.environ.get(
    "MESHTASTIC_NODE_IP",
    "192.0.2.1"
)

CHANNEL_INDEX = int(
    os.environ.get("MESHTASTIC_CHANNEL", "2")
)

# Timing Configuration
STABILIZATION_TIME = int(
    os.environ.get("INTERFACE_STABILIZATION_DELAY", "3")
)

BUFFER_CLEAR_TIME = int(
    os.environ.get("RADIO_BUFFER_CLEAR_DELAY", "6")
)

# Alert Formatting
MAX_MESSAGE_LENGTH = int(
    os.environ.get("MAX_MESSAGE_LENGTH", "200")
)

# File Locations
CACHE_FILE = os.environ.get(
    "CACHE_FILE",
    "/scripts/logs/processed_alerts.txt"
)

MAX_CACHE_ENTRIES = int(
    os.environ.get("MAX_CACHE_ENTRIES", "500")
)

LOG_FILE = os.environ.get(
    "LOG_FILE",
    "/scripts/logs/noaa_alerts.log"
)

LOCK_FILE = os.environ.get(
    "LOCK_FILE",
    "/scripts/logs/noaa_alerts_lock.pid"
)

LOCK_EXPIRY_MINUTES = int(
    os.environ.get("LOCK_EXPIRY_MINUTES", "5")
)

# Global Meshtastic Hardware Mutex
GLOBAL_MUTEX_LOCK = os.environ.get(
    "GLOBAL_MUTEX_LOCK",
    "/tmp/meshtastic-node.lock"
)

os.makedirs(
    os.path.dirname(LOG_FILE),
    exist_ok=True
)

os.makedirs(
    os.path.dirname(CACHE_FILE),
    exist_ok=True
)

logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

global_mutex_handle = None


def acquire_lock():
    if os.path.exists(LOCK_FILE):
        try:
            lock_time_str = open(LOCK_FILE).read().strip()

            if lock_time_str:
                lock_time = datetime.fromtimestamp(
                    float(lock_time_str)
                )

                if (
                    datetime.now() - lock_time
                    < timedelta(minutes=LOCK_EXPIRY_MINUTES)
                ):
                    logging.warning(
                        "Local lock active. Aborting run."
                    )
                    return False

            os.remove(LOCK_FILE)

        except Exception as e:
            logging.error(
                f"Error checking lock file: {e}"
            )

    try:
        with open(LOCK_FILE, "w") as f:
            f.write(str(time.time()))

        return True

    except Exception as e:
        logging.error(
            f"Failed to create lock file: {e}"
        )
        return False


def release_lock():
    try:
        if os.path.exists(LOCK_FILE):
            os.remove(LOCK_FILE)

    except Exception as e:
        logging.error(
            f"Failed to release lock: {e}"
        )


def acquire_global_mutex():
    global global_mutex_handle

    if fcntl is None:
        logging.info("fcntl not available; skipping global mutex acquisition.")
        return True

    try:
        mutex_dir = os.path.dirname(GLOBAL_MUTEX_LOCK)

        if mutex_dir:
            os.makedirs(mutex_dir, exist_ok=True)

        if global_mutex_handle is not None:
            try:
                global_mutex_handle.close()
            except Exception:
                pass

        global_mutex_handle = open(
            GLOBAL_MUTEX_LOCK,
            "w"
        )

        fcntl.flock(
            global_mutex_handle,
            fcntl.LOCK_EX | fcntl.LOCK_NB
        )

        logging.info(
            f"Global mutex acquired: {GLOBAL_MUTEX_LOCK}"
        )
        return True

    except BlockingIOError:
        logging.warning(
            "Another Meshtastic process already owns the mutex."
        )
        if global_mutex_handle is not None:
            try:
                global_mutex_handle.close()
            except Exception:
                pass
            global_mutex_handle = None
        return False

    except Exception as e:
        logging.error(
            f"Failed to acquire mutex: {e}"
        )
        if global_mutex_handle is not None:
            try:
                global_mutex_handle.close()
            except Exception:
                pass
            global_mutex_handle = None
        return False


def release_global_mutex():
    global global_mutex_handle

    if fcntl is None:
        return

    try:
        if global_mutex_handle:
            fcntl.flock(
                global_mutex_handle,
                fcntl.LOCK_UN
            )

            global_mutex_handle.close()
            global_mutex_handle = None

            logging.info(
                f"Released mutex: {GLOBAL_MUTEX_LOCK}"
            )

    except Exception as e:
        logging.error(
            f"Failed to release mutex: {e}"
        )


def load_processed_alerts():
    if not os.path.exists(CACHE_FILE):
        return set()

    try:
        with open(CACHE_FILE, "r") as f:
            return set(
                line.strip()
                for line in f
                if line.strip()
            )

    except Exception as e:
        logging.error(
            f"Error parsing cache: {e}"
        )
        return set()


def save_processed_alert(alert_id):
    try:
        entries = []

        if os.path.exists(CACHE_FILE):
            with open(CACHE_FILE, "r") as f:
                entries = [
                    line.strip()
                    for line in f
                    if line.strip()
                ]

        entries.append(alert_id)
        entries = entries[-MAX_CACHE_ENTRIES:]

        with open(CACHE_FILE, "w") as f:
            for entry in entries:
                f.write(f"{entry}\n")

    except Exception as e:
        logging.error(
            f"Error updating cache: {e}"
        )

NOAA_RETRIES = int(
    os.environ.get("NOAA_RETRIES", "5")
)

NOAA_RETRY_DELAY = int(
    os.environ.get("NOAA_RETRY_DELAY", "2")
)

NOAA_MAX_RETRY_DELAY = int(
    os.environ.get("NOAA_MAX_RETRY_DELAY", "60")
)

NOAA_JITTER_PERCENT = float(
    os.environ.get("NOAA_JITTER_PERCENT", "0.25")
)


def fetch_noaa_alerts():
    headers = {
        "accept": "application/geo+json",
        "User-Agent": "MeshtasticAlertBot/1.1"
    }

    for attempt in range(1, NOAA_RETRIES + 1):
        try:
            response = requests.get(
                NOAA_URL,
                headers=headers,
                timeout=10
            )

            response.raise_for_status()

            logging.info(
                f"Successfully fetched NOAA alerts on attempt {attempt}"
            )
            return response.json()

        except Exception as e:
            logging.warning(
                f"NOAA fetch attempt {attempt}/{NOAA_RETRIES} failed: {e}"
            )

            if attempt < NOAA_RETRIES:
                base_delay = min(
                    NOAA_RETRY_DELAY * (2 ** (attempt - 1)),
                    NOAA_MAX_RETRY_DELAY
                )
                jitter = random.uniform(
                    -base_delay * NOAA_JITTER_PERCENT,
                    base_delay * NOAA_JITTER_PERCENT
                )
                delay = max(1, base_delay + jitter)
                time.sleep(delay)

    logging.error(
        "NOAA fetch failed after all retries."
    )
    return None


def parse_to_short_date(iso_str):
    if not iso_str:
        return "Active"

    try:
        dt = datetime.fromisoformat(
            iso_str.replace("Z", "+00:00")
        )

        return (
            f"{dt.strftime('%b')} "
            f"{dt.day} "
            f"{dt.strftime('%I:%M%p').lstrip('0').replace(':00','')}"
        )

    except Exception:
        return iso_str[:10]


def format_alert_message(properties):
    event = properties.get(
        "event",
        "Alert"
    )

    severity = properties.get(
        "severity",
        "Unknown"
    )

    area = properties.get(
        "areaDesc",
        "Unknown Area"
    )

    onset_str = properties.get(
        "onset",
        ""
    )

    ends_str = properties.get(
        "ends",
        properties.get("expires", "")
    )

    description = properties.get(
        "description",
        ""
    ).strip()

    sev_emoji = (
        "🚨"
        if severity in ["Extreme", "Severe"]
        else "⚠️"
    )

    short_area = area.split(";")[0].strip()
    if len(short_area) > 30:
        short_area = short_area[:27] + "..."

    prefix = (
        f"{sev_emoji} NOAA {event}\n"
        f"📍 {short_area}\n"
        f"📅 {parse_to_short_date(onset_str)} until {parse_to_short_date(ends_str)}\n"
        f"ⓘ "
    )

    suffix = ""
    desc_cleaned = " ".join(description.split())
    desc_cleaned = desc_cleaned.replace("* ", "").replace("**", "")

    if desc_cleaned.lower().startswith(event.lower()):
        desc_cleaned = desc_cleaned[len(event):].lstrip(" -:")

    if "WHAT..." in desc_cleaned:
        desc_cleaned = desc_cleaned[desc_cleaned.find("WHAT..."):]
    elif "IMPACTS..." in desc_cleaned:
        desc_cleaned = desc_cleaned[desc_cleaned.find("IMPACTS..."):]
    elif "ACTIONS..." in desc_cleaned:
        desc_cleaned = desc_cleaned[desc_cleaned.find("ACTIONS..."):]

    if not desc_cleaned:
        desc_cleaned = "No additional details provided."

    available = MAX_MESSAGE_LENGTH - len(prefix) - len(suffix)
    if len(desc_cleaned) > available:
        desc_cleaned = desc_cleaned[: max(0, available - 3)] + "..."

    full_message = f"{prefix}{desc_cleaned}{suffix}"
    return full_message[:MAX_MESSAGE_LENGTH]

def main():

    if not acquire_lock():
        return

    try:

        if not acquire_global_mutex():
            return

        if meshtastic is None:
            logging.error("Meshtastic library is not available; cannot broadcast alerts.")
            return

        atexit.register(release_lock)
        atexit.register(release_global_mutex)

        data = fetch_noaa_alerts()
        if not data:
            return
        if "features" not in data:
            return

        processed = load_processed_alerts()

        new_alerts = []

        for feature in data.get(
            "features",
            []
        ):

            alert_id = feature.get("id")
            props = feature.get("properties")

            if (
                alert_id
                and props
                and alert_id not in processed
            ):
                new_alerts.append(
                    (alert_id, props)
                )

        if not new_alerts:
            return

        interface = (
            meshtastic.tcp_interface.TCPInterface(
                hostname=NODE_IP
            )
        )

        try:

            time.sleep(STABILIZATION_TIME)

            for alert_id, props in new_alerts:

                msg = format_alert_message(
                    props
                )

                logging.info(
                    f"Broadcasting "
                    f"{alert_id}"
                )

                interface.sendText(
                    text=msg,
                    channelIndex=CHANNEL_INDEX
                )

                save_processed_alert(
                    alert_id
                )

                time.sleep(
                    BUFFER_CLEAR_TIME
                )

        finally:
            interface.close()

    except Exception as e:
        logging.error(
            f"Fatal error: {e}"
        )

    finally:
        release_global_mutex()
        release_lock()


if __name__ == "__main__":
    main()