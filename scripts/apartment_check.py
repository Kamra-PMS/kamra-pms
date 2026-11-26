"""Run Apartment synthetic tests without site, network, or financial side effects."""

import os
from pathlib import Path
import socket
import sys
import unittest


def no_network(*args, **kwargs):
	raise AssertionError("Apartment synthetic tests must not open network connections")


if __name__ == "__main__":
	if os.environ.get("KAMRA_APARTMENT_TEST_SITE"):
		raise SystemExit("Run native site integration separately; this command is synthetic only")
	root = Path(__file__).resolve().parents[1]
	sys.path.insert(0, str(root))
	sys.dont_write_bytecode = True
	socket.socket.connect = no_network
	socket.socket.connect_ex = no_network
	socket.create_connection = no_network
	loader = unittest.TestLoader()
	suite = loader.discover(str(root / "kamra/tests"), pattern="test_apartment*.py", top_level_dir=str(root))
	suite.addTests(loader.loadTestsFromName("kamra.tests.test_pending_deposit_refunds"))
	result = unittest.TextTestRunner(verbosity=1).run(suite)
	raise SystemExit(not result.wasSuccessful())
