import unittest

from kamra.payment_methods import build_promptpay_payload, mask_promptpay_id, _crc16_ccitt


class TestPaymentMethods(unittest.TestCase):
	def test_promptpay_mobile_dynamic_amount(self):
		payload = build_promptpay_payload("081-234-5678", 1500.0)
		self.assertTrue(payload.startswith("000201010212"))
		self.assertIn("29370016A00000067701011101130066812345678", payload)
		self.assertIn("5303764", payload)
		self.assertIn("54071500.00", payload)
		self.assertIn("5802TH", payload)
		body = payload[:-4]
		self.assertTrue(body.endswith("6304"))
		self.assertEqual(payload[-4:], _crc16_ccitt(body))

	def test_promptpay_tax_id_static(self):
		payload = build_promptpay_payload("1234567890123", None)
		self.assertTrue(payload.startswith("000201010211"))
		self.assertIn("29370016A00000067701011102131234567890123", payload)
		self.assertNotIn("540", payload)
		body = payload[:-4]
		self.assertEqual(payload[-4:], _crc16_ccitt(body))

	def test_promptpay_ewallet_id(self):
		payload = build_promptpay_payload("123456789012345", 99.5)
		self.assertIn("29390016A0000006770101110315123456789012345", payload)
		self.assertIn("540599.50", payload)

	def test_promptpay_invalid_id(self):
		with self.assertRaises(ValueError):
			build_promptpay_payload("12345", 100)

	def test_mask_promptpay_id(self):
		self.assertEqual(mask_promptpay_id("0812345678"), "081-xxx-5678")
		self.assertEqual(mask_promptpay_id("1234567890123"), "1-xxxx-xxxxx-123")


if __name__ == "__main__":
	unittest.main()
