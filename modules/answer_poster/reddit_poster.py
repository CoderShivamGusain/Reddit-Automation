import time
import random
import logging
import pickle
from pathlib import Path
from selenium import webdriver
from selenium.webdriver.chrome.options import Options as ChromeOptions
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException

import config

logger = logging.getLogger("modules.answer_poster")

class RedditPoster:
    """
    Automates posting answers to Reddit using Chrome WebDriver.
    Manages cookie loading/saving, manual login fallback, humanized reading patterns,
    and a visible-element shadow DOM typing engine isolated to the comment composer.
    """
    def __init__(self):
        logger.info("Initializing Reddit Chrome WebDriver...")
        options = ChromeOptions()
        # Headless must be False (user explicitly requested non-headless for manual login/monitoring)
        options.add_argument("--start-maximized")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-background-timer-throttling")
        options.add_argument("--disable-backgrounding-occluded-windows")
        options.add_argument("--disable-renderer-backgrounding")
        options.add_argument("--disable-features=CalculateNativeWinOcclusion")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)
        
        try:
            from selenium.webdriver.chrome.service import Service as ChromeService
            from webdriver_manager.chrome import ChromeDriverManager
            service = ChromeService(ChromeDriverManager().install())
            self.driver = webdriver.Chrome(service=service, options=options)
        except Exception as mgr_err:
            logger.warning(f"webdriver-manager Chrome auto-fetch failed ({mgr_err}), attempting direct Chrome instantiation...")
            self.driver = webdriver.Chrome(options=options)
        self.driver.execute_cdp_cmd(
            "Page.addScriptToEvaluateOnNewDocument",
            {"source": "Object.defineProperty(navigator, 'webdriver', {get: () => undefined})"},
        )
        self.driver.implicitly_wait(config.SELENIUM_IMPLICIT_WAIT)
        self.driver.set_page_load_timeout(config.SELENIUM_PAGE_LOAD_TIMEOUT)
        
        # Load session cookies if available
        self._load_session()

    def _load_session(self):
        """Loads saved cookies from file if present."""
        cookie_path = Path(config.REDDIT_COOKIES_FILE)
        self.driver.get("https://www.reddit.com")
        time.sleep(2)
        
        if cookie_path.exists():
            try:
                logger.info(f"Loading cookies from {config.REDDIT_COOKIES_FILE}...")
                with open(cookie_path, "rb") as f:
                    cookies = pickle.load(f)
                for cookie in cookies:
                    cookie.pop("sameSite", None)  # avoid occasional mismatch errors
                    try:
                        self.driver.add_cookie(cookie)
                    except Exception:
                        pass
                self.driver.refresh()
                logger.info("Verifying session cookies...")
                time.sleep(random.uniform(3.0, 5.0))
            except Exception as e:
                logger.warning(f"Failed to load cookies: {e}")

    def is_logged_in(self) -> bool:
        """Determines if the user session is logged in by looking for login buttons or profile menus."""
        # Check if Log In button is visible
        logout_indicators = [
            "//a[contains(@href, 'fp=')]",
            "//a[contains(@href, 'login')]",
            "//button[contains(text(), 'Log In')]",
            "//span[contains(text(), 'Log In')]",
            "//*[contains(@aria-label, 'Log In')]",
            "//a[contains(., 'Log In')]"
        ]
        for xpath in logout_indicators:
            try:
                el = self.driver.find_element(By.XPATH, xpath)
                if el.is_displayed():
                    logger.info("Found log-in button. User is logged out.")
                    return False
            except Exception:
                continue
                
        # Check login indicators (e.g. user menu or user profile name dropdown)
        login_indicators = [
            "//a[contains(@href, '/user/')]",
            "//shreddit-profile-menu",
            "//faceplate-dropdown-menu[contains(@id, 'user-menu')]"
        ]
        for xpath in login_indicators:
            try:
                el = self.driver.find_element(By.XPATH, xpath)
                if el.is_displayed():
                    logger.info("Found login profile element. User is logged in.")
                    return True
            except Exception:
                continue
                
        # Fallback settings page check
        try:
            self.driver.get("https://www.reddit.com/settings")
            time.sleep(3.0)
            if "login" in self.driver.current_url.lower():
                return False
            return True
        except Exception:
            pass
            
        return False

    def save_cookies(self):
        """Saves session cookies to path."""
        cookie_path = Path(config.REDDIT_COOKIES_FILE)
        cookie_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with open(cookie_path, "wb") as f:
                pickle.dump(self.driver.get_cookies(), f)
            logger.info(f"Cookies saved to {config.REDDIT_COOKIES_FILE}")
        except Exception as e:
            logger.error(f"Failed to save cookies: {e}")

    def execute_login_flow(self):
        """Launches manual login flow prompting the user to authenticate."""
        logger.info("Starting manual login flow...")
        self.driver.get("https://www.reddit.com/login")
        logger.info("Opening login tab. Please log in manually in the browser.")
        print("\n=======================================================")
        print("ACTION REQUIRED:")
        print("Please log in to Reddit in the browser window.")
        print("Once you are logged in and see your homepage, press [Enter] here.")
        print("=======================================================\n")
        input("Press Enter here to continue after logging in...")
        
        # Save cookies
        self.save_cookies()

    def human_read_scroll(self):
        """Scroll down to simulate human reading, then scroll back to top."""
        try:
            total_height = self.driver.execute_script("return document.body.scrollHeight")
            if not total_height or total_height <= 0:
                return
            
            # Scroll down in steps
            steps = random.randint(2, 4)
            current_position = 0
            for step in range(steps):
                increment = random.randint(250, 500)
                current_position += increment
                if current_position > total_height:
                    break
                self.driver.execute_script(f"window.scrollTo(0, {current_position});")
                time.sleep(random.uniform(1.0, 2.5))
                
            # Wait at bottom briefly
            time.sleep(random.uniform(1.5, 3.0))
            
            # Scroll back up to top
            self.driver.execute_script("window.scrollTo(0, 0);")
            time.sleep(random.uniform(1.0, 2.0))
        except Exception as e:
            logger.warning(f"Error during human scroll simulation: {e}")

    def find_element_shadow_safe(self, css_selector: str):
        """
        Finds an element by CSS selector, recursively traversing shadow DOM roots.
        """
        js_script = """
        function findInShadow(selector, root = document) {
            let el = root.querySelector(selector);
            if (el) return el;
            
            const all = root.querySelectorAll('*');
            for (let i = 0; i < all.length; i++) {
                const shadow = all[i].shadowRoot;
                if (shadow) {
                    el = findInShadow(selector, shadow);
                    if (el) return el;
                }
            }
            return null;
        }
        return findInShadow(arguments[0]);
        """
        try:
            element = self.driver.execute_script(js_script, css_selector)
            return element
        except Exception as e:
            logger.debug(f"Error in find_element_shadow_safe for '{css_selector}': {e}")
            return None

    def browse_reddit_feed(self, duration_seconds: float = None):
        """
        Navigates to Reddit home feed and performs active human browsing
        (scrolling, reading pauses, slight reverse scrolling) for duration_seconds.
        Default duration is randomly between 2 and 4 minutes (120 to 240 seconds).
        """
        if duration_seconds is None:
            min_dur = getattr(config, "FEED_BROWSE_MIN_DURATION_SEC", 120)
            max_dur = getattr(config, "FEED_BROWSE_MAX_DURATION_SEC", 240)
            duration_seconds = random.uniform(min_dur, max_dur)

        logger.info(f"Navigating to Reddit feed for active browsing simulation ({duration_seconds / 60:.1f} minutes)...")
        try:
            self.driver.get("https://www.reddit.com/")
            time.sleep(random.uniform(3.0, 5.0))

            start_time = time.time()
            current_y = 0

            while time.time() - start_time < duration_seconds:
                elapsed = time.time() - start_time
                remaining = duration_seconds - elapsed
                if remaining <= 0:
                    break

                action_roll = random.random()

                if action_roll < 0.65:
                    # Scroll down by a human step (150px to 450px)
                    step = random.randint(150, 450)
                    current_y += step
                    self.driver.execute_script(f"window.scrollTo(0, {current_y});")
                    pause = min(remaining, random.uniform(2.0, 5.0))
                    time.sleep(pause)

                elif action_roll < 0.85:
                    # Scroll up slightly (rereading or checking previous post, 100px to 250px)
                    if current_y > 200:
                        back_step = random.randint(100, 250)
                        current_y = max(0, current_y - back_step)
                        self.driver.execute_script(f"window.scrollTo(0, {current_y});")
                        pause = min(remaining, random.uniform(1.5, 3.5))
                        time.sleep(pause)

                else:
                    # Extended reading pause (4 to 8 seconds)
                    pause = min(remaining, random.uniform(4.0, 8.0))
                    time.sleep(pause)

            logger.info("Completed Reddit feed browsing simulation.")
        except Exception as e:
            logger.warning(f"Error during feed browsing simulation: {e}")

    def _custom_human_type(self, element, text: str):
        """
        Types text character-by-character using ActionChains directly.
        Simulates 30-45 WPM (character delay ~0.27s - 0.40s).
        Includes punctuation pauses, natural typing variance, and typo errors with backspace corrections.
        """
        typo_map = {
            'a': 's', 'b': 'n', 'c': 'x', 'd': 's', 'e': 'r', 'f': 'd', 'g': 'f',
            'h': 'g', 'i': 'o', 'j': 'h', 'k': 'j', 'l': 'k', 'm': 'n', 'n': 'b',
            'o': 'p', 'p': 'o', 'q': 'w', 'r': 'e', 's': 'a', 't': 'r', 'u': 'y',
            'v': 'c', 'w': 'q', 'x': 'z', 'y': 't', 'z': 'x', ' ': 'c'
        }
        
        # Ensure element focus is active and give it a buffer to initialize
        try:
            self.driver.execute_script("arguments[0].focus(); arguments[0].click();", element)
        except Exception:
            pass
        time.sleep(1.5)
        
        paragraphs = text.split('\n')
        total_chars = len(text)
        char_count = 0
        
        actions = ActionChains(self.driver)
        
        min_delay = getattr(config, 'TYPE_MIN_DELAY', 0.27)
        max_delay = getattr(config, 'TYPE_MAX_DELAY', 0.40)
        typo_chance = getattr(config, 'TYPO_CHANCE', 0.06)
        correction_delay = getattr(config, 'CORRECTION_DELAY', 0.35)
        
        for p_idx, paragraph in enumerate(paragraphs):
            if not paragraph.strip():
                actions.send_keys(Keys.ENTER).perform()
                time.sleep(random.uniform(0.8, 1.5))
                continue
                
            for char in paragraph:
                char_count += 1
                
                # Typo simulation
                if char.lower() in typo_map and random.random() < typo_chance:
                    typo_char = typo_map[char.lower()]
                    actions.send_keys(typo_char).perform()
                    time.sleep(random.uniform(0.18, 0.30))
                    
                    # Backspace typo correction
                    time.sleep(random.uniform(correction_delay, correction_delay * 1.4))
                    actions.send_keys(Keys.BACKSPACE).perform()
                    time.sleep(random.uniform(0.18, 0.30))
                    
                actions.send_keys(char).perform()
                
                # Base character delay targeting 30-45 WPM
                char_delay = random.uniform(min_delay, max_delay)
                
                # Extra pause after punctuation marks or spaces to mimic human phrasing
                if char in ['.', ',', '?', '!', ';']:
                    char_delay += random.uniform(0.20, 0.45)
                elif char == ' ':
                    char_delay += random.uniform(0.08, 0.20)
                
                # Log progress
                if char_count % 30 == 0 or char_count == total_chars:
                    logger.info(f"  Typing progress: {char_count}/{total_chars} characters...")
                    
                time.sleep(char_delay)
                
            if p_idx < len(paragraphs) - 1:
                actions.send_keys(Keys.ENTER).perform()
                time.sleep(random.uniform(2.0, 4.0))

    def ensure_page_loaded(self, post_url: str):
        """
        Verifies that Chrome has rendered the page properly and hasn't stalled on a blank white screen.
        If blank white page is detected, refreshes or re-navigates to restore the page cleanly.
        """
        for attempt in range(2):
            try:
                body_text = self.driver.execute_script("return (document.body ? document.body.innerText.trim() : '');")
                if len(body_text) > 50:
                    return True
                logger.warning(f"Detected blank white screen / unrendered page (attempt {attempt+1}/2). Reloading post URL...")
                self.driver.get(post_url)
                time.sleep(random.uniform(4.0, 6.0))
            except Exception as e:
                logger.warning(f"Error checking page health: {e}. Reloading post URL...")
                try:
                    self.driver.get(post_url)
                    time.sleep(4.0)
                except Exception:
                    pass
        return False

    def _composer_element(self, mode, reference=None):
        script = Path(__file__).with_name("composer_locator.js").read_text(encoding="utf-8")
        return self.driver.execute_script(script, mode, reference)

    def _click_composer_control(self, element):
        """Use WebDriver pointer input; a script click is not proof of opening."""
        self.driver.execute_script(
            "arguments[0].scrollIntoView({block: 'center', behavior: 'instant'});", element)
        ActionChains(self.driver).move_to_element(element).click().perform()

    def _prepare_comment_editor(self):
        """Try automatic activation on every post, then retain manual recovery."""
        logger.info("Opening comment composer with bounded automatic lookup...")
        deadline = time.monotonic() + 15
        attempted = set()
        while time.monotonic() < deadline:
            try:
                editor = self._composer_element("editor")
                if editor:
                    return editor
                for mode in ("trigger", "action"):
                    control = self._composer_element(mode)
                    if control and (mode, control.id) not in attempted:
                        attempted.add((mode, control.id))
                        self._click_composer_control(control)
                        logger.info("Clicked composer %s; waiting for editable field.", mode)
                        break
            except Exception as exc:
                logger.debug("Composer lookup/click failed (%s).", type(exc).__name__)
            time.sleep(.4)
        logger.warning("No verified comment editor after 15 seconds; manual assist required.")
        print("Click inside this post's comment box in Chrome, then press ENTER here.")
        input(">>> Press ENTER after focusing the comment editor: ")
        editor = self._composer_element("editor")
        if not editor:
            raise RuntimeError("No unambiguous editable comment field found; nothing was typed or submitted.")
        return editor

    def post_comment(self, post_url: str, comment_text: str) -> str:
        """
        Navigates to post_url, scrolls down and up, locates the comment box,
        types the comment like a human, clicks Comment, and extracts the comment permalink.
        """
        logger.info(f"Navigating to Reddit Post: {post_url}")
        self.driver.get(post_url)
        time.sleep(random.uniform(4.0, 7.0))
        
        # Verify page rendered properly (auto-recovers from white screen stalls)
        self.ensure_page_loaded(post_url)
        
        # 1. Verify user is logged in
        if not self.is_logged_in():
            logger.info("Session expired or user is logged out. Triggering login flow...")
            self.execute_login_flow()
            self.driver.get(post_url)
            time.sleep(random.uniform(4.0, 6.0))
            self.ensure_page_loaded(post_url)
            
        # 2. Human scroll warmup (scroll down and back to top)
        logger.info("Simulating human reading pattern (scrolling down and back up)...")
        self.human_read_scroll()
        
        # Locate anew after navigation; no WebElement from a previous page is reused.
        editor = self._prepare_comment_editor()
        self._click_composer_control(editor)
        focused = self.driver.execute_script("""
            let active = document.activeElement;
            while (active && active.shadowRoot && active.shadowRoot.activeElement)
                active = active.shadowRoot.activeElement;
            return active === arguments[0] || arguments[0].contains(active);
        """, editor)
        if not focused:
            raise RuntimeError("Comment editor did not receive focus; nothing was typed.")
        time.sleep(random.uniform(1.5, 2.5))
        logger.info("Typing comment...")
        self._custom_human_type(editor, comment_text)
        time.sleep(random.uniform(1.0, 2.0))
        
        # 6. Click visible comment button (traversing shadow roots inside composer only)
        logger.info("Locating comment submit button...")
        comment_button = None
        
        try:
            comment_button = WebDriverWait(self.driver, 8, poll_frequency=.4).until(
                lambda driver: self._composer_element("submit", editor))
        except TimeoutException:
            pass

        if not comment_button:
            raise RuntimeError("Could not find Comment submit button.")
            
        logger.info("Submitting comment...")
        try:
            comment_button.click()
        except Exception:
            self.driver.execute_script("arguments[0].click();", comment_button)
        time.sleep(random.uniform(5.0, 8.0))
        
        # 7. Extract permalink
        snippet = comment_text.strip()[:40].replace('"', '\\"')
        comment_xpath = f"//*[contains(text(), \"{snippet}\")]"
        elements = self.driver.find_elements(By.XPATH, comment_xpath)
        
        for el in elements:
            parent = el
            for _ in range(8):
                try:
                    parent = parent.find_element(By.XPATH, "..")
                    if parent.tag_name == "shreddit-comment":
                        permalink = parent.get_attribute("permalink")
                        if permalink:
                            full_url = "https://www.reddit.com" + permalink
                            logger.info(f"Comment posted successfully! Extracted URL: {full_url}")
                            return full_url
                    time_links = parent.find_elements(By.CSS_SELECTOR, "a[href*='/comments/']")
                    for tl in time_links:
                        href = tl.get_attribute("href")
                        if href and "/comments/" in href:
                            parts = href.split("/comments/")[-1].split("/")
                            if len(parts) >= 4:
                                full_url = href.split("?")[0]
                                logger.info(f"Comment posted successfully! Extracted URL: {full_url}")
                                return full_url
                except Exception:
                    break
                    
        logger.warning("Could not extract exact comment permalink. Using post URL as fallback.")
        return post_url

    def close(self):
        """Quits the webdriver."""
        if self.driver:
            logger.info("Quitting Chrome browser session...")
            try:
                self.driver.quit()
            except Exception as e:
                logger.warning(f"Error quitting Chrome browser: {e}")
            finally:
                self.driver = None
