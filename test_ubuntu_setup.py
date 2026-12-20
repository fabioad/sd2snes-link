import json
import unittest
from pathlib import Path

from ubuntu_setup import network_name, validate


class SetupTest(unittest.TestCase):
    def setUp(self):
        self.config = json.loads((Path(__file__).parent / "config.example.json").read_text())

    def test_safe_defaults(self):
        validate(self.config)

    def test_write_opt_in_is_boolean(self):
        self.config["write_to_cartridge"] = True
        validate(self.config)
        self.config["write_to_cartridge"] = "yes"
        with self.assertRaises(ValueError):
            validate(self.config)

    def test_retroachievements_can_be_enabled(self):
        self.config["online_features"]["retroachievements"] = True
        validate(self.config)

    def test_refuse_non_boolean_feature(self):
        self.config["online_features"]["updates"] = "yes"
        with self.assertRaises(ValueError):
            validate(self.config)

    def test_refuse_remote_server(self):
        self.config["qusb2snes_url"] = "ws://0.0.0.0:23074"
        with self.assertRaises(ValueError):
            validate(self.config)

    def test_network_name_defaults_and_custom(self):
        config = dict(self.config)
        del config["network_name"]
        self.assertEqual(network_name(config), "sd2snes-link")
        validate(config)
        config["network_name"] = "Minha Rede"
        self.assertEqual(network_name(config), "Minha Rede")
        validate(config)

    def test_network_name_rejects_invalid(self):
        for value in ("", "   ", "x" * 33, "Rede-ç", "Rede\n", 123):
            self.config["network_name"] = value
            with self.assertRaises(ValueError):
                validate(self.config)


if __name__ == "__main__":
    unittest.main()
