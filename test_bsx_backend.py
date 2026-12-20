import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from bsx_backend import (
    BSXBackend, Transmission, WQ_BSX_CARD, WQ_BSX_MSG_CARD, WQ_BSX_MSG_NOAIR,
    WQ_BSX_MSG_NONE, WQ_BSX_MSG_THIS, WQ_BSX_NOLIST, WQ_BSXF_ON, WQ_BSXF_ONLINE,
    WQ_BSXF_ORIGINAL, WQ_BSXF_SPEED, WQ_BSXT_ONAIR, WQ_SC_OK, WQ_A_SC_LIST,
    WQ_SC_E_PNAME, WQ_SC_E_BNAME,
)
from test_virtual_wifi import FakeAccount, FakeCart
from virtual_wifi import (
    BSX_SCHED, BSX_SET, BSX_STATUS, HOST_ADDRESS, NETBLK_ADDRESS, NETBLK_SIZE,
    RALIST_ADDRESS, RALOOK_ADDRESS, RA_STATUS, SSID, WIFI_ADDRESS, _handle_bsx_load,
    run,
)

TRANSMISSIONS = {
    "now": 1700000000,
    "transmissions": [
        {"slug": "sat-main", "name": "Satellaview+", "default": True, "on_air": False,
         "block": None, "next_start": 1700003600,
         "soundlink": "/api/bsx/sat-main/soundlink", "window_tz": "America/New_York",
         "window_utc_offset": -300},
        {"slug": "sat-live", "name": "Live Test", "default": False, "on_air": True,
         "block": {"id": 9}, "next_start": None,
         "soundlink": "/api/bsx/sat-live/soundlink", "window_tz": "America/New_York",
         "window_utc_offset": -300},
    ],
    "message_code": "none_on_air",
    "message": "No transmission",
}

def _epoch(h, m=0):
    return int(datetime(2026, 12, 19, h, m).timestamp())


SCHEDULE = {
    "transmission": {"slug": "sat-main", "name": "Satellaview+"},
    "day": "2026-12-19",
    "schedule": {
        "folders": [
            {"name": "Broadcast Station", "files": [
                {"name": "Second", "start": "11:00", "end": "14:00",
                 "start_at": _epoch(11), "end_at": _epoch(14), "lci": 312},
                {"name": "First", "start": "08:00", "end": "11:00",
                 "start_at": _epoch(8), "end_at": _epoch(11), "lci": 311},
            ]},
        ],
    },
}


class BsxBackendTest(unittest.TestCase):
    def make_backend(self, enabled=True):
        return BSXBackend(enabled, Path(tempfile.mkdtemp()))

    def test_transmissions_and_selection(self):
        backend = self.make_backend()
        with patch("bsx_backend._get_json", return_value=TRANSMISSIONS):
            backend.refresh(force=True)
        self.assertEqual(backend.n_value(), 2)
        self.assertEqual(backend.selected_index(), 0)
        self.assertEqual(backend.flags_value() & WQ_BSXF_ON, WQ_BSXF_ON)
        self.assertEqual(backend.flags_value() & WQ_BSXF_SPEED, WQ_BSXF_SPEED)
        self.assertFalse(backend.flags_value() & WQ_BSXF_ONLINE)
        self.assertEqual(backend.message_value(), WQ_BSX_MSG_THIS)
        self.assertTrue(backend.set_source(1))
        self.assertEqual(backend.selected_index(), 1)
        self.assertTrue(backend.online)
        self.assertTrue(backend.flags_value() & WQ_BSXF_ONLINE)
        self.assertEqual(backend.message_value(), WQ_BSX_MSG_NONE)
        self.assertTrue(backend.set_source(WQ_BSX_CARD))
        self.assertEqual(backend.selected_index(), WQ_BSX_CARD)
        self.assertEqual(backend.message_value(), WQ_BSX_MSG_CARD)
        self.assertTrue(backend.set_speed(1))
        self.assertTrue(backend.flags_value() & WQ_BSXF_ORIGINAL)
        self.assertFalse(backend.set_keep(1))
        self.assertTrue(backend.set_keep(0))

    def test_nolist_and_noair_messages(self):
        backend = self.make_backend()
        self.assertEqual(backend.n_value(), WQ_BSX_NOLIST)
        response = {
            "now": 1,
            "transmissions": [{"slug": "a", "name": "A", "default": True,
                               "on_air": False, "block": None}],
            "message_code": "none_on_air",
            "message": "none",
        }
        with patch("bsx_backend._get_json", return_value=response):
            backend.refresh(force=True)
        self.assertEqual(backend.n_value(), 1)
        self.assertEqual(backend.message_value(), WQ_BSX_MSG_NOAIR)

    def test_schedule_parsing_and_page_data(self):
        backend = self.make_backend()
        with patch("bsx_backend._get_json", return_value=TRANSMISSIONS):
            backend.refresh(force=True)
        cache = backend._parse_schedule("sat-main", SCHEDULE)
        self.assertEqual(cache.day, "2026-12-19")
        self.assertEqual([e.program for e in cache.entries], ["First", "Second"])
        data = backend.schedule_payload_data(cache, 0, WQ_SC_OK)
        self.assertEqual(data["state"], WQ_SC_OK)
        self.assertEqual(data["total"], 2)
        self.assertEqual(data["day"], "2026-12-19")
        self.assertEqual(data["name"], "Satellaview+")
        self.assertEqual(data["page"], 0)
        self.assertEqual(len(data["entries"]), 2)
        first = data["entries"][0]
        self.assertEqual(first["flags"] & 0x80, 0)  # schedule bit 7 clear
        self.assertEqual(first["program"], "First")
        self.assertEqual(first["building"], "Broadcast Station")
        self.assertEqual(first["sh"], 0x08)
        self.assertEqual(first["sm"], 0x00)
        self.assertEqual(first["eh"], 0x11)
        self.assertEqual(first["em"], 0x00)

    def test_linktxt_texts(self):
        backend = self.make_backend()
        row, desc, fast, orig = backend.speed_texts(True)
        self.assertEqual(row.split(b"\x00", 1)[0], b"Download speed")
        self.assertEqual(fast.split(b"\x00", 1)[0], b"Fast")
        self.assertEqual(orig.split(b"\x00", 1)[0], b"Original")
        block = backend.linktxt_block(False)
        self.assertIn(b"Download speed  Fast", block)
        self.assertEqual(len(block), 192)


