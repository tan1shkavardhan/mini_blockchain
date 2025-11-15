# src/wallet.py
from ecdsa import SigningKey, VerifyingKey, NIST256p
import binascii

class Wallet:
    def __init__(self, priv_hex: str = None):
        if priv_hex:
            self._priv = SigningKey.from_string(binascii.unhexlify(priv_hex), curve=NIST256p)
        else:
            self._priv = SigningKey.generate(curve=NIST256p)
        self._pub = self._priv.get_verifying_key()

    def sign(self, message: bytes) -> str:
        sig = self._priv.sign(message)
        return binascii.hexlify(sig).decode()

    def public_key_hex(self) -> str:
        return binascii.hexlify(self._pub.to_string()).decode()

    def private_key_hex(self) -> str:
        return binascii.hexlify(self._priv.to_string()).decode()

    @staticmethod
    def verify(public_key_hex: str, message: bytes, signature_hex: str) -> bool:
        try:
            vk = VerifyingKey.from_string(binascii.unhexlify(public_key_hex), curve=NIST256p)
            sig = binascii.unhexlify(signature_hex)
            return vk.verify(sig, message)
        except Exception:
            return False
