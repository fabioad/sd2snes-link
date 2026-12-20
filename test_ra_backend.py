import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from ra_backend import (
    Achievement, AchievementSession, GameData, RAAccount, RAError,
    build_ra_block, parse_patch_data, RL_F_PARTIAL, RL_SRC_LOOKUP, RL_ST_OK,
)
from virtual_wifi import rom_md5, rom_sram_size


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


PATCH_PAYLOAD = {
    "Success": True,
    "PatchData": {
        "ID": 228,
        "Title": "Super Mario World",
        "ConsoleID": 3,
        "Achievements": [
            {"ID": 1, "Title": "A", "Description": "D", "Flags": 3, "Points": 5,
             "MemAddr": "0xH0010=1", "Type": "standard"},
            {"ID": 2, "Title": "[m] B", "Description": "D2", "Flags": 3, "Points": 10,
             "MemAddr": "0xH0011=1", "Type": "missable"},
            {"ID": 3, "Title": "Unofficial", "Description": "D3", "Flags": 5, "Points": 50,
             "MemAddr": "0xH0012=1", "Type": "standard"},
        ],
    },
}


class RaBackendTest(unittest.TestCase):
    def test_parse_patch_data_filters_and_totals(self):
        game = parse_patch_data(PATCH_PAYLOAD)
        self.assertEqual(game.game_id, 228)
        self.assertEqual(game.title, "Super Mario World")
        self.assertEqual([a.id for a in game.achievements], [1, 2])
        self.assertEqual(game.total_points, 15)
        self.assertEqual(game.achievements[1].title, "B")
        self.assertEqual(game.achievements[1].type_num, 1)

    def test_build_block_layout_and_partial(self):
        rows = [
            {"title": "Primeira", "description": "Desc", "state": 1, "type": 2,
             "points": 10, "percent": 50, "measured_text": "1/2"},
            {"title": "Segunda", "description": "D2", "state": 0, "type": 0,
             "points": 300, "percent": None, "measured_text": ""},
        ]
        block = build_ra_block(
            source=RL_SRC_LOOKUP, status=RL_ST_OK, title="Jogo", rows=rows,
            unlocked=1, unlocked_hardcore=0, points=10, points_total=310,
            game_id=228, gen=7, key=0xF84305B1, req=0, flags=0)
        self.assertEqual(block[:2], b"RL")
        self.assertEqual(block[2:6], bytes((1, 2, 1, 0)))
        self.assertEqual(int.from_bytes(block[6:8], "little"), 2)
        self.assertEqual(int.from_bytes(block[8:10], "little"), 1)
        self.assertEqual(int.from_bytes(block[12:14], "little"), 10)
        self.assertEqual(int.from_bytes(block[14:16], "little"), 310)
        self.assertEqual(int.from_bytes(block[16:20], "little"), 228)
        self.assertEqual(int.from_bytes(block[20:22], "little"), 7)
        self.assertEqual(int.from_bytes(block[22:24], "little"), len(block))
        self.assertEqual(int.from_bytes(block[24:28], "little"), 0xF84305B1)
        self.assertEqual(block[32:37], b"Jogo\x00")
        self.assertEqual(block[80 + 2], 0x20 | 1)
        self.assertEqual(block[80 + 3], 10)
        self.assertEqual(block[80 + 4], 50)
        self.assertEqual(block[80 + 8 + 3], 255)
        self.assertIn(b"Primeira\x00Desc\x001/2\x00", block)
        self.assertIn(b"Segunda\x00D2\x00", block)
        # Tiny limit drops the second row and marks the block partial.
        small = build_ra_block(
            source=1, status=1, title="Jogo", rows=rows, unlocked=1,
            unlocked_hardcore=0, points=10, points_total=310, game_id=228,
            gen=1, max_size=80 + 8 + 10 + 10)
        self.assertEqual(int.from_bytes(small[6:8], "little"), 1)
        self.assertEqual(small[5] & RL_F_PARTIAL, RL_F_PARTIAL)

    def test_rom_md5_strips_only_copier_header(self):
        body = bytes(range(256)) * 64  # 16384 bytes, multiple of 0x2000
        self.assertEqual(rom_md5(bytes(512) + body),
                         __import__("hashlib").md5(body).hexdigest())
        self.assertEqual(rom_md5(body), __import__("hashlib").md5(body).hexdigest())

    def test_rom_sram_size_reads_header(self):
        rom = bytearray(0x10000)
        header = 0x7FC0
        rom[header + 0x18] = 3  # 8 KiB
        rom[header + 0x1E:header + 0x20] = (0x1234).to_bytes(2, "little")
        rom[header + 0x1C:header + 0x1E] = (0x1234 ^ 0xFFFF).to_bytes(2, "little")
        self.assertEqual(rom_sram_size(bytes(rom)), 0x2000)

    def test_account_login_and_storage(self):
        state = Path(tempfile.mkdtemp())
        login_reply = {"Success": True, "User": "Player", "Token": "tok123",
                       "Score": 1, "SoftcoreScore": 2, "DisplayName": "Player"}
        calls = []

        def fake_urlopen(req, timeout=0):
            calls.append((req.full_url, req.data))
            return FakeResponse(json.dumps(login_reply).encode())

        account = RAAccount(True, state)
        with patch("ra_backend.urlopen", side_effect=fake_urlopen):
            account.login("player", password="pw")
        self.assertTrue(account.connected)
        self.assertEqual(account.state, 1)
        self.assertIn(b"r=login2", calls[0][1])
        self.assertIn(b"u=player", calls[0][1])
        self.assertIn(b"p=pw", calls[0][1])
        saved = json.loads((state / "ra_account.json").read_text())
        self.assertEqual(saved["token"], "tok123")
        self.assertEqual((state / "ra_account.json").stat().st_mode & 0o777, 0o600)
        account.logout()
        self.assertEqual(account.state, 0)
        self.assertFalse((state / "ra_account.json").exists())

    def test_account_bad_login_is_denied(self):
        state = Path(tempfile.mkdtemp())
        account = RAAccount(True, state)

        def fake_urlopen(req, timeout=0):
            body = json.dumps({"Success": False, "Code": "invalid_credentials"}).encode()
            raise HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO(body))

        with patch("ra_backend.urlopen", side_effect=fake_urlopen):
            with self.assertRaises(RAError) as ctx:
                account.login("player", password="bad")
        self.assertEqual(ctx.exception.kind, "denied")
        self.assertEqual(account.state, 0)

    def test_runtime_evaluates_and_unlocks(self):
        class Client:
            def __init__(self):
                self.mem = bytearray(0x20000)

            def read(self, address, size):
                if 0xF50000 <= address < 0xF70000:
                    off = address - 0xF50000
                    return bytes(self.mem[off:off + size])
                return bytes(size)

        class Account(RAAccount):
            def __init__(self):
                super().__init__(True, Path(tempfile.mkdtemp()))
                self.username = "u"
                self.token = "t"
                self._verified = True
                self.awarded = []

            def award(self, game_id, achievement_id, hardcore, md5hex, seconds_since=0):
                self.awarded.append((game_id, achievement_id, hardcore))
                return {"Success": True}

        client = Client()
        account = Account()
        ach = Achievement(1, "Test", "D", 5, 3, "0xH0010=5", "standard", 0)
        game = GameData(7, "T", [ach], 5)
        session = AchievementSession(client, account, game, "0" * 32, set(), set(), False)
        self.assertFalse(session.do_frame())
        client.mem[0x10] = 5
        self.assertTrue(session.do_frame())
        self.assertEqual(ach.state, 1)
        self.assertEqual(account.awarded, [(7, 1, False)])
        self.assertEqual(session.counts(), (1, 0, 5, 5))
        session.close()


if __name__ == "__main__":
    unittest.main()
