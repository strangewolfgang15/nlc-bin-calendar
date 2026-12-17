import datetime as dt
import unittest
from generate import *

class CalendarTests(unittest.TestCase):
    def setUp(self):
        self.source = "".join(f"""<table><caption>{month} 2027</caption>
        <tbody><tr><td class="general-waste--food-and-garden">3</td>
        <td class="blue-lidded-recycling-bin">10</td>
        <td class="glass-metals-plastics-and-cartons">17</td>
        <td class="blue-lidded-recycling-bin--food-and-garden">24</td></tr></tbody></table>"""
        for month in list(MONTHS)[:6])
    def test_calendar(self):
        events = parse_calendar(self.source)
        self.assertEqual(len(events), 36)
        self.assertIn((dt.date(2027, 1, 3), BROWN), events)
        self.assertIn((dt.date(2027, 1, 3), "general-waste"), events)
    def test_suspension_and_reschedule(self):
        events = parse_calendar(self.source)
        notice = """<p>There will be no food/garden (brown bin) collections between
        Monday 1st February 2027 and Sunday 14th February 2027.</p>
        <h3>Collections due on 10th February 2027</h3><table>
        <tr><th>Bin type</th><th>Revised Collection Date</th></tr>
        <tr><td>Blue Bin (Paper &amp; Card)</td><td>11 February 2027</td></tr></table>"""
        adjusted = festive_adjustments(events, notice)
        self.assertNotIn((dt.date(2027, 1, 3), BROWN), adjusted)
        self.assertNotIn((dt.date(2027, 2, 3), BROWN), adjusted)
        self.assertIn((dt.date(2027, 2, 11), "blue-lidded-recycling-bin"), adjusted)
        self.assertNotIn((dt.date(2027, 2, 10), "blue-lidded-recycling-bin"), adjusted)
    def test_ics(self):
        day = dt.date(2027, 1, 17)
        raw = calendar_bytes({(day, "blue-lidded-recycling-bin")}, dt.datetime(2026,12,17,tzinfo=dt.timezone.utc))
        self.assertTrue(raw.startswith(b"BEGIN:VCALENDAR\r\n"))
        self.assertIn(b"DTSTART;VALUE=DATE:20270117\r\n", raw)
        self.assertIn(b"DTEND;VALUE=DATE:20270118\r\n", raw)
        self.assertTrue(all(len(line) <= 75 for line in raw.split(b"\r\n")))
        self.assertIn(b"TRIGGER:-PT6H", raw)
    def test_fail_closed(self):
        with self.assertRaises(ValueError):
            parse_calendar("<html>Unavailable</html>")
        with self.assertRaises(ValueError):
            property_calendar_url("https://example.com/bin-collection-dates/123/456")
        self.assertEqual(property_calendar_url(BASE + "/123/456"), BASE.replace("dates", "calendar")+"/123/456")

if __name__ == "__main__":
    unittest.main()
