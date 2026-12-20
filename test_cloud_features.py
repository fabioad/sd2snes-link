import io
import json
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cloud_backend import (
    CloudBackend, CloudError, WQ_CLOUD_NONE, WQ_CLOUD_PAIRED, WQ_CLOUD_PAIRING,
    WQ_CV_PH_DONE, WQ_PX_PH_DONE, build_patchlist, derive_slot_paths, fnv1a_path,
)
from firmware_backend import extract_files, is_newer, normalize_cart_version
from test_virtual_wifi import FakeAccount, FakeCart, FastStop
from virtual_wifi import (
    BACKUP, BACKUP_DEL, CLOUD_GET, CLOUD_VDEL, CLOUD_VERS, FW_INSTALL, FW_STATUS,
    HOST_ADDRESS, LROOM_ADDRESS, NETBLK_ADDRESS, NETBLK_SIZE, PAIR, PATCH_GET,
    PATCH_LIST, PATCH_PIC, SSID, UNPAIR, WIFI_ADDRESS, _handle_cloud_get,
    _handle_cloud_vers, run,
)


class FakeCloud(CloudBackend):
    def __init__(self, enabled=True, patches=True):
        super().__init__(enabled, patches, Path(tempfile.mkdtemp()))
        self.anon_token = "anon-token"
        self.paired_token = ""
        self.user = ""
        self.patch_entries = {"total": 2, "entries": [
            {"id": "rhp:10", "source": "rhp", "type": "hack", "title": "Hack A",
             "short": "Hack A", "version": "1.0", "authors": ["A"], "language": "English",
             "released": "2020-01-02", "ready": False, "images": 1, "summary": "Desc",
             "files": []},
            {"id": "rhdn:20", "source": "rhdn", "type": "translation", "title": "Trans PT",
             "short": "Trans PT", "version": "2.0", "authors": ["B"], "language": "Portuguese",
             "released": "2021-03-04", "ready": True, "images": 2, "summary": "Desc 2",
             "files": [{"format": "ips", "size": 10, "header": "headered"}]},
        ]}
        self.image = b"CV" + bytes(5416)
        self.manifest = (200, {"status": "ready", "entry": {
            "id": "rhdn:20", "files": [
                {"name": "p.ips", "format": "ips", "size": 4, "suffix": " - PT",
                 "download": "/v1/patches/file?id=rhdn%3A20%3A0&crc=F84305B1",
                 "sha256": __import__("hashlib").sha256(b"IPS!").hexdigest()},
            ]}})
        self.file_bytes = b"IPS!"
        self.version_records = [
            {"flags": 1, "date": "19/12/2026 12:00", "size_text": "3 B", "slot": 1,
             "bytes": 3, "path": "/sd2snes/saves/SU/Game.01.srm", "version": "v2",
             "timestamp": 100, "current": True},
        ]
        self.download_bytes = b"NEW"
        self.uploads = []
        self.deletes = []
        self.pair_code = "ABC123"
        self.pair_poll_result = "pending"

    def pair_start(self):
        self.code = self.pair_code
        self.poll_token = "a" * 64
        self.code_expires = time.time() + 600
        self._save_account()
        return self.code

    def poll_pair(self):
        if self.pair_poll_result == "paired":
            self.paired_token = "paired-token"
            self.user = "Player"
            self.code = ""
            self.poll_token = ""
            self._save_account()
        return self.state

    def unpair(self):
        self.paired_token = ""
        self.user = ""
        self.cloud_files = {}
        self.cloud_list_loaded = False

    def patch_list(self, crc):
        return self.patch_entries

    def patch_image(self, crc, source, entry_id, n, fmt):
        return self.image

    def patch_download_manifest(self, crc, source, entry_id):
        return self.manifest

    def patch_file(self, download_path):
        return self.file_bytes

    def cloud_versions_for_slots(self, slot1_path, kind, language=0):
        return list(self.version_records), False

    def cloud_download(self, path, version=None):
        return self.download_bytes

    def cloud_delete(self, path, version=None):
        self.deletes.append((path, version))

    def cloud_upload(self, path, data):
        self.uploads.append((path, data))
        fdate, ftime = 0x1234, 0x5678
        self.cloud_files[path] = {"path": path, "size": len(data), "fdate": fdate,
                                  "ftime": ftime, "timestamp": 100, "version": None}
        self.cloud_list_loaded = True

    def refresh_cloud_list(self):
        self.cloud_list_loaded = True
        return self.cloud_files


