from datetime import date
from unittest import TestCase
from listings import check_page, parse_listing

MONTH = (date(2026,11,1), date(2026,12,1))
PERMIT = "00000000-0000-4000-8000-000000000010"

def card(n, month="November"):
    return f'''<div class="flex-row">
    <h4 class="establishment-list-name"><a href="/tennessee/permit/?permitID={PERMIT}">Fictional Diner</a></h4>
    <div class="recent-establishment-inspection">Food Service Establishment Inspection | Routine</div>
    <div class="recent-estabishment-inspection-date">{month} {n}, 2026 | <strong>90</strong></div>
    <a class="view-inspections-button" href="/tennessee/inspection/?inspectionID=00000000-0000-4000-8000-{n:012}">View Inspection</a></div>'''

def panel(body):
    return f'<div class="section---establishment-list">{body}</div>'

class ListingTests(TestCase):
    def test_load_more(self):
        first = check_page(parse_listing(panel(card(10))), [], MONTH)
        second = check_page(parse_listing(panel(card(10)+card(3))), first, MONTH)
        self.assertEqual(len(second), 2)
        self.assertEqual(second[0].permit_id, PERMIT)
        self.assertEqual(second[1].date, date(2026,11,3))
        with self.assertRaises(ValueError):
            check_page(first, first, MONTH)
        with self.assertRaises(ValueError):
            check_page(parse_listing(panel(card(3)+card(10))), first, MONTH)

    def test_wrong_window_and_malformed_empty(self):
        self.assertEqual(parse_listing(panel("<h3>No results found</h3>")), [])
        with self.assertRaises(ValueError):
            parse_listing(panel("Loading..."))
        with self.assertRaises(ValueError):
            check_page(parse_listing(panel(card(12,"December"))), [], MONTH)
        self.assertEqual(len(parse_listing(panel(card(10)+card(10)))),1)
        with self.assertRaises(ValueError):
            parse_listing(panel(card(10)+card(10,"December")))
