"""
Reddit Keyword Scraper Module.

Handles Edge browser instantiation under stealth configurations,
executes human-like browsing patterns (scrolling and thinking delays),
and scrapes post metadata (title, body, subreddit, URL) in anonymous mode.
"""

import time
import random
import logging
from urllib.parse import quote_plus

from selenium import webdriver
from selenium.webdriver.edge.options import Options as EdgeOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException

import config

logger = logging.getLogger("reddit_scraper")
logger.setLevel(logging.INFO)
if not logger.handlers:
    ch = logging.StreamHandler()
    ch.setLevel(logging.INFO)
    formatter = logging.Formatter('%(asctime)s [%(levelname)s] (reddit_scraper): %(message)s', datefmt='%Y-%m-%d %H:%M:%S')
    ch.setFormatter(formatter)
    logger.addHandler(ch)


class RedditScraper:
    """Manages the lifecycle and scraping operations of the Edge browser for Reddit."""

    def __init__(self, headless: bool = False):
        """Initializes the scraper configurations."""
        self.headless = headless
        self.driver = None

    def start(self):
        """Builds and starts the stealth Microsoft Edge WebDriver."""
        logger.info(f"Initializing Edge WebDriver (Headless={self.headless})...")
        options = EdgeOptions()
        if self.headless:
            options.add_argument("--headless=new")
        options.add_argument("--start-maximized")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)

        try:
            try:
                from selenium.webdriver.edge.service import Service as EdgeService
                from webdriver_manager.microsoft import EdgeChromiumDriverManager
                service = EdgeService(EdgeChromiumDriverManager().install())
                self.driver = webdriver.Edge(service=service, options=options)
            except Exception as mgr_err:
                logger.warning(f"webdriver-manager Edge auto-fetch failed ({mgr_err}), attempting direct Edge instantiation...")
                self.driver = webdriver.Edge(options=options)

            self.driver.execute_cdp_cmd(
                "Page.addScriptToEvaluateOnNewDocument",
                {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
            )
            logger.info("Edge WebDriver initialized successfully with stealth arguments.")
        except Exception as e:
            logger.error(f"Failed to start Edge WebDriver: {e}")
            raise

    def close(self):
        """Quits the browser session and releases driver resources."""
        if self.driver:
            logger.info("Closing browser session...")
            try:
                self.driver.quit()
            except Exception as e:
                logger.warning(f"Error while quitting driver: {e}")
            finally:
                self.driver = None

    def random_delay(self, min_sec: float = 1.0, max_sec: float = 3.0):
        """Sleeps for a random duration to simulate human thinking or action gaps."""
        sleep_time = random.uniform(min_sec, max_sec)
        time.sleep(sleep_time)

    def human_scroll(self, scroll_depth_percentage: float = 0.5):
        """
        Simulates human-like scrolling behavior by increments down to a target percentage.
        Features random step heights, scanning delays, and occasional reverse scroll rereading.
        """
        try:
            # Measure document height
            total_height = self.driver.execute_script("return document.body.scrollHeight")
            if not total_height or total_height <= 0:
                logger.warning("Empty document body height measured during scroll.")
                return
                
            target_height = int(total_height * scroll_depth_percentage)
            current_position = 0
            
            logger.info(f"Initiating human scroll to {scroll_depth_percentage * 100:.1f}% (target: {target_height}px / {total_height}px)")
            
            while current_position < target_height:
                # Small random step sizes (150px to 350px)
                step = random.randint(150, 350)
                current_position += step
                self.driver.execute_script(f"window.scrollTo(0, {current_position});")
                
                # Brief pause representing scanning/reading
                self.random_delay(0.2, 0.7)
                
                # Re-evaluate height in case content lazy loaded
                new_total_height = self.driver.execute_script("return document.body.scrollHeight")
                if new_total_height > total_height:
                    total_height = new_total_height
                    target_height = int(total_height * scroll_depth_percentage)
                    
            # 40% chance of small up-scroll to mimic reader rereading a sentence
            if random.random() > 0.6:
                scroll_up = random.randint(100, 250)
                self.driver.execute_script(f"window.scrollBy(0, -{scroll_up});")
                logger.info(f"Re-reading scroll back up by {scroll_up}px")
                self.random_delay(0.5, 1.5)
                
        except Exception as e:
            logger.warning(f"Error during human scroll simulation: {e}")

    def warmup_session(self):
        """Loads the homepage to warm up cookies and session storage before searching.
        Simulates human reading behavior on the homepage by scrolling down and back up.
        """
        logger.info("Accessing reddit.com homepage to warm up session...")
        try:
            self.driver.get("https://www.reddit.com")
            
            # Wait for random 2 to 6 seconds
            initial_wait = random.uniform(2.0, 6.0)
            logger.info(f"Waiting for {initial_wait:.2f} seconds on homepage...")
            time.sleep(initial_wait)
            
            # Scroll down 2-5 times
            down_steps = random.randint(2, 5)
            logger.info(f"Scrolling down homepage in {down_steps} steps to simulate reading...")
            for step in range(1, down_steps + 1):
                scroll_pixels = random.randint(300, 600)
                self.driver.execute_script(f"window.scrollBy(0, {scroll_pixels});")
                logger.info(f"  Step {step}/{down_steps}: Scrolled down {scroll_pixels}px")
                self.random_delay(1.5, 3.5)
                
            # Wait at the bottom briefly
            self.random_delay(1.0, 2.0)
            
            # Scroll back to top in the same manner
            up_steps = down_steps
            logger.info(f"Scrolling back to top in {up_steps} steps...")
            for step in range(1, up_steps + 1):
                scroll_pixels = random.randint(300, 600)
                self.driver.execute_script(f"window.scrollBy(0, -{scroll_pixels});")
                logger.info(f"  Step {step}/{up_steps}: Scrolled up {scroll_pixels}px")
                self.random_delay(1.0, 2.5)
                
            # Force absolute top to clean up state
            self.driver.execute_script("window.scrollTo(0, 0);")
            logger.info("Session warm-up and human scroll sequence complete.")
            self.random_delay(1.0, 2.5)
            
        except Exception as e:
            logger.warning(f"Failed to execute homepage warm up scroll: {e}")

    def search_keyword(self, keyword: str, limit: int = 5) -> list:
        """
        Searches Reddit for posts matching a keyword, filtered by the past month.
        Returns a list of post dictionaries containing title and URL.
        """
        query = quote_plus(keyword)
        url = f"https://www.reddit.com/search/?q={query}&type=posts&t=month"
        logger.info(f"Navigating to search page: {url}")
        
        try:
            self.driver.get(url)
            self.random_delay(3.0, 5.0)
            
            # Wait for search result links
            WebDriverWait(self.driver, 15).until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "a[href*='/comments/']"))
            )
        except TimeoutException:
            logger.warning(f"No results found or page load timeout for keyword: '{keyword}'")
            return []
        except Exception as e:
            logger.error(f"Error navigating search page: {e}")
            return []

        # Perform initial scroll to load posts
        scroll_percentage = random.uniform(0.3, 0.6)
        self.human_scroll(scroll_depth_percentage=scroll_percentage)
        self.random_delay(1.5, 3.0)

        # Extract links
        links_els = self.driver.find_elements(By.CSS_SELECTOR, "a[href*='/comments/']")
        seen_urls = set()
        posts = []

        for el in links_els:
            try:
                href = el.get_attribute("href")
                if not href or "/comments/" not in href:
                    continue
                    
                clean_url = href.split("?")[0]
                if clean_url in seen_urls:
                    continue

                title = el.text.strip()
                if not title:
                    # Fallback selectors for search card title text
                    try:
                        title = el.find_element(By.CSS_SELECTOR, "h3, span, faceplate-number").text.strip()
                    except NoSuchElementException:
                        continue

                if not title:
                    continue

                seen_urls.add(clean_url)
                posts.append({
                    "title": title,
                    "url": clean_url,
                    "subreddit": "",
                    "content": "",
                })
                if len(posts) >= limit:
                    break
            except Exception as e:
                logger.debug(f"Error parsing specific search element: {e}")
                continue

        logger.info(f"Extracted {len(posts)} unique post URLs for '{keyword}'.")
        return posts

    def extract_post_content(self) -> str:
        """Attempts multiple selectors to pull main body content of a Reddit post."""
        selectors = [
            "shreddit-post div[slot='text-body']",
            "div[data-testid='post-content']",
            "div.text-neutral-content-strong",
            "div.feed-card-text",
            ".usertext-body div.md",
        ]
        for selector in selectors:
            try:
                el = self.driver.find_element(By.CSS_SELECTOR, selector)
                text = el.text.strip()
                if text:
                    return text
            except NoSuchElementException:
                continue

        # Fallback: join paragraph text within shreddit-post
        try:
            shreddit_post = self.driver.find_element(By.TAG_NAME, "shreddit-post")
            paragraphs = shreddit_post.find_elements(By.TAG_NAME, "p")
            text = "\n".join([p.text.strip() for p in paragraphs if p.text.strip()])
            if text:
                return text
        except NoSuchElementException:
            pass

        return ""

    def fetch_post_content(self, post: dict):
        """
        Simulates opening the post URL in a new tab to preserve the search listings state,
        extracts the subreddit name and body text, and closes the tab.
        """
        search_window = self.driver.current_window_handle
        opened_via_chains = False
        
        try:
            # Try matching anchor element to trigger human-like Ctrl+Click
            url_path = post["url"].replace("https://www.reddit.com", "").replace("https://old.reddit.com", "")
            url_path = url_path.split("?")[0]
            
            element = self.driver.find_element(By.CSS_SELECTOR, f"a[href*='{url_path}']")
            self.driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
            self.random_delay(0.5, 1.5)
            
            # Ctrl+Click
            ActionChains(self.driver).key_down(Keys.CONTROL).click(element).key_up(Keys.CONTROL).perform()
            self.random_delay(1.5, 3.0)
            opened_via_chains = True
        except Exception as e:
            logger.debug(f"ActionChains Ctrl+Click failed ({e}), opening via script injection instead.")
            
        if not opened_via_chains or len(self.driver.window_handles) == 1:
            # Fallback
            self.driver.execute_script(f"window.open('{post['url']}', '_blank');")
            self.random_delay(2.0, 4.0)

        # Switch to new tab
        new_window = None
        for handle in self.driver.window_handles:
            if handle != search_window:
                new_window = handle
                
        if not new_window:
            logger.warning(f"Could not open new tab for post: {post['url']}. Skipping content fetch.")
            return

        self.driver.switch_to.window(new_window)

        try:
            # Wait for main shreddit-post component
            try:
                WebDriverWait(self.driver, 15).until(
                    EC.presence_of_element_located((By.TAG_NAME, "shreddit-post"))
                )
            except TimeoutException:
                logger.warning(f"Timeout waiting for shreddit-post component on page: {post['url']}")

            # Scroll and simulate reading
            self.human_scroll(scroll_depth_percentage=random.uniform(0.4, 0.7))
            self.random_delay(1.0, 2.5)

            # Retrieve subreddit and body content
            subreddit = ""
            try:
                shreddit_post = self.driver.find_element(By.TAG_NAME, "shreddit-post")
                subreddit = shreddit_post.get_attribute("subreddit-prefixed-name") or ""
            except NoSuchElementException:
                pass

            # Fallback for subreddit if shreddit-post doesn't supply it
            if not subreddit:
                try:
                    subreddit = self.driver.find_element(By.CSS_SELECTOR, "a[href*='/r/']").text.strip()
                except NoSuchElementException:
                    # Try parsing from URL
                    parts = post["url"].split("/")
                    if len(parts) > 4 and parts[3] == "r":
                        subreddit = f"r/{parts[4]}"
                    else:
                        subreddit = "r/unknown"

            post["subreddit"] = subreddit
            post["content"] = self.extract_post_content()
            logger.info(f"Successfully scraped content ({len(post['content'])} chars) from subreddit: {subreddit}")

        except Exception as e:
            logger.error(f"Error scraping post page: {e}")
            post["content"] = ""
        finally:
            # Always close the tab and return focus to search window
            if len(self.driver.window_handles) > 1:
                self.driver.close()
            self.driver.switch_to.window(search_window)
            self.random_delay(0.5, 1.5)
