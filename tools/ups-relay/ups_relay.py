"""Read-only SNMPv3 relay from the CX to the UPS.

The CX has only the link-local cable to the engineering PC (becky) and cannot reach the UPS. This relay runs on
becky: FB_MonetUpsMonitor sends its requests to becky, the relay passes them to the UPS and returns the replies.

The UPS profile has no password, so the relay is the only guard: it accepts only clients of --allow and passes on
only unencrypted SNMPv3 Get, GetNext and GetBulk requests. A SetRequest never reaches the UPS through it.

Standard library only. Run:  python ups_relay.py --listen 169.254.146.10 --ups ups.monetn
"""
import argparse
import ipaddress
import logging
import socket
import sys
import time

log = logging.getLogger("ups-relay")

READ_PDUS = (0xA0, 0xA1, 0xA5)  # GetRequest, GetNextRequest, GetBulkRequest
MAX_DATAGRAM = 2048


def _elements(data):
    """The BER elements of data as (tag, content). ValueError if it is cut or malformed."""
    out, i = [], 0
    while i < len(data):
        if i + 2 > len(data):
            raise ValueError("cut header")
        tag, length = data[i], data[i + 1]
        i += 2
        if length & 0x80:
            count = length & 0x7F
            if not 1 <= count <= 2 or i + count > len(data):
                raise ValueError("bad length")
            length = int.from_bytes(data[i:i + count], "big")
            i += count
        if i + length > len(data):
            raise ValueError("cut content")
        out.append((tag, data[i:i + length]))
        i += length
    return out


def _expect(element, tag):
    if element[0] != tag:
        raise ValueError("unexpected tag %#x" % element[0])
    return element[1]


def is_read_request(datagram):
    """True only for a well-formed, unencrypted SNMPv3 message that carries a read PDU."""
    try:
        (message,) = _elements(datagram)
        version, header, _security, scoped = _elements(_expect(message, 0x30))
        if _expect(version, 0x02) != b"\x03":
            return False
        _msg_id, _max_size, flags, _model = _elements(_expect(header, 0x30))
        flags = _expect(flags, 0x04)
        if len(flags) != 1 or flags[0] & 0x02:  # privacy: the PDU could not be checked
            return False
        _engine, _context, pdu = _elements(_expect(scoped, 0x30))
        return pdu[0] in READ_PDUS
    except (ValueError, IndexError):
        return False


class Relay:
    def __init__(self, listen, ups, allow, timeout=2.0):
        self.ups = ups
        self.allow = [ipaddress.ip_network(a, strict=False) for a in allow]
        self.timeout = timeout
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(listen)
        self._state = None  # last logged outcome, so that a repeating one is logged once

    def _note(self, state, level, text, *args):
        if state != self._state:
            self._state = state
            log.log(level, text, *args)

    def handle(self, datagram, client):
        """One request: returns the reply that was sent to the client, or None."""
        if not any(ipaddress.ip_address(client[0]) in net for net in self.allow):
            self._note("client", logging.WARNING, "refused: %s is not an allowed client", client[0])
            return None
        if not is_read_request(datagram):
            self._note("request", logging.WARNING, "refused: not an SNMPv3 read request from %s", client[0])
            return None
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as upstream:
                upstream.settimeout(self.timeout)
                upstream.connect(self.ups)  # only the UPS can answer
                upstream.send(datagram)
                reply = upstream.recv(MAX_DATAGRAM)
        except OSError as error:
            self._note("ups", logging.WARNING, "no answer from the UPS: %s", error)
            return None
        self.sock.sendto(reply, client)
        self._note("ok", logging.INFO, "relaying %s to %s:%d", client[0], *self.ups)
        return reply

    def serve_once(self):
        try:
            datagram, client = self.sock.recvfrom(65535)
        except ConnectionError:  # Windows reports an ICMP "port unreachable" of an earlier reply here
            return
        if len(datagram) <= MAX_DATAGRAM:
            self.handle(datagram, client)

    def close(self):
        self.sock.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--listen", default="169.254.146.10", help="address of the cable to the CX")
    parser.add_argument("--port", type=int, default=161)
    parser.add_argument("--ups", default="ups.monetn")
    parser.add_argument("--ups-port", type=int, default=161)
    parser.add_argument("--allow", action="append", help="client address or network, repeatable; "
                        "default 169.254.0.0/16 (the CX's link-local address can change)")
    parser.add_argument("--log", help="log file, default: stderr")
    args = parser.parse_args(argv)
    logging.basicConfig(filename=args.log, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    while True:  # at boot the cable address or the name of the UPS may not be there yet
        try:
            relay = Relay((args.listen, args.port), (socket.gethostbyname(args.ups), args.ups_port),
                          args.allow or ["169.254.0.0/16"])
            break
        except OSError as error:
            log.warning("cannot start yet (%s), trying again", error)
            time.sleep(10)
    log.info("listening on %s:%d for %s", args.listen, args.port, ", ".join(map(str, relay.allow)))
    try:
        while True:
            relay.serve_once()
    except KeyboardInterrupt:
        return 0
    finally:
        relay.close()


if __name__ == "__main__":
    sys.exit(main())
