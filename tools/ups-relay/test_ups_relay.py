"""python -m unittest discover -s tools/ups-relay"""
import socket
import threading
import unittest

import ups_relay


def tlv(tag, *content):
    body = b"".join(content)
    assert len(body) < 128
    return bytes([tag, len(body)]) + body


def message(pdu_tag, version=3, flags=0x04):
    header = tlv(0x30, tlv(2, b"\x01"), tlv(2, b"\x00\xff\xe3"), tlv(4, bytes([flags])), tlv(2, b"\x03"))
    scoped = tlv(0x30, tlv(4), tlv(4), tlv(pdu_tag))
    return tlv(0x30, tlv(2, bytes([version])), header, tlv(4), scoped)


class ReadRequestTest(unittest.TestCase):
    def test_read_pdus_pass(self):
        for tag in (0xA0, 0xA1, 0xA5):
            self.assertTrue(ups_relay.is_read_request(message(tag)), hex(tag))

    def test_the_recorded_plc_discovery_passes(self):
        self.assertTrue(ups_relay.is_read_request(bytes.fromhex(
            "3038020103300e020101020300ffe30401040201030410300e040002010002010004000400040030110400"
            "0400a00b0201010201000201003000")))

    def test_set_and_other_pdus_are_refused(self):
        for tag in (0xA2, 0xA3, 0xA6, 0xA7, 0xA8):
            self.assertFalse(ups_relay.is_read_request(message(tag)), hex(tag))

    def test_other_versions_and_encrypted_messages_are_refused(self):
        self.assertFalse(ups_relay.is_read_request(message(0xA0, version=1)))
        self.assertFalse(ups_relay.is_read_request(message(0xA0, flags=0x07)))

    def test_cut_or_extended_messages_are_refused(self):
        whole = message(0xA0)
        for length in range(len(whole)):
            self.assertFalse(ups_relay.is_read_request(whole[:length]), length)
        self.assertFalse(ups_relay.is_read_request(whole + message(0xA3)))


class RelayTest(unittest.TestCase):
    def setUp(self):
        self.ups = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.ups.bind(("127.0.0.1", 0))
        self.ups.settimeout(0.5)
        self.client = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.client.bind(("127.0.0.1", 0))
        self.client.settimeout(0.5)
        self.addCleanup(self.ups.close)
        self.addCleanup(self.client.close)

    def relay(self, allow):
        relay = ups_relay.Relay(("127.0.0.1", 0), self.ups.getsockname(), allow, timeout=0.5)
        self.addCleanup(relay.close)
        return relay

    def test_request_and_reply_pass(self):
        relay = self.relay(["127.0.0.0/8"])

        def answer():
            data, sender = self.ups.recvfrom(2048)
            self.ups.sendto(b"reply to " + data, sender)

        thread = threading.Thread(target=answer)
        thread.start()
        self.client.sendto(message(0xA0), relay.sock.getsockname())
        relay.serve_once()
        thread.join()
        self.assertEqual(self.client.recv(2048), b"reply to " + message(0xA0))

    def test_a_set_and_a_foreign_client_never_reach_the_ups(self):
        for allow, pdu in ((["127.0.0.0/8"], 0xA3), (["169.254.0.0/16"], 0xA0)):
            self.assertIsNone(self.relay(allow).handle(message(pdu), self.client.getsockname()))
        with self.assertRaises(socket.timeout):
            self.ups.recv(2048)

    def test_a_silent_ups_gives_no_reply(self):
        self.assertIsNone(self.relay(["127.0.0.0/8"]).handle(message(0xA0), self.client.getsockname()))


if __name__ == "__main__":
    unittest.main()