class CloudBackendTest(unittest.TestCase):
    def test_pairing_state_machine(self):
        backend = FakeCloud()
        self.assertEqual(backend.state, WQ_CLOUD_NONE)
        self.assertEqual(backend.pair_start(), "ABC123")
        self.assertEqual(backend.state, WQ_CLOUD_PAIRING)
        self.assertEqual(backend.poll_pair(), WQ_CLOUD_PAIRING)
        backend.pair_poll_result = "paired"
        self.assertEqual(backend.poll_pair(), WQ_CLOUD_PAIRED)
        self.assertEqual(backend.user, "Player")
        backend.unpair()
        self.assertEqual(backend.state, WQ_CLOUD_NONE)

    def test_fnv_vectors_and_slot_paths(self):
        self.assertEqual(fnv1a_path("/sd2snes/saves/SU/Super Mario World (USA).srm"), 0x27BA9B32)
        self.assertEqual(fnv1a_path("/sd2snes/saves/su/super mario world (usa).srm"), 0x27BA9B32)
        self.assertEqual(fnv1a_path("/sd2snes/states/SU/Super Mario World (USA)02.state"), 0x4EC1EC1F)
        self.assertEqual(derive_slot_paths("/sd2snes/saves/SU/Game.01.srm", 0),
                         ["/sd2snes/saves/SU/Game.srm", "/sd2snes/saves/SU/Game.01.srm",
                          "/sd2snes/saves/SU/Game.02.srm", "/sd2snes/saves/SU/Game.03.srm"])
        self.assertEqual(derive_slot_paths("/sd2snes/states/SU/Game02.state", 1),
                         ["/sd2snes/states/SU/Game01.state", "/sd2snes/states/SU/Game02.state",
                          "/sd2snes/states/SU/Game03.state", "/sd2snes/states/SU/Game04.state"])

    def test_patchlist_builder_and_patch_reasons(self):
        backend = FakeCloud()
        backend.paired_token = "t"
        backend.user = "P"
        block, n, total, flags = build_patchlist(
            5, 3, "F84305B1", 0xA1, 0, backend.patch_entries, True)
        self.assertEqual(block[:2], b"PX")
        self.assertEqual(block[2:6], bytes((1, 5, 3, 0x02)))
        self.assertEqual(n, 2)
        self.assertEqual(total, 2)
        self.assertEqual(int.from_bytes(block[6:8], "little"), 2)
        self.assertEqual(int.from_bytes(block[8:10], "little"), 2)
        self.assertEqual(int.from_bytes(block[10:12], "little"), 1)
        self.assertEqual(int.from_bytes(block[12:14], "little"), 1)
        self.assertEqual(block[14:22], b"F84305B1")
        self.assertEqual(block[22], 0xA1)
        # Portuguese translation is sorted first.
        rec0 = block[256:512]
        self.assertEqual(rec0[0], 2)  # rhdn
        self.assertEqual(rec0[1], 1)  # translation
        self.assertEqual(rec0[2], 0x02)
        self.assertEqual(rec0[8:10], b"PT")
        self.assertEqual(rec0[40:47], b"Trans P")
        self.assertEqual(block[256 + 256 + 40:256 + 256 + 46], b"Hack A")

    def test_cloudidx_and_cloudver_blocks(self):
        backend = FakeCloud()
        files = {
            "/sd2snes/saves/SU/Super Mario World (USA).srm":
                {"size": 8192, "fdate": 0x1234, "ftime": 0x5678},
            "/sd2snes/states/SU/Super Mario World (USA)02.state":
                {"size": 100, "fdate": 0x2222, "ftime": 0x3333},
        }
        block = backend.build_cloudidx(files, gen=9)
        self.assertEqual(block[:2], b"CI")
        self.assertEqual(block[2:8], bytes((1, 0, 2, 0, 12, 0)))
        self.assertEqual(int.from_bytes(block[8:12], "little"), 9)
        self.assertEqual(len(block), 16 + 24)
        hashes = [int.from_bytes(block[16 + i * 12:20 + i * 12], "little") for i in range(2)]
        self.assertEqual(hashes, sorted(hashes))
        unavail = backend.build_cloudidx({}, unavailable=True)
        self.assertEqual(unavail[3], 3)
        self.assertEqual(int.from_bytes(unavail[4:6], "little"), 0)
        ver, gen = backend.build_cloudver(7, backend.version_records, 0, False)
        self.assertEqual(ver[:2], b"CV")
        self.assertEqual(ver[2:8], bytes((1, 7, gen, 0, 1, 0)))
        self.assertEqual(ver[16], 1)
        self.assertEqual(ver[16 + 1:16 + 18].split(b"\x00")[0], b"19/12/2026 12:00")
        self.assertEqual(ver[16 + 18:16 + 26].split(b"\x00")[0], b"3 B")
        self.assertEqual(ver[16 + 26], 1)
        self.assertEqual(int.from_bytes(ver[16 + 28:16 + 32], "little"), 3)


