import os
import sys
import time
import random
import json
import logging
import argparse
from logging.handlers import RotatingFileHandler
from dotenv import load_dotenv
from requests.exceptions import RequestException
import requests

# ===========================
# Configuration
# ===========================

load_dotenv()

GITHUB_USER = os.getenv('GITHUB_USER')
PERSONAL_GITHUB_TOKEN = os.getenv('PERSONAL_GITHUB_TOKEN')

# File paths
FOLLOWED_USERS_FILE = 'followers.txt'
STATE_FILE = 'state.json'

# Rate limiting settings
MAX_RETRIES = 5
RETRY_BACKOFF_FACTOR = 2
RATE_LIMIT_THRESHOLD = 100
DELAY_ON_RATE_LIMIT = 300

# Delay settings (seconds)
DELAY_BETWEEN_FETCH_AND_FOLLOW = 5
DELAY_BETWEEN_FOLLOWS = 10

# GitHub API
API_BASE_URL = 'https://api.github.com'
PER_PAGE = 100

# ===========================
# Logging Setup
# ===========================

def setup_logging():
    logger = logging.getLogger('GitHubFollowerBot')
    logger.setLevel(logging.DEBUG)
    logger.handlers = []
    
    # Single log file, no rotation (simpler)
    file_handler = logging.FileHandler('bot.log')
    file_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    logger.addHandler(file_handler)
    
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(logging.Formatter('%(asctime)s - %(levelname)s - %(message)s'))
    logger.addHandler(console_handler)
    
    return logger

logger = setup_logging()

# ===========================
# Utility Functions
# ===========================

def read_file(file_path):
    if not os.path.exists(file_path):
        return ''
    try:
        with open(file_path, 'r') as f:
            return f.read().strip()
    except Exception as e:
        logger.error(f"Error reading {file_path}: {e}")
        return ''

def write_file(file_path, content):
    try:
        with open(file_path, 'w') as f:
            f.write(content)
    except Exception as e:
        logger.error(f"Error writing {file_path}: {e}")

def append_to_file(file_path, content):
    try:
        with open(file_path, 'a') as f:
            f.write(f"{content}\n")
    except Exception as e:
        logger.error(f"Error appending to {file_path}: {e}")

def load_followed_users():
    if not os.path.exists(FOLLOWED_USERS_FILE):
        return set()
    try:
        with open(FOLLOWED_USERS_FILE, 'r') as f:
            return set(line.strip() for line in f if line.strip())
    except Exception as e:
        logger.error(f"Error loading followed users: {e}")
        return set()

def load_state():
    """Load state from JSON file."""
    if not os.path.exists(STATE_FILE):
        return {'last_checked': '', 'total_followed': 0}
    try:
        with open(STATE_FILE, 'r') as f:
            return json.load(f)
    except Exception as e:
        logger.error(f"Error loading state: {e}")
        return {'last_checked': '', 'total_followed': 0}

def save_state(last_checked, total_followed):
    """Save state to JSON file."""
    try:
        with open(STATE_FILE, 'w') as f:
            json.dump({'last_checked': last_checked, 'total_followed': total_followed}, f)
    except Exception as e:
        logger.error(f"Error saving state: {e}")

# ===========================
# GitHub API Functions
# ===========================

def get_headers():
    return {
        'User-Agent': 'GitHubFollowerBot/1.0',
        'Accept': 'application/vnd.github.v3+json',
        'Authorization': f'token {PERSONAL_GITHUB_TOKEN}'
    }

def handle_rate_limit(response):
    if response.status_code == 403:
        if 'rate limit' in response.text.lower() or 'abuse detection' in response.text.lower():
            reset_time = int(response.headers.get('X-RateLimit-Reset', time.time() + DELAY_ON_RATE_LIMIT))
            sleep_duration = max(reset_time - int(time.time()), DELAY_ON_RATE_LIMIT)
            logger.warning(f"Rate limit reached. Sleeping for {sleep_duration} seconds.")
            time.sleep(sleep_duration)
            return True
    elif response.status_code == 429:
        retry_after = int(response.headers.get('Retry-After', DELAY_ON_RATE_LIMIT))
        logger.warning(f"429 Too Many Requests. Sleeping for {retry_after} seconds.")
        time.sleep(retry_after)
        return True
    return False

def check_rate_limit():
    try:
        response = requests.get(f'{API_BASE_URL}/rate_limit', headers=get_headers())
        response.raise_for_status()
        rate_info = response.json()
        remaining = rate_info['resources']['core']['remaining']
        reset_time = rate_info['resources']['core']['reset']
        reset_formatted = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(reset_time))
        logger.info(f"Rate Limit - Remaining: {remaining}, Reset at: {reset_formatted}")
        return remaining, reset_time
    except RequestException as e:
        logger.error(f"Failed to check rate limit: {e}")
        return None, None

def fetch_followers(page=1):
    url = f'{API_BASE_URL}/users/{GITHUB_USER}/followers'
    params = {'page': page, 'per_page': PER_PAGE}
    
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = requests.get(url, headers=get_headers(), params=params)
            response.raise_for_status()
            return response.json()
        except requests.HTTPError as http_err:
            if handle_rate_limit(response):
                continue
            logger.error(f"HTTP error: {http_err}")
            return []
        except RequestException as e:
            logger.error(f"Request error: {e}")
            time.sleep((RETRY_BACKOFF_FACTOR ** attempt) + random.uniform(0, 1))
    return []

