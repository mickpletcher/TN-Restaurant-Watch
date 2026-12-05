"""Capture the Tennessee public listings through their visible controls.

Ordinary browser pagination; never use private endpoints or bypass challenges.
Saves bounded month captures for monthly.py. Review classification separately.
"""
import argparse
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit
from uuid import UUID

from listings import LISTING, check_page, parse_listing
from monthly import dates
from periods import CENTRAL, backfill_months, closed_months
from report import parse

PANEL = ".section---establishment-list"
LOAD = ".load-more-results-button"
CAPTCHA = "#captcha-overlay:visible, iframe[title*='challenge' i]:visible, #challenge-form:visible"
DAY = timedelta(days=1)

def format_range(first, last):
    return f'{first:%m/%d/%Y} to {last:%m/%d/%Y}'

def ready(page):
    page.wait_for_function(r"""([panel, button, challenge]) => {
          const visible = x => x && Boolean(x.getClientRects().length);
          if (document.querySelector(challenge.split(', ').map(s => s.replace(':visible','')).join(', ')) &&
              [...document.querySelectorAll('#captcha-overlay, iframe[title*="challenge" i], #challenge-form')].some(visible)) return true;
          const p = document.querySelector(panel), b = document.querySelector(button);
          return p && p.innerText.trim() && !/loading\.\.\./i.test(p.innerText)
            && (!visible(b) || !/^Loading/i.test(b.innerText.trim()));
        }""", arg=[PANEL, LOAD, CAPTCHA], timeout=25000)
    if page.locator(CAPTCHA).count():
        raise ValueError("The public portal requires human verification; no capture was completed.")

def search_response(response):
    url = urlsplit(response.url)
    payload = response.request.post_data or ""
    return (url.netloc == "inspections.myhealthdepartment.com" and url.path == "/" and
            response.request.method == "POST" and "searchInspections" in payload)

def trigger(page, action):
    with page.expect_response(search_response, timeout=25000) as info:
        action()
    if not info.value.ok:
        raise ValueError(f"Public listing request returned HTTP {info.value.status}")
    ready(page)

def capture_day(page, day, date_box, more, max_pages, settle_seconds):
    range_text = format_range(day, day)
    date_box.fill(range_text)
    trigger(page, lambda: date_box.press("Enter"))
    if date_box.input_value() not in {range_text, day.strftime("%m/%d/%Y")}:
        raise ValueError("Could not verify the selected inspection day")
    scope = (day, day + DAY)
    rows = check_page(parse_listing(page.content()), [], scope)
    if not rows and more.is_visible():
        raise ValueError("Portal advertised a continuation for an empty listing")
    for _ in range(max_pages):
        if not more.is_visible():
            return rows
        time.sleep(settle_seconds)
        trigger(page, more.click)
        rows = check_page(parse_listing(page.content()), rows, scope,
                          terminal=not more.is_visible())
    if more.is_visible():
        raise ValueError("Pagination reached configured safety limit")
    return rows

def run(args):
    from playwright.sync_api import sync_playwright

    policies = json.loads(args.permits.read_text(encoding="utf-8"))
    if not isinstance(policies, dict):
        raise ValueError("The permit file must map each reviewed UUID to a classification")
    policies = {str(UUID(k)): v for k,v in policies.items()}
    if set(policies.values()) - {"verified_restaurant","excluded","unverified"}:
        raise ValueError("Invalid permit classification")
    if args.from_month:
        first, _ = dates(args.from_month)
        last, _ = next(closed_months(count=1))
        stop = last.replace(day=28) + timedelta(days=4)
        windows = list(backfill_months(first, stop.replace(day=1)))
    elif args.month:
        windows = [dates(args.month)]
    else:
        windows = list(closed_months(count=2))
    if any(stop > datetime.now(CENTRAL).date().replace(day=1) for _, stop in windows):
        raise ValueError("Only completed months may be captured")
    if args.manifest.exists():
        raise ValueError("Use a new manifest destination for each capture")
    out = args.manifest.parent
    capture = out / (args.manifest.stem + "-html")
    capture.mkdir(parents=True, exist_ok=False)
    result = {"county": args.county, "windows": [], "restaurant_permits": dict(policies)}
    needs_review = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=not args.headed)
        context = browser.new_context(timezone_id="America/Chicago",locale="en-US")
        page, detail = context.new_page(), context.new_page()
        page.set_default_timeout(12000)
        detail.set_default_timeout(12000)
        # The portal's public landing page uses the no-trailing-slash URL.
        resp = page.goto(LISTING.rstrip("/"), wait_until="domcontentloaded",timeout=25000)
        if not resp or not resp.ok:
            status = f"HTTP {resp.status}" if resp is not None else "no response"
            raise ValueError(f"Could not load the official inspection listing ({status})")
        ready(page)
        choice = page.get_by_label("County",exact=True)
        trigger(page, lambda: choice.select_option(label=args.county))
        if choice.locator("option:checked").inner_text().strip() != args.county:
            raise ValueError("Could not verify the selected county")
        date_box = page.get_by_role("textbox",name="Date Range",exact=True)
        more = page.get_by_role("button",name="Load More Results",exact=True)
        for start, stop in windows:
            window = {"month":start.strftime("%Y-%m"),"complete":True,"records":[]}
            day = start
            while day < stop:
                time.sleep(args.pause)
                for row in capture_day(page,day,date_box,more,args.max_pages,args.pause):
                    if not row.inspection_type.startswith("Food Service Establishment Inspection |"):
                        continue
                    item = {"inspection_id":row.id,"permit_id":row.permit_id}
                    decision = policies.get(row.permit_id,"unverified")
                    if decision == "verified_restaurant":
                        time.sleep(args.pause)
                        reply = detail.goto(row.url,wait_until="domcontentloaded",timeout=25000)
                        if not reply or not reply.ok or detail.locator(CAPTCHA).count():
                            raise ValueError("A public detail report could not be fetched")
                        html = detail.content()
                        pid,iid,fields = parse(html)
                        if (pid,iid,fields["date"]) != (row.permit_id,row.id,day.isoformat()):
                            raise ValueError("Detail report did not match its listing")
                        target = capture / f"{row.id}.html"
                        target.write_text(html,encoding="utf-8")
                        item["html"] = str(target.relative_to(out))
                    elif decision == "unverified":
                        needs_review[row.permit_id] = row.name
                    window["records"].append(item)
                day += DAY
            result["windows"].append(window)
        browser.close()
    result["needs_review"] = needs_review
    temp = args.manifest.with_suffix(".tmp")
    temp.write_text(json.dumps(result,indent=2)+"\n",encoding="utf-8")
    temp.replace(args.manifest)

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest",required=True,type=Path)
    ap.add_argument("--permits",required=True,type=Path)
    ap.add_argument("--county",default="Davidson")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--month",help="A completed month, YYYY-MM. Default: last two completed months.")
    g.add_argument("--from-month",help="A verified historical lower bound, YYYY-MM; scan forward to last month.")
    ap.add_argument("--max-pages",type=int,default=12)
    ap.add_argument("--pause",type=float,default=1.0,help="Seconds between page/detail requests")
    ap.add_argument("--headed",action="store_true")
    a = ap.parse_args()
    if a.max_pages < 1 or a.pause < 0.5:
        ap.error("Use at least one page and at least a 0.5 second request pause")
    try:
        run(a)
    except Exception as err:
        print(f"Capture incomplete; no new verified manifest: {err}",file=sys.stderr)
        return 1
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
