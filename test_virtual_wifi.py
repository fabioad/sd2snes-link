import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import test_linkprobe
from ra_backend import Achievement, GameData, RAAccount
from virtual_wifi import (
    LROOM_ADDRESS,
    CONNECT, FORGET, FW_INSTALL, FW_STATUS, GIFILE_ADDRESS, HOST_ADDRESS,
    HOST_VERSION, NETBLK_ADDRESS, NETBLK_SIZE, RA_GAME, RA_LOGIN, RA_LOGOUT,
    RA_STATUS, RA_SFX_ADDRESS, RALIST_ADDRESS, RALOOK_ADDRESS, SCAN, SSID,
    STATUS, WIFI_ADDRESS, firmware_answer, host_area, ra_game_answer, run,
    wifi_answer,
)


class FastStop(threading.Event):
    def __init__(self, stop_after=None):
        super().__init__()
        self.waits = 0
        self.stop_after = stop_after

    def wait(self, timeout=None):
        self.waits += 1
        if self.stop_after is not None and self.waits >= self.stop_after:
            self.set()
        return self.is_set()


class FakeCart:
    def __init__(self):
        self.initial_net = bytearray(test_linkprobe.NetBlockTest().block())
        self.net = bytearray(self.initial_net)
        self.wifi = bytearray(437)
        self.ralist = bytearray(0x10000)
        self.ralook = bytearray(0x10000)
        self.gifile = bytearray(272)
        self.sfx = bytearray(8)
        self.wram = bytearray(0x20000)
        self.sram = bytearray(0x20000)
        self.files = {}
        self.dirs = set()
        self.patchlist = bytearray(0x10000)
        self.patchpic = bytearray(0x2000)
        self.cloudidx = bytearray(0x8000)
        self.cloudver = bytearray(0x1000)
        self.lroom = bytearray(448)
        self.writes = []
        self.net_reads = 0
        self.stop = FastStop()
        self.fail_reads = set()
        self.stop_on_sfx = False
        self.ralist_magic_writes = 0
        self.set_wram_after_first_magic = False
        self.set_wram_after_first_read = False
        self.wram_reads = 0

    def add_menu_request(self, op, seq, payload=b""):
        self.net = bytearray(self.initial_net)
        self.net[3] = 1
        self.net[8:12] = (1).to_bytes(4, "little")
        self.net[32:40] = (bytes((6, 1)) + (1).to_bytes(2, "little")
                           + (op | (seq << 8)).to_bytes(4, "little"))
        self.wifi[0] = op
        self.wifi[1] = seq
        self.wifi[2:2 + len(payload)] = payload
        self.wifi[162] = (seq - 1) & 0xFF

    def set_game(self, path, crc, hardcore=False, ra_off=False, caps=0x18):
        self.net = bytearray(self.initial_net)
        self.net[3] = 2
        gflags = 0x80
        if hardcore:
            gflags |= 0x08
        if ra_off:
            gflags |= 0x10
        self.net[6] = gflags
        self.net[12:16] = crc.to_bytes(4, "little")
        self.net[24] = caps
        raw = path.encode("ascii")
        self.net[192:192 + len(raw)] = raw

    def _read(self, buf, address, size):
        off = address
        if off < 0 or off + size > len(buf):
            raise AssertionError(f"Leitura fora do bloco: {address:X} {size}")
        return bytes(buf[off:off + size])

    def read(self, address, size):
        if address == NETBLK_ADDRESS:
            self.net_reads += 1
            return bytes(self.initial_net if self.net_reads == 1 else self.net)
        if NETBLK_ADDRESS <= address < NETBLK_ADDRESS + NETBLK_SIZE:
            return self._read(self.net, address - NETBLK_ADDRESS, size)
        if WIFI_ADDRESS <= address < WIFI_ADDRESS + 437:
            return self._read(self.wifi, address - WIFI_ADDRESS, size)
        if RALIST_ADDRESS <= address < RALIST_ADDRESS + 0x10000:
            return self._read(self.ralist, address - RALIST_ADDRESS, size)
        if RALOOK_ADDRESS <= address < RALOOK_ADDRESS + 0x10000:
            return self._read(self.ralook, address - RALOOK_ADDRESS, size)
        if GIFILE_ADDRESS <= address < GIFILE_ADDRESS + 272:
            return self._read(self.gifile, address - GIFILE_ADDRESS, size)
        if RA_SFX_ADDRESS <= address < RA_SFX_ADDRESS + 8:
            return self._read(self.sfx, address - RA_SFX_ADDRESS, size)
        if 0xFF4640 <= address < 0xFF4640 + 448:
            return self._read(self.lroom, address - 0xFF4640, size)
        if 0xED0000 <= address < 0xEE0000:
            return self._read(self.patchlist, address - 0xED0000, size)
        if 0xEC8000 <= address < 0xECA000:
            return self._read(self.patchpic, address - 0xEC8000, size)
        if 0xEC0000 <= address < 0xEC8000:
            return self._read(self.cloudidx, address - 0xEC0000, size)
        if 0xECA000 <= address < 0xECB000:
            return self._read(self.cloudver, address - 0xECA000, size)
        if 0xF50000 <= address < 0xF70000:
            if self.set_wram_after_first_read:
                self.wram_reads += 1
                if self.wram_reads == 1:
                    data = bytes(self.wram)
                    self.wram[0x10] = 5
                    return self._read(data, address - 0xF50000, size)
            return self._read(self.wram, address - 0xF50000, size)
        if 0xE00000 <= address < 0xE20000:
            return self._read(self.sram, address - 0xE00000, size)
        raise AssertionError(f"Leitura inesperada: {address:X}, {size}")

    def write(self, address, data):
        self.writes.append((address, bytes(data)))
        if WIFI_ADDRESS <= address < WIFI_ADDRESS + 437:
            off = address - WIFI_ADDRESS
            self.wifi[off:off + len(data)] = data
            if address == WIFI_ADDRESS + 162:
                self.stop.set()
        elif RALIST_ADDRESS <= address < RALIST_ADDRESS + 0x10000:
            off = address - RALIST_ADDRESS
            self.ralist[off:off + len(data)] = data
            if off == 0 and data == b"RL":
                self.ralist_magic_writes += 1
                if self.set_wram_after_first_magic and self.ralist_magic_writes == 1:
                    self.wram[0x10] = 5
        elif RALOOK_ADDRESS <= address < RALOOK_ADDRESS + 0x10000:
            off = address - RALOOK_ADDRESS
            self.ralook[off:off + len(data)] = data
        elif HOST_ADDRESS <= address < HOST_ADDRESS + 64:
            off = address - HOST_ADDRESS
            self.net[448 + off:448 + off + len(data)] = data
        elif RA_SFX_ADDRESS <= address < RA_SFX_ADDRESS + 8:
            off = address - RA_SFX_ADDRESS
            self.sfx[off:off + len(data)] = data
            if self.stop_on_sfx:
                self.stop.set()
        elif 0xFF4640 <= address < 0xFF4640 + 448:
            off = address - 0xFF4640
            self.lroom[off:off + len(data)] = data
        elif 0xED0000 <= address < 0xEE0000:
            off = address - 0xED0000
            self.patchlist[off:off + len(data)] = data
        elif 0xEC8000 <= address < 0xECA000:
            off = address - 0xEC8000
            self.patchpic[off:off + len(data)] = data
        elif 0xEC0000 <= address < 0xEC8000:
            off = address - 0xEC0000
            self.cloudidx[off:off + len(data)] = data
        elif 0xECA000 <= address < 0xECB000:
            off = address - 0xECA000
            self.cloudver[off:off + len(data)] = data
        elif 0xF50000 <= address < 0xF70000:
            off = address - 0xF50000
            self.wram[off:off + len(data)] = data
        elif 0xE00000 <= address < 0xE20000:
            off = address - 0xE00000
            self.sram[off:off + len(data)] = data

    def get_file(self, path):
        if path not in self.files:
            raise RuntimeError("arquivo ausente")
        return self.files[path]

    def put_file(self, path, data):
        self.files[path] = bytes(data)

    def remove_file(self, path):
        self.files.pop(path, None)

    def make_dir(self, path):
        self.dirs.add(path)

    def list_files(self, path):
        prefix = path.rstrip("/") + "/"
        dirs = set()
        files = set()
        for name in self.files:
            if not name.startswith(prefix):
                continue
            rest = name[len(prefix):]
            if "/" in rest:
                dirs.add(rest.split("/", 1)[0])
            else:
                files.add(rest)
        out = [(True, d) for d in sorted(dirs)]
        out.extend((False, f) for f in sorted(files))
        return out

    def close(self):
        pass