def follow_user(username):
    url = f'{API_BASE_URL}/user/following/{username}'
    
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            response = requests.put(url, headers=get_headers())
            if response.status_code == 204:
                logger.info(f"Successfully followed: {username}")
                return True
            elif response.status_code == 401:
                logger.error("Unauthorized. Check your token.")
                return False
            elif response.status_code == 403 and handle_rate_limit(response):
                continue
            elif response.status_code == 429:
                time.sleep(int(response.headers.get('Retry-After', DELAY_ON_RATE_LIMIT)))
                continue
            else:
                logger.warning(f"Failed to follow {username}. Status: {response.status_code}")
                return False
        except RequestException as e:
            logger.error(f"Error following {username}: {e}")
            time.sleep((RETRY_BACKOFF_FACTOR ** attempt) + random.uniform(0, 1))
    return False

def get_total_followers():
    try:
        response = requests.get(
            f'{API_BASE_URL}/users/{GITHUB_USER}/followers',
            headers=get_headers(),
            params={'per_page': 1, 'page': 1}
        )
        response.raise_for_status()
        
        if 'Link' in response.headers:
            for link in response.headers['Link'].split(','):
                if 'rel="last"' in link:
                    last_url = link.split(';')[0].strip('<> ')
                    return int(last_url.split('page=')[1].split('&')[0])
        return len(response.json())
    except requests.HTTPError as e:
        logger.error(f"HTTP error getting total followers: {e}")
        logger.error(f"Response: {response.text if 'response' in locals() else 'N/A'}")
        return 0
    except RequestException as e:
        logger.error(f"Failed to get total followers: {e}")
        return 0

# ===========================
# Bot Logic
# ===========================

def get_new_followers(last_checked, all_followers):
    if not last_checked:
        return all_followers
    try:
        index = all_followers.index(last_checked)
        return all_followers[:index]
    except ValueError:
        return all_followers

def process_followers(new_followers, followed_users, total_followed):
    for username in new_followers:
        if username in followed_users:
            logger.debug(f"Already followed: {username}. Skipping.")
            continue
        
        logger.info(f"Following: {username}")
        if follow_user(username):
            append_to_file(FOLLOWED_USERS_FILE, username)
            followed_users.add(username)
            total_followed += 1
            save_state(username, total_followed)
            logger.info(f"Counter updated: {total_followed}")
        else:
            logger.warning(f"Failed to follow: {username}")
        
        time.sleep(DELAY_BETWEEN_FOLLOWS + random.uniform(0, 5))
    
    return total_followed

def run_bot():
    if not GITHUB_USER or not PERSONAL_GITHUB_TOKEN:
        logger.error("Please set GITHUB_USER and PERSONAL_GITHUB_TOKEN environment variables.")
        return
    
    logger.info('=' * 50)
    logger.info('GitHub Follower Bot Started')
    logger.info('=' * 50)
    
    followed_users = load_followed_users()
    state = load_state()
    last_checked = state['last_checked']
    total_followed = state['total_followed']
    
    logger.info(f"Already followed: {len(followed_users)}")
    logger.info(f"Total followed so far: {total_followed}")
    if last_checked:
        logger.info(f"Resuming from: {last_checked}")
    
    # Check rate limit
    remaining, reset_time = check_rate_limit()
    if remaining is not None and remaining < RATE_LIMIT_THRESHOLD:
        sleep_duration = max(reset_time - int(time.time()), DELAY_ON_RATE_LIMIT)
        logger.warning(f"Low rate limit. Sleeping for {sleep_duration} seconds.")
        time.sleep(sleep_duration)
    
    # Fetch all followers
    logger.info("Fetching followers...")
    all_followers = []
    page = 1
    while True:
        followers = fetch_followers(page=page)
        if not followers:
            break
        all_followers.extend([f['login'] for f in followers])
        page += 1
        time.sleep(1)
    
    logger.info(f"Total followers fetched: {len(all_followers)}")
    
    new_followers = get_new_followers(last_checked, all_followers)
    logger.info(f"New followers to follow: {len(new_followers)}")
    
    if not new_followers:
        logger.info("No new followers. Exiting.")
        return
    
    time.sleep(DELAY_BETWEEN_FETCH_AND_FOLLOW)
    total_followed = process_followers(new_followers, followed_users, total_followed)
    
    logger.info('=' * 50)
    logger.info("Complete!")
    logger.info(f"Followed this session: {len(new_followers)}")
    logger.info(f"Total followed: {total_followed}")
    logger.info('=' * 50)

def show_stats():
    if not GITHUB_USER or not PERSONAL_GITHUB_TOKEN:
        logger.error("Please set GITHUB_USER and PERSONAL_GITHUB_TOKEN environment variables.")
        return
    
    total = get_total_followers()
    followed = len(load_followed_users())
    left = max(0, total - followed)
    remaining, _ = check_rate_limit()
    can_follow = min(left, remaining or 0)
    
    logger.info('=' * 50)
    logger.info('GitHub Follower Statistics')
    logger.info('=' * 50)
    logger.info(f"Total Followers:      {total}")
    logger.info(f"Already Followed:     {followed}")
    logger.info(f"Left to Follow:       {left}")
    logger.info(f"API Requests Left:    {remaining or 0}")
    logger.info(f"Can Follow Now:       {can_follow}")
    logger.info('=' * 50)

# ===========================
# Main Entry Point
# ===========================

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='GitHub Follower Bot')
    parser.add_argument('--stats', action='store_true', help='Show statistics only')
    args = parser.parse_args()
    
    try:
        if args.stats:
            show_stats()
        else:
            run_bot()
    except KeyboardInterrupt:
        logger.warning("Interrupted by user.")
    except Exception as e:
        logger.error(f"Error: {e}", exc_info=True)
