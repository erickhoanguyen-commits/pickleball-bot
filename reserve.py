import os
import sys
import time
import smtplib
import logging
from datetime import datetime, timedelta
from email.mime.text import MIMEText

import pytz
from playwright.sync_api import sync_playwright

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

PACIFIC = pytz.timezone('America/Los_Angeles')
LOGIN_URL = 'https://rmc2020.reservemycourt.com'
TARGET_LOCATION = 'Westview'
TARGET_TIME = '7:30'

RMC_USERNAME = os.environ['RMC_USERNAME']
RMC_PASSWORD = os.environ['RMC_PASSWORD']
GMAIL_ADDRESS = os.environ['GMAIL_ADDRESS']
GMAIL_APP_PASSWORD = os.environ['GMAIL_APP_PASSWORD']
NOTIFY_PHONE_EMAIL = os.environ['NOTIFY_PHONE_EMAIL']


def send_notification(subject, body):
    try:
        msg = MIMEText(body)
        msg['Subject'] = subject
        msg['From'] = GMAIL_ADDRESS
        msg['To'] = NOTIFY_PHONE_EMAIL
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
            server.send_message(msg)
        logger.info(f'Notification sent: {subject}')
    except Exception as e:
        logger.error(f'Failed to send notification: {e}')


def wait_until_booking_opens():
    now = datetime.now(PACIFIC)
    target = now.replace(hour=7, minute=0, second=0, microsecond=0)
    diff = (target - now).total_seconds()

    if diff > 600:
        logger.info(f'Too early ({diff:.0f}s before 7 AM Pacific). Wrong schedule fired — exiting.')
        sys.exit(0)

    if diff > 2:
        logger.info(f'Waiting {diff:.1f} seconds until 7:00 AM Pacific...')
        time.sleep(diff - 2)

    while datetime.now(PACIFIC) < target:
        time.sleep(0.05)

    logger.info('7:00 AM Pacific reached — starting reservation now.')


def make_reservation():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        try:
            logger.info('Navigating to login page...')
            page.goto(LOGIN_URL, wait_until='networkidle', timeout=30000)
            page.screenshot(path='01_login.png')

            page.fill('input[type="email"], input[name="email"], input[placeholder*="email" i]', RMC_USERNAME)
            page.fill('input[type="password"]', RMC_PASSWORD)
            page.click('button[type="submit"], input[type="submit"], button:has-text("Log"), button:has-text("Sign")')
            page.wait_for_load_state('networkidle', timeout=20000)
            page.screenshot(path='02_after_login.png')
            logger.info(f'After login URL: {page.url}')

            logger.info('Looking for Westview Neighborhood...')
            page.screenshot(path='03_home.png')

            westview = page.locator(
                f'a:has-text("{TARGET_LOCATION}"), '
                f'button:has-text("{TARGET_LOCATION}"), '
                f'[class*="community"]:has-text("{TARGET_LOCATION}"), '
                f'[class*="location"]:has-text("{TARGET_LOCATION}")'
            )

            if westview.count() > 0:
                westview.first.click()
            else:
                page.get_by_text(TARGET_LOCATION, exact=False).first.click()

            page.wait_for_load_state('networkidle', timeout=20000)
            page.screenshot(path='04_westview.png')
            logger.info(f'Westview URL: {page.url}')

            target_date = datetime.now(PACIFIC) + timedelta(days=7)
            logger.info(f'Target date: {target_date.strftime("%A %B %d, %Y")}')
            page.screenshot(path='05_calendar.png')

            date_texts = [
                target_date.strftime('%-m/%-d/%Y'),
                target_date.strftime('%m/%d/%Y'),
                target_date.strftime('%B %-d, %Y'),
                target_date.strftime('%-d'),
            ]

            for fmt in date_texts:
                try:
                    page.get_by_text(fmt, exact=True).first.click(timeout=3000)
                    logger.info(f'Clicked date: {fmt}')
                    break
                except Exception:
                    continue

            page.wait_for_load_state('networkidle', timeout=10000)
            page.screenshot(path='06_date_selected.png')

            logger.info('Looking for 7:30 PM slot...')
            slot_selectors = [
                'text="7:30 PM"',
                'text="7:30pm"',
                'text="7:30"',
                'button:has-text("7:30")',
                '[class*="slot"]:has-text("7:30")',
                '[class*="time"]:has-text("7:30")',
                'td:has-text("7:30")',
            ]

            clicked = False
            for sel in slot_selectors:
                try:
                    page.locator(sel).first.click(timeout=3000)
                    clicked = True
                    logger.info(f'Clicked slot with: {sel}')
                    break
                except Exception:
                    continue

            if not clicked:
                raise Exception('Could not find the 7:30 PM time slot on the page.')

            page.wait_for_load_state('networkidle', timeout=10000)
            page.screenshot(path='07_slot_selected.png')

            confirm_selectors = [
                'button:has-text("Reserve")',
                'button:has-text("Confirm")',
                'button:has-text("Book")',
                'button:has-text("Submit")',
                'input[type="submit"]',
            ]

            for sel in confirm_selectors:
                try:
                    page.locator(sel).first.click(timeout=3000)
                    logger.info(f'Confirmed with: {sel}')
                    break
                except Exception:
                    continue

            page.wait_for_load_state('networkidle', timeout=20000)
            page.screenshot(path='08_result.png')

            content = page.content().lower()
            date_str = target_date.strftime('%m/%d')
            if any(w in content for w in ['confirmed', 'success', 'booked', 'thank you']):
                logger.info('Reservation confirmed!')
                send_notification(
                    'Court Booked!',
                    f'Westview Sun {date_str} 7:30-10PM reserved!'
                )
            else:
                logger.warning('Could not confirm booking from page content.')
                send_notification(
                    'Pickleball Bot - Please Check',
                    f'Bot ran for {date_str} but could not confirm booking. Check reservemycourt.com'
                )

        except Exception as e:
            logger.error(f'Reservation failed: {e}')
            try:
                page.screenshot(path='error.png')
            except Exception:
                pass
            send_notification(
                'Pickleball Bot FAILED',
                f'Error on {datetime.now(PACIFIC).strftime("%m/%d")}: {str(e)[:100]}. Book manually!'
            )
            raise
        finally:
            browser.close()


if __name__ == '__main__':
    logger.info('Pickleball reservation bot starting...')
    wait_until_booking_opens()
    make_reservation()
