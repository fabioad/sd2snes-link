import unittest

from linkprobe import parse_netblock


class NetBlockTest(unittest.TestCase):
    def block(self):
        b = bytearray(512)
        b[:3] = b"NB\x02"
        b[3] = 1
        b[4:6] = (512).to_bytes(2, "little")
        b[7] = 8
        for at, offset in ((16, 160), (18, 192), (20, 96), (22, 448)):
            b[at:at + 2] = offset.to_bytes(2, "little")
        b[160:165] = b"3.0.1"
        return b

    def test_empty_block(self):
        parsed = parse_netblock(bytes(self.block()))
        self.assertEqual((parsed.firmware, parsed.mode, parsed.events), ("3.0.1", "menu", ()))
        self.assertFalse(parsed.host_present)

    def test_event_wrap_and_host(self):
        b = self.block()
        b[8:12] = (10).to_bytes(4, "little")
        b[32 + 8:32 + 10] = bytes((4, 2))  # event 9, slot 1
        b[32 + 10:32 + 12] = (10).to_bytes(2, "little")
        b[32 + 12:32 + 16] = (0x101).to_bytes(4, "little")
        b[448:451] = b"HS\x01"
        b[451] = 0x20
        parsed = parse_netblock(bytes(b))
        self.assertEqual(parsed.events[-1].type, "save_written")
        self.assertEqual(parsed.events[-1].argument, 0x101)
        self.assertTrue(parsed.host_present)
        self.assertEqual(parsed.host_flags, 0x20)

    def test_reject_wrong_layout(self):
        b = self.block()
        b[18] = 0
        with self.assertRaises(ValueError):
            parse_netblock(bytes(b))


if __name__ == "__main__":
    unittest.main()