class BsxProtocolTest(unittest.TestCase):
    def make_backend(self):
        backend = BSXBackend(True, Path(tempfile.mkdtemp()))
        with patch("bsx_backend._get_json", return_value=TRANSMISSIONS):
            backend.refresh(force=True)
        backend.last_fetch = __import__("time").monotonic()
        return backend

    def run_request(self, cart, op, seq, payload, bsx):
        cart.add_menu_request(op, seq, payload)
        with patch("virtual_wifi.QUsbClient", return_value=cart):
            run("ws://127.0.0.1:23074", None, SSID, 0.5, cart.stop,
                log=Mock(), account=FakeAccount(False), bsx=bsx)

    def test_bsx_status_answer_list_and_host_flag(self):
        cart = FakeCart()
        backend = self.make_backend()
        # refresh + txt mark at block+2 / block+7
        payload = bytes((1, 0, 0, 0, 0, 0x4B))
        self.run_request(cart, BSX_STATUS, 50, payload, backend)
        wifi = [(a - WIFI_ADDRESS, d) for a, d in cart.writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        answers = [d for off, d in wifi if off == 165]
        self.assertTrue(answers)
        final = answers[-1]
        self.assertEqual(final[52], ord("B"))
        self.assertTrue(final[53] & WQ_BSXF_ON)
        self.assertTrue(final[54] >= 1)
        self.assertEqual(final[55], 2)
        self.assertEqual(final[56], 0)  # default transmission
        # Two list entries, first default, second on-air.
        self.assertEqual(final[88] & 0x02, 0x02)
        self.assertIn(b"Satellaview+", final[88:108])
        self.assertTrue(final[88 + 21] & WQ_BSXT_ONAIR)
        self.assertIn(b"Live Test", final[89 + 21:108 + 21])
        self.assertEqual(final[60], 0x4B)
        self.assertEqual(final[61:65], b"Fast")
        self.assertEqual(final[74:82], b"Original")
        statuses = [(d[0], d[1]) for off, d in wifi if off == 163]
        self.assertEqual(statuses[-1], (2, BSX_STATUS))
        # LINKTXT was written before the answer.
        linktxt = [d for a, d in cart.writes if a == 0xFF4580]
        self.assertEqual(len(linktxt), 1)
        self.assertIn(b"Download speed", linktxt[0])
        host = [d for a, d in cart.writes if a == HOST_ADDRESS]
        self.assertTrue(host)
        self.assertFalse(host[-1][3] & 0x40)  # default source is off-air

    def test_bsx_set_source_gen_check_and_speed(self):
        cart = FakeCart()
        backend = self.make_backend()
        gen = backend.gen
        # Choose on-air transmission index 1, matching generation.
        payload = bytes((0x01, 1, gen, 0, 0, 0x4B))
        self.run_request(cart, BSX_SET, 51, payload, backend)
        self.assertEqual(backend.selected_index(), 1)
        self.assertTrue(backend.online)
        wifi = [(a - WIFI_ADDRESS, d) for a, d in cart.writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        answers = [d for off, d in wifi if off == 165]
        self.assertEqual(answers[-1][52], ord("B"))
        self.assertTrue(answers[-1][53] & WQ_BSXF_ONLINE)
        host = [d for a, d in cart.writes if a == HOST_ADDRESS]
        self.assertTrue(any(d[3] & 0x40 for d in host))
        # Stale generation returns WIFI_ST_BSX_STALE (10) and keeps choice.
        cart2 = FakeCart()
        backend2 = self.make_backend()
        self.run_request(cart2, BSX_SET, 52, bytes((0x01, 1, (backend2.gen + 1) & 0xFF, 0, 0, 0x4B)), backend2)
        wifi2 = [(a - WIFI_ADDRESS, d) for a, d in cart2.writes
                 if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi2 if off == 163]
        self.assertEqual(statuses[-1], (10, BSX_SET))
        # Speed toggle: request what=0x80 and state byte at +6.
        cart3 = FakeCart()
        backend3 = self.make_backend()
        self.run_request(cart3, BSX_SET, 53, bytes((0x80, 0, 0, 0, 1, 0x4B)), backend3)
        self.assertTrue(backend3.original_speed)
        # Local copy cannot be enabled without SD backup -> FAIL and stays off.
        cart4 = FakeCart()
        backend4 = self.make_backend()
        self.run_request(cart4, BSX_SET, 54, bytes((0x02, 0, 0, 1, 0, 0x4B)), backend4)
        self.assertFalse(backend4.keep)
        wifi4 = [(a - WIFI_ADDRESS, d) for a, d in cart4.writes
                 if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses4 = [(d[0], d[1]) for off, d in wifi4 if off == 163]
        self.assertEqual(statuses4[-1], (3, BSX_SET))

    def test_bsx_sched_fetch_busy_then_ok_and_page(self):
        cart = FakeCart()
        backend = self.make_backend()
        def fake_get(url, timeout=8.0):
            if "/schedule" in url:
                return SCHEDULE
            return TRANSMISSIONS
        with patch("bsx_backend._get_json", side_effect=fake_get):
            # page 0, fetch=1 at block+2 / block+3
            self.run_request(cart, BSX_SCHED, 55, bytes((0, 1)), backend)
        wifi = [(a - WIFI_ADDRESS, d) for a, d in cart.writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi if off == 163]
        self.assertEqual(statuses[0], (1, BSX_SCHED))
        self.assertEqual(statuses[-1], (2, BSX_SCHED))
        answers = [d for off, d in wifi if off == 165]
        final = answers[-1]
        self.assertEqual(final[52], ord("S"))
        self.assertEqual(final[53], WQ_SC_OK)
        self.assertEqual(final[54], 2)
        self.assertEqual(final[55], 0)
        self.assertEqual(final[56:67], b"2026-12-19\x00")
        self.assertEqual(final[67:79], b"Satellaview+")
        base = WQ_A_SC_LIST
        self.assertEqual(final[base + 1], 0x08)
        self.assertEqual(final[base + 2], 0x00)
        self.assertEqual(final[base + 3], 0x11)
        self.assertEqual(final[base + 4], 0x00)
        self.assertEqual(final[base + WQ_SC_E_PNAME:base + WQ_SC_E_PNAME + 6], b"First\x00")
        self.assertEqual(final[base + WQ_SC_E_BNAME:base + WQ_SC_E_BNAME + 16],
                         b"Broadcast Stati\x00")
        # No fetch: answer immediately from cached copy.
        cart2 = FakeCart()
        self.run_request(cart2, BSX_SCHED, 56, bytes((0, 0)), backend)
        wifi2 = [(a - WIFI_ADDRESS, d) for a, d in cart2.writes
                 if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses2 = [(d[0], d[1]) for off, d in wifi2 if off == 163]
        self.assertEqual(statuses2, [(2, BSX_SCHED)])

    def test_bsx_load_writes_ack_last(self):
        cart = FakeCart()
        backend = self.make_backend()
        backend.set_source(1)  # on-air transmission
        net = bytearray(cart.net)
        net[448:451] = b"HS\x01"
        net[451] = 0x40
        _handle_bsx_load(cart, bytes(net), backend, 7, True, SSID, Mock())
        writes = cart.writes
        self.assertTrue(writes)
        self.assertEqual(writes[-1][0], HOST_ADDRESS)
        self.assertEqual(writes[-1][1][63], 7)
        self.assertTrue(writes[-1][1][3] & 0x40)


if __name__ == "__main__":
    unittest.main()