class CloudProtocolTest(unittest.TestCase):
    def _run(self, cart, op, seq, payload, cloud, account=None, write=True, backup_root=None):
        cart.add_menu_request(op, seq, payload)
        with patch("virtual_wifi.QUsbClient", return_value=cart):
            run("ws://127.0.0.1:23074", None, SSID, 0.5, cart.stop,
                log=Mock(), account=account or FakeAccount(False), cloud=cloud,
                write_to_cartridge=write,
                backup_root=backup_root or Path(tempfile.mkdtemp()))
        return [(a, d) for a, d in cart.writes]

    def test_pair_and_unpair_answers_with_cloud_code(self):
        cart = FakeCart()
        cloud = FakeCloud()
        writes = self._run(cart, PAIR, 60, b"", cloud)
        wifi = [(a - WIFI_ADDRESS, d) for a, d in writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi if off == 163]
        self.assertEqual(statuses[-1], (2, PAIR))
        answer = [d for off, d in wifi if off == 165][-1]
        self.assertEqual(answer[89], WQ_CLOUD_PAIRING)
        self.assertEqual(answer[90:97], b"ABC123\x00")
        # Complete pairing, then unpair.
        cloud.pair_poll_result = "paired"
        cloud.poll_pair()
        cart2 = FakeCart()
        writes2 = self._run(cart2, UNPAIR, 61, b"", cloud)
        wifi2 = [(a - WIFI_ADDRESS, d) for a, d in writes2
                 if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        self.assertEqual([(d[0], d[1]) for off, d in wifi2 if off == 163][-1], (2, UNPAIR))
        self.assertFalse(cloud.paired)

    def test_patch_list_fetch_writes_patchlist_block(self):
        cart = FakeCart()
        cloud = FakeCloud()
        payload = b"F84305B1" + bytes((1, 0xA1, 0))
        writes = self._run(cart, PATCH_LIST, 62, payload, cloud)
        self.assertEqual(cart.patchlist[:2], b"PX")
        self.assertEqual(cart.patchlist[2:6], bytes((1, 62, 1, 0)))
        self.assertEqual(int.from_bytes(cart.patchlist[6:8], "little"), 2)
        self.assertEqual(cart.patchlist[14:22], b"F84305B1")
        wifi = [(a - WIFI_ADDRESS, d) for a, d in writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi if off == 163]
        self.assertEqual(statuses[0], (1, PATCH_LIST))
        self.assertEqual(statuses[-1], (2, PATCH_LIST))
        answer = [d for off, d in wifi if off == 165][-1]
        self.assertEqual(answer[52:54], b"X\x00")
        self.assertEqual(int.from_bytes(answer[54:56], "little"), 2)
        self.assertEqual(answer[56], 1)
        self.assertEqual(int.from_bytes(answer[58:60], "little"), 2)
        # cached copy, fetch=0
        cart2 = FakeCart()
        # no cache in a fresh run means fetch path is used (still fine)
        writes2 = self._run(cart2, PATCH_LIST, 63, b"F84305B1" + bytes((0, 0xA1, 0)), cloud)
        wifi2 = [(a - WIFI_ADDRESS, d) for a, d in writes2
                 if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        self.assertEqual([(d[0], d[1]) for off, d in wifi2 if off == 163][-1], (2, PATCH_LIST))

    def test_patch_pic_writes_patchpic_block(self):
        cart = FakeCart()
        cloud = FakeCloud()
        payload = bytes((1,)) + (10).to_bytes(4, "little") + bytes((0,))
        payload += b"F84305B1" + bytes((1,))
        writes = self._run(cart, PATCH_PIC, 64, payload, cloud)
        self.assertEqual(cart.patchpic[:2], b"PG")
        self.assertEqual(cart.patchpic[2], 64)
        self.assertEqual(cart.patchpic[3], 0)
        self.assertEqual(cart.patchpic[4], 1)
        self.assertEqual(int.from_bytes(cart.patchpic[5:9], "little"), 10)
        self.assertEqual(cart.patchpic[9], 1)
        self.assertEqual(int.from_bytes(cart.patchpic[10:12], "little"), len(cloud.image))
        self.assertEqual(cart.patchpic[16:20], cloud.image[:4])
        wifi = [(a - WIFI_ADDRESS, d) for a, d in writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        self.assertEqual([(d[0], d[1]) for off, d in wifi if off == 163][-1], (2, PATCH_PIC))

    def test_patch_get_downloads_checks_and_writes_next_to_rom(self):
        cart = FakeCart()
        cloud = FakeCloud()
        backup_root = Path(tempfile.mkdtemp())
        cart.lroom[128:128 + len(b"/sd2snes/roms/Game.sfc")] = b"/sd2snes/roms/Game.sfc"
        payload = bytes((2,)) + (20).to_bytes(4, "little") + bytes((0,))
        payload += b"F84305B1" + bytes((0xA0,))
        self._run(cart, PATCH_GET, 65, payload, cloud, write=True, backup_root=backup_root)
        target = "/sd2snes/roms/Game - PT.ips"
        self.assertEqual(cart.files.get(target), b"IPS!")
        wifi = [(a - WIFI_ADDRESS, d) for a, d in cart.writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi if off == 163]
        self.assertEqual(statuses[0], (1, PATCH_GET))
        self.assertEqual(statuses[-1], (2, PATCH_GET))
        final = [d for off, d in wifi if off == 165][-1]
        self.assertEqual(final[52], ord("X"))
        self.assertEqual(final[53], 0)
        self.assertEqual(final[54], WQ_PX_PH_DONE)
        self.assertEqual(final[57], 100)
        self.assertEqual(final[67:67 + len(b"Game - PT.ips") + 1], b"Game - PT.ips\x00")
        # A second run with write disabled fails without writing.
        cart2 = FakeCart()
        cart2.lroom[128:128 + len(b"/sd2snes/roms/Game.sfc")] = b"/sd2snes/roms/Game.sfc"
        self._run(cart2, PATCH_GET, 66, payload, cloud, write=False)
        self.assertNotIn(target, cart2.files)

    def test_cloud_vers_and_cloud_get_write_slot_and_mark_restored(self):
        cart = FakeCart()
        cloud = FakeCloud()
        cloud.paired_token = "paired-token"
        cloud.user = "Player"
        payload = b"/sd2snes/saves/SU/Game.01.srm".ljust(150, b"\x00")
        payload += bytes((0, 0xA0, 1))
        writes = self._run(cart, CLOUD_VERS, 67, payload, cloud)
        self.assertEqual(cart.cloudver[:2], b"CV")
        self.assertEqual(cart.cloudver[2], 1)
        self.assertEqual(cart.cloudver[3], 67)
        self.assertEqual(cart.cloudver[5], 0)
        self.assertEqual(cart.cloudver[6], 1)
        wifi = [(a - WIFI_ADDRESS, d) for a, d in writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi if off == 163]
        self.assertEqual(statuses[0], (1, CLOUD_VERS))
        self.assertEqual(statuses[-1], (2, CLOUD_VERS))
        answer = [d for off, d in wifi if off == 165][-1]
        self.assertEqual(answer[52:54], b"V\x00")
        self.assertEqual(answer[54], 1)
        gen = answer[55]
        # CLOUD_GET as slot 0 (dst=0) using the same generation.
        cloud_state = {"cvl": {"gen": gen, "path": "/sd2snes/saves/SU/Game.01.srm",
                               "kind": 0, "records": cloud.version_records, "seq": 67}}
        cart2 = FakeCart()
        cart2.add_menu_request(CLOUD_GET, 68, payload + bytes((gen, 0, 0)))
        backup_root = Path(tempfile.mkdtemp())
        _handle_cloud_get(cart2, cloud, CLOUD_GET, 68, True, SSID, Mock(),
                          cloud_state, True, backup_root)
        self.assertEqual(cart2.files.get("/sd2snes/saves/SU/Game.srm"), b"NEW")
        self.assertEqual(cloud.sync_manifest["restored"]["/sd2snes/saves/SU/Game.srm"],
                         __import__("hashlib").md5(b"NEW").hexdigest())
        wifi2 = [(a - WIFI_ADDRESS, d) for a, d in cart2.writes
                 if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses2 = [(d[0], d[1]) for off, d in wifi2 if off == 163]
        self.assertEqual(statuses2[0], (1, CLOUD_GET))
        self.assertEqual(statuses2[-1], (2, CLOUD_GET))
        final = [d for off, d in wifi2 if off == 165][-1]
        self.assertEqual(final[52], ord("V"))
        self.assertEqual(final[54], WQ_CV_PH_DONE)
        self.assertEqual(final[55], 100)

    def test_cloud_backup_uploads_changed_saves_and_publishes_index(self):
        cart = FakeCart()
        cloud = FakeCloud()
        cloud.paired_token = "paired-token"
        cloud.user = "Player"
        cart.files["/sd2snes/saves/SU/Game.01.srm"] = b"SAVE"
        writes = self._run(cart, BACKUP, 69, b"", cloud)
        self.assertEqual(cloud.uploads, [("/sd2snes/saves/SU/Game.01.srm", b"SAVE")])
        self.assertEqual(cart.cloudidx[:2], b"CI")
        self.assertEqual(int.from_bytes(cart.cloudidx[4:6], "little"), 1)
        wifi = [(a - WIFI_ADDRESS, d) for a, d in writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi if off == 163]
        self.assertEqual(statuses[0], (1, BACKUP))
        self.assertEqual(statuses[-1], (2, BACKUP))
        # second backup with no changes does not upload again
        cart.uploads_before = list(cloud.uploads)
        cloud.cloud_files["/sd2snes/saves/SU/Game.01.srm"]["size"] = 4
        self._run(FakeCart(), BACKUP, 70, b"", cloud)
        self.assertEqual(len(cloud.uploads), 1)

    def test_cloud_vdel_refuses_current_and_deletes_older(self):
        cart = FakeCart()
        cloud = FakeCloud()
        cloud.paired_token = "paired-token"
        cloud.user = "Player"
        path = "/sd2snes/saves/SU/Game.01.srm"
        req = path.encode().ljust(150, b"\x00") + bytes((0, 0xA0, 0, 5, 0))
        # record 0 is current -> BADARG
        cloud_state = {"cvl": {"gen": 5, "path": path, "kind": 0, "records": [
            {"flags": 1, "path": path, "version": "v2", "current": True, "slot": 1,
             "bytes": 3, "date": "", "size_text": ""},
        ], "seq": 1}}
        cart.add_menu_request(CLOUD_VDEL, 71, req)
        from virtual_wifi import _handle_cloud_delete_op
        _handle_cloud_delete_op(cart, cloud, CLOUD_VDEL, 71, True, SSID, Mock(), cloud_state)
        wifi = [(a - WIFI_ADDRESS, d) for a, d in cart.writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        self.assertEqual([(d[0], d[1]) for off, d in wifi if off == 163][-1], (3, CLOUD_VDEL))
        self.assertEqual(cloud.deletes, [])
        # older copy succeeds
        cloud_state["cvl"]["records"] = [
            {"flags": 0, "path": path, "version": "v1", "current": False, "slot": 1,
             "bytes": 3, "date": "", "size_text": ""},
        ]
        cart2 = FakeCart()
        cart2.add_menu_request(CLOUD_VDEL, 72, req)
        _handle_cloud_delete_op(cart2, cloud, CLOUD_VDEL, 72, True, SSID, Mock(), cloud_state)
        wifi2 = [(a - WIFI_ADDRESS, d) for a, d in cart2.writes
                 if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        self.assertEqual([(d[0], d[1]) for off, d in wifi2 if off == 163][-1], (2, CLOUD_VDEL))
        self.assertEqual(cloud.deletes, [(path, "v1")])

    def test_firmware_status_and_install(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("sd2snes/firmware.img", b"FW" * 100)
            zf.writestr("sd2snes/m3nu.bin", b"MENU" * 50)
        archive = buf.getvalue()
        release = SimpleNamespace(version="v9.9.9", archive="https://example.invalid/f.zip",
                                  sha256="0" * 64)
        cart = FakeCart()
        cloud = FakeCloud()
        backup_root = Path(tempfile.mkdtemp())
        with patch("internet_backend.latest_release", return_value=release):
            cart.add_menu_request(FW_STATUS, 73, bytes((1,)))
            with patch("virtual_wifi.QUsbClient", return_value=cart):
                run("ws://127.0.0.1:23074", None, SSID, 0.5, cart.stop, log=Mock(),
                    account=FakeAccount(False), cloud=cloud, write_to_cartridge=True,
                    backup_root=backup_root)
        wifi = [(a - WIFI_ADDRESS, d) for a, d in cart.writes
                if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        answer = [d for off, d in wifi if off == 165][-1]
        self.assertEqual(answer[52], ord("F"))
        self.assertEqual(answer[53], 2)  # AVAILABLE
        self.assertEqual(answer[60:66], b"3.0.1\x00")
        self.assertEqual(answer[80:86], b"9.9.9\x00")
        # install
        cart2 = FakeCart()
        with patch("internet_backend.latest_release", return_value=release), \
             patch("virtual_wifi.download_archive", return_value=archive):
            cart2.add_menu_request(FW_INSTALL, 74, bytes((1,)))
            with patch("virtual_wifi.QUsbClient", return_value=cart2):
                run("ws://127.0.0.1:23074", None, SSID, 0.5, cart2.stop, log=Mock(),
                    account=FakeAccount(False), cloud=cloud, write_to_cartridge=True,
                    backup_root=backup_root)
        self.assertEqual(cart2.files.get("/sd2snes/m3nu.bin"), b"MENU" * 50)
        self.assertEqual(cart2.files.get("/sd2snes/firmware.img"), b"FW" * 100)
        wifi2 = [(a - WIFI_ADDRESS, d) for a, d in cart2.writes
                 if WIFI_ADDRESS <= a < WIFI_ADDRESS + 437]
        statuses = [(d[0], d[1]) for off, d in wifi2 if off == 163]
        self.assertEqual(statuses[0], (1, FW_INSTALL))
        self.assertEqual(statuses[-1], (2, FW_INSTALL))
        final = [d for off, d in wifi2 if off == 165][-1]
        self.assertEqual(final[52], ord("F"))
        self.assertEqual(final[53], 5)  # DONE
        self.assertEqual(final[54], 100)
        # backup manifest was created
        self.assertTrue(any(backup_root.glob("fw-*/manifest.json")))


if __name__ == "__main__":
    unittest.main()