class FakeAccount(RAAccount):
    def __init__(self, enabled=True):
        super().__init__(enabled, Path(tempfile.mkdtemp()))
        self.username = "Player"
        self.display_name = "Player"
        self.token = "token"
        self._verified = enabled
        self.game = None
        self.unlocks = set()
        self.kind = "ok"
        self.gamedb = None

    @property
    def connected(self):
        return self.enabled and self.username and self.token and self._verified

    def verify_stored(self, force=False):
        return None

    def gamedb_lookup(self, crc_text):
        return self.gamedb

    def game_report(self, crc_text, md5hex, hardcore=False):
        return self.game, self.unlocks, self.kind

    def award(self, *args, **kwargs):
        return {"Success": True}


class VirtualWifiTest(unittest.TestCase):
    def _run_request(self, cart, account, op, seq, payload=b""):
        cart.add_menu_request(op, seq, payload)
        with patch("virtual_wifi.QUsbClient", return_value=cart):
            run("ws://127.0.0.1:23074", None, SSID, 0.5, cart.stop,
                log=Mock(), account=account)

    def test_scan_open_network(self):
        payload, result, seq = wifi_answer(SCAN, 42, False, "Ubuntu-USB")
        self.assertEqual(len(payload), 272)
        self.assertEqual(payload[51], 1)
        self.assertEqual(payload[53], 0)
        self.assertEqual(payload[54:64], b"Ubuntu-USB")
        self.assertEqual(result, bytes((2, SCAN)))
        self.assertEqual(seq, b"*")
        self.assertEqual(payload[0], 0)
        self.assertEqual(payload[262:262 + len(HOST_VERSION) + 1], HOST_VERSION.encode() + b"\x00")

    def test_connect_does_not_claim_internet(self):
        payload, result, _ = wifi_answer(CONNECT, 1, True)
        self.assertEqual(result, bytes((2, CONNECT)))
        self.assertEqual(payload[0], 1)
        self.assertEqual(payload[35:43], b"10.0.0.2")
        self.assertEqual(host_area(1, True)[3], 1)
        self.assertFalse(host_area(1, True)[3] & 0x20)
        self.assertEqual(host_area(1, True)[15:47], bytes(32))
        self.assertEqual(host_area(1, True, True)[3], 0x01 | 0x10)

    def test_forget_and_status(self):
        self.assertEqual(wifi_answer(FORGET, 2, False)[1], bytes((2, FORGET)))
        self.assertEqual(wifi_answer(STATUS, 3, False)[0][0], 0)

    def test_update_status_from_https(self):
        payload, result, seq = firmware_answer(FW_STATUS, 7, True, "3.0.1", "3.0.2")
        self.assertEqual((result, seq), (bytes((2, FW_STATUS)), bytes((7,))))
        self.assertEqual(payload[52], ord("F"))
        self.assertEqual(payload[53], 7)
        self.assertEqual(payload[58], 8)
        self.assertEqual(payload[55], 7)
        self.assertEqual(payload[57], 0x10)
        self.assertEqual(payload[262:262 + len(HOST_VERSION) + 1], HOST_VERSION.encode() + b"\x00")
        self.assertEqual(payload[60:66], b"3.0.1\x00")
        self.assertEqual(payload[80:86], b"3.0.2\x00")
        self.assertEqual(payload[145], 2)

    def test_update_install_always_refused(self):
        payload, result, _ = firmware_answer(FW_INSTALL, 8, True, "3.0.1", "3.0.2")
        self.assertEqual(result, bytes((3, FW_INSTALL)))
        self.assertEqual(payload[58], 4)
        self.assertEqual(payload[53], 0)

    def test_status_without_https_does_not_pretend_success(self):
        _, result, _ = firmware_answer(FW_STATUS, 9, False, "3.0.1", None)
        self.assertEqual(result, bytes((3, FW_STATUS)))

    def test_current_release_shown_as_current(self):
        payload, result, _ = firmware_answer(FW_STATUS, 10, True, "3.0.1", "3.0.1")
        self.assertEqual(result, bytes((2, FW_STATUS)))
        self.assertEqual(payload[53], 0)
        self.assertEqual(payload[55], 7)
        self.assertEqual(payload[57] & 0x10, 0x10)

    def test_ra_status_module_off(self):
        cart = FakeCart()
        account = RAAccount(False, Path(tempfile.mkdtemp()))
        self._run_request(cart, account, RA_STATUS, 42)
        relevant = [(a, d) for a, d in cart.writes if a != HOST_ADDRESS and not (HOST_ADDRESS <= a < HOST_ADDRESS + 64) and not (LROOM_ADDRESS <= a < LROOM_ADDRESS + 96)]
        self.assertEqual([a for a, _ in relevant], [
            WIFI_ADDRESS + 165, WIFI_ADDRESS + 163, WIFI_ADDRESS + 162,
        ])
        payload = relevant[0][1]
        self.assertEqual(payload[52:54], b"R\x04")
        self.assertEqual(payload[54:87], bytes(33))
        self.assertEqual(relevant[1][1], bytes((2, RA_STATUS)))
        self.assertEqual(relevant[2][1], bytes((42,)))

    def test_ra_login_off_wipes_password_and_sends_busy_then_off(self):
        cart = FakeCart()
        account = RAAccount(False, Path(tempfile.mkdtemp()))
        payload = b"user".ljust(33, b"\x00") + b"secret".ljust(64, b"\x00")
        self._run_request(cart, account, RA_LOGIN, 43, payload)
        wifi_writes = [(a - WIFI_ADDRESS, d) for a, d in cart.writes
                       if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        # Payload, password wipe, BUSY status/op, BUSY seq, final payload/status/seq.
        addresses = [off for off, _ in wifi_writes]
        self.assertIn(35, addresses)
        self.assertIn(163, addresses)
        wipe_index = addresses.index(35)
        busy_status_index = addresses.index(163)
        self.assertLess(wipe_index, busy_status_index)
        self.assertEqual(wifi_writes[wipe_index][1], bytes(64))
        statuses = [(data[0], data[1]) for off, data in wifi_writes if off == 163]
        self.assertEqual(statuses[0], (1, RA_LOGIN))  # BUSY first
        self.assertEqual(statuses[-1], (8, RA_LOGIN))  # RA_OFF
        final_payload = [data for off, data in wifi_writes if off == 165][-1]
        self.assertEqual(final_payload[52:54], b"R\x04")

    def test_ra_logout_answers_ok(self):
        cart = FakeCart()
        account = RAAccount(False, Path(tempfile.mkdtemp()))
        self._run_request(cart, account, RA_LOGOUT, 44)
        relevant = [(a, d) for a, d in cart.writes if a != HOST_ADDRESS and not (HOST_ADDRESS <= a < HOST_ADDRESS + 64) and not (LROOM_ADDRESS <= a < LROOM_ADDRESS + 96)]
        self.assertEqual(relevant[-2][1], bytes((2, RA_LOGOUT)))

    def test_ra_game_invalid_crc_fails_immediately(self):
        cart = FakeCart()
        account = FakeAccount(False)
        self._run_request(cart, account, RA_GAME, 45, b"NOTHEX!!" + bytes((0xA5,)))
        wifi_writes = [(a - WIFI_ADDRESS, d) for a, d in cart.writes
                       if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi_writes if off == 163]
        self.assertEqual(statuses, [(3, RA_GAME)])

    def test_ra_game_no_account_writes_nonzero_status_header(self):
        cart = FakeCart()
        account = FakeAccount(False)
        self._run_request(cart, account, RA_GAME, 46, b"F84305B1" + bytes((0xA5,)))
        wifi_writes = [(a - WIFI_ADDRESS, d) for a, d in cart.writes
                       if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi_writes if off == 163]
        self.assertEqual(statuses[0], (1, RA_GAME))
        self.assertEqual(statuses[-1], (2, RA_GAME))
        self.assertEqual(cart.ralook[:2], b"RL")
        self.assertEqual(cart.ralook[2:6], bytes((1, 2, 5, 0)))
        self.assertEqual(cart.ralook[24:28], (0xF84305B1).to_bytes(4, "little"))
        self.assertEqual(cart.ralook[22:24], (80).to_bytes(2, "little"))
        final_payload = [d for off, d in wifi_writes if off == 165][-1]
        self.assertEqual(final_payload[52], ord("G"))
        self.assertEqual(final_payload[53], 0)  # WQ_RG_NONE
        self.assertEqual(final_payload[54:62], b"F84305B1")

    def test_ra_game_with_set_builds_line_and_list(self):
        cart = FakeCart()
        account = FakeAccount(True)
        account.game = GameData(123, "Chrono Trigger", [
            Achievement(1, "Primeira", "Desc", 5, 3, "0xH0010=1", "standard", 0),
            Achievement(2, "Segunda", "Desc2", 5, 3, "0xH0011=1", "progression", 2),
        ], 10)
        account.unlocks = {1}
        account.cache["crc_md5"]["F84305B1"] = "0123456789abcdef0123456789abcdef"
        self._run_request(cart, account, RA_GAME, 47, b"F84305B1" + bytes((0xA5,)))
        self.assertEqual(cart.ralook[:2], b"RL")
        self.assertEqual(cart.ralook[2:6], bytes((1, 2, 1, 0)))
        self.assertEqual(cart.ralook[6:8], (2).to_bytes(2, "little"))
        self.assertEqual(cart.ralook[8:10], (1).to_bytes(2, "little"))
        self.assertEqual(cart.ralook[12:14], (5).to_bytes(2, "little"))
        self.assertEqual(cart.ralook[14:16], (10).to_bytes(2, "little"))
        self.assertEqual(cart.ralook[16:20], (123).to_bytes(4, "little"))
        self.assertEqual(cart.ralook[24:28], (0xF84305B1).to_bytes(4, "little"))
        self.assertEqual(cart.ralook[32:46], b"Chrono Trigger")
        # Row 0 is unlocked, row 1 locked progression.
        self.assertEqual(cart.ralook[80 + 2], 0x01)
        self.assertEqual(cart.ralook[80 + 8 + 2], 0x20)
        wifi_writes = [(a - WIFI_ADDRESS, d) for a, d in cart.writes
                       if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi_writes if off == 163]
        self.assertEqual(statuses[0], (1, RA_GAME))
        self.assertEqual(statuses[-1], (2, RA_GAME))
        final_payload = [d for off, d in wifi_writes if off == 165][-1]
        self.assertEqual(final_payload[53], 1)
        line = b"Start: RA 1/2  5/10"
        self.assertEqual(final_payload[63:88], b" " * (24 - len(line)) + line + b"\x00")

    def test_game_mode_loads_session_rewrites_list_and_requests_sfx(self):
        class GameAccount(FakeAccount):
            def __init__(self):
                super().__init__(True)
                self.awarded = []

            def resolve_hash(self, md5hex):
                return self.game.game_id

            def fetch_game(self, game_id, use_cache=True):
                return self.game

            def start_session(self, game_id, md5hex, hardcore):
                return set(), set()

            def fetch_unlocks(self, game_id, hardcore):
                return set()

            def award(self, game_id, achievement_id, hardcore, md5hex, seconds_since=0):
                self.awarded.append((game_id, achievement_id, hardcore))
                return {"Success": True}

        cart = FakeCart()
        cart.stop_on_sfx = True
        cart.set_wram_after_first_read = True
        cart.wram[0x10] = 0
        cart.stop = FastStop(stop_after=20)
        account = GameAccount()
        account.game = GameData(228, "Super Mario World", [
            Achievement(1, "Pulo", "Desc", 5, 3, "0xH0010=5", "standard", 0),
        ], 5)
        rom = bytearray(0x10000)
        header = 0x7FC0
        rom[header + 0x18] = 3
        rom[header + 0x1E:header + 0x20] = (0x1234).to_bytes(2, "little")
        rom[header + 0x1C:header + 0x1E] = (0x1234 ^ 0xFFFF).to_bytes(2, "little")
        path = "/sd2snes/smw.sfc"
        cart.files[path] = bytes(rom)
        cart.set_game(path, 0xF84305B1, caps=0x18)
        with patch("virtual_wifi.QUsbClient", return_value=cart):
            run("ws://127.0.0.1:23074", None, SSID, 0.5, cart.stop,
                log=Mock(), account=account)
        self.assertEqual(cart.ralist[:2], b"RL")
        self.assertEqual(cart.ralist[2:6], bytes((1, 1, 1, 0)))
        self.assertEqual(int.from_bytes(cart.ralist[6:8], "little"), 1)
        self.assertEqual(int.from_bytes(cart.ralist[8:10], "little"), 1)
        self.assertEqual(cart.ralist[80 + 2], 1)
        self.assertEqual(cart.ralist[32:48], b"Super Mario Worl")
        self.assertEqual(cart.sfx[0], 1)
        self.assertEqual(cart.sfx[1], 0)
        self.assertEqual(account.awarded, [(228, 1, False)])


if __name__ == "__main__":
    unittest.main()
