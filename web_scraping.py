# opentable_stealth_scrape.py
import time
import random
import csv
from datetime import datetime
from selenium import webdriver
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager
from selenium_stealth import stealth
import pandas as pd

# -----------------------------
# User config
# -----------------------------
CITY_URL = "https://www.opentable.com/new-york-restaurant-listings"  # change to target city
OUTPUT_CSV = "opentable_restaurants_stealth.csv"
MAX_SCROLLS = 6
WAIT_TIMEOUT = 20  # seconds to wait for elements
# -----------------------------

def random_sleep(a=0.8, b=2.0):
    """Small randomized sleep to emulate human-like delays."""
    time.sleep(random.uniform(a, b))

def build_driver(headless=True):
    chrome_options = Options()

    # headless mode: use new headless implementation if you want headless
    if headless:
        chrome_options.add_argument("--headless=new")
    # Common stealth-ish options
    chrome_options.add_argument("--no-sandbox")
    chrome_options.add_argument("--disable-dev-shm-usage")
    chrome_options.add_argument("--disable-gpu")
    chrome_options.add_argument("--disable-blink-features=AutomationControlled")
    chrome_options.add_argument("--disable-infobars")
    chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
    chrome_options.add_experimental_option('useAutomationExtension', False)
    chrome_options.add_argument("--window-size=1920,1080")

    # optional: set a realistic user agent
    user_agent = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/141.0.0.0 Safari/537.36")
    chrome_options.add_argument(f"--user-agent={user_agent}")

    # Use webdriver-manager to auto-download matching chromedriver
    service = Service(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=chrome_options)

    # selenium-stealth: tweak many browser attributes
    stealth(driver,
            languages=["en-US", "en"],
            vendor="Google Inc.",
            platform="MacIntel",
            webgl_vendor="Intel Inc.",
            renderer="Intel Iris OpenGL Engine",
            fix_hairline=True,
            run_on_insecure_origins=False,
            # optionally set other flags if needed
            )

    # Extra: override navigator.webdriver (should be handled by selenium-stealth)
    driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
        "source": """
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            window.navigator.chrome = { runtime: {} };
            Object.defineProperty(navigator, 'plugins', { get: () => [1,2,3,4,5] });
            Object.defineProperty(navigator, 'languages', { get: () => ['en-US','en'] });
        """
    })

    return driver

def accept_cookies_if_present(driver):
    """Try to click a cookies/consent popup if present."""
    try:
        # These selectors are generic — adapt if site has specific cookie button
        btn = WebDriverWait(driver, 3).until(
            EC.element_to_be_clickable((By.XPATH, "//button[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'accept') or contains(., 'Accept')]"))
        )
        btn.click()
        random_sleep(0.7, 1.2)
    except Exception:
        pass  # no cookie dialog found quickly

def scroll_to_load(driver, times=6):
    """Scroll the page multiple times to trigger lazy loading."""
    last_height = driver.execute_script("return document.body.scrollHeight")
    for i in range(times):
        driver.execute_script("window.scrollTo(0, document.body.scrollHeight);")
        random_sleep(1.0, 2.2)
        # small extra scroll up/down to emulate user
        driver.execute_script("window.scrollBy(0, -200);")
        random_sleep(0.3, 0.9)
        driver.execute_script("window.scrollBy(0, 200);")
        new_height = driver.execute_script("return document.body.scrollHeight")
        if new_height == last_height:
            break
        last_height = new_height

def extract_restaurants(driver):
    """Extract restaurant info from the loaded page DOM."""
    # Wait for restaurant card root element (tune selector if site changes)
    try:
        WebDriverWait(driver, WAIT_TIMEOUT).until(
            EC.presence_of_all_elements_located((By.CSS_SELECTOR, "[data-test='restaurant-card']"))
        )
        cards = driver.find_elements(By.CSS_SELECTOR, "[data-test='restaurant-card']")
    except Exception:
        # fallback: wait for any name class we observed earlier
        try:
            WebDriverWait(driver, WAIT_TIMEOUT).until(
                EC.presence_of_all_elements_located((By.CLASS_NAME, "rest-row-name-text"))
            )
            cards = driver.find_elements(By.CLASS_NAME, "rest-row-info")
        except Exception:
            cards = []

    rows = []
    for card in cards:
        try:
            # multiple fallback selectors — websites evolve, so we try several
            name = ""
            try:
                name = card.find_element(By.CSS_SELECTOR, ".rest-row-name-text").text.strip()
            except:
                try:
                    name = card.find_element(By.CSS_SELECTOR, "[data-test='restaurant-card-name']").text.strip()
                except:
                    # try generic
                    name = card.text.split("\n")[0].strip()

            price = ""
            try:
                price = card.find_element(By.CSS_SELECTOR, ".rest-row-pricing i").text.strip()
            except:
                try:
                    price = card.find_element(By.CSS_SELECTOR, ".price").text.strip()
                except:
                    price = ""

            rating = ""
            try:
                rating = card.find_element(By.CSS_SELECTOR, ".star-rating-score").text.strip()
            except:
                # sometimes rating is in aria-label of star icon
                try:
                    rating = card.find_element(By.CSS_SELECTOR, "[aria-label*='star']").get_attribute("aria-label")
                except:
                    rating = ""

            neighborhood = ""
            try:
                neighborhood = card.find_element(By.CSS_SELECTOR, ".rest-row-meta--location").text.strip()
            except:
                neighborhood = ""

            rows.append({
                "Name": name,
                "Price": price,
                "Rating": rating,
                "Neighborhood": neighborhood,
                "Timestamp": datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")
            })
        except Exception as e:
            # skip card on error but continue
            print("card parse error:", e)
            continue

    return rows

def save_rows(rows, csv_path):
    df = pd.DataFrame(rows)
    # append to CSV or create if not exists
    try:
        # if exists, append; else create file
        with open(csv_path, "a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if f.tell() == 0:
                # write header
                writer.writerow(df.columns.tolist())
            for _, r in df.iterrows():
                writer.writerow(r.tolist())
    except Exception as e:
        print("Failed to save CSV:", e)

def main():
    driver = build_driver(headless=True)
    try:
        driver.get(CITY_URL)
        accept_cookies_if_present(driver)

        # Wait short time for JS to start requests
        random_sleep(1.2, 2.5)

        # Scroll to trigger lazy-load (and do small randomized sleeps)
        scroll_to_load(driver, times=MAX_SCROLLS)

        # Extra wait for XHR population
        WebDriverWait(driver, WAIT_TIMEOUT).until(
            EC.presence_of_all_elements_located((By.CSS_SELECTOR, "[data-test='restaurant-card'], .rest-row-name-text"))
        )

        # small random pause
        random_sleep(0.8, 1.8)

        rows = extract_restaurants(driver)
        if rows:
            print(f"Found {len(rows)} restaurants — saving to {OUTPUT_CSV}")
            save_rows(rows, OUTPUT_CSV)
        else:
            print("No restaurants found — consider increasing WAIT_TIMEOUT, scroll count, or using the API endpoint.")
    except Exception as e:
        print("Top-level error:", e)
    finally:
        driver.quit()

if __name__ == "__main__":
    main()
