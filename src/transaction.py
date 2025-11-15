# src/transaction.py
import json
from typing import Dict

class Transaction:
    def __init__(self, sender: str, recipient: str, amount: float, signature: str = None):
        self.sender = sender
        self.recipient = recipient
        self.amount = amount
        self.signature = signature

    def to_dict(self) -> Dict:
        return {
            "sender": self.sender,
            "recipient": self.recipient,
            "amount": self.amount,
            "signature": self.signature
        }

    def to_json(self) -> str:
        return json.dumps({
            "sender": self.sender,
            "recipient": self.recipient,
            "amount": self.amount
        }, sort_keys=True)  # note: deterministic and excludes signature
