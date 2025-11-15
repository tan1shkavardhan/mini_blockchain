# src/blockchain.py
from typing import List, Dict
from block import Block
from transaction import Transaction
from wallet import Wallet

class Blockchain:
    def __init__(self, difficulty: int = 3):
        self.chain: List[Block] = []
        self.mempool: List[Dict] = []
        self.difficulty = difficulty
        self.create_genesis()

    def create_genesis(self):
        genesis = Block(0, [], "0")
        self.chain.append(genesis)

    def last_block(self) -> Block:
        return self.chain[-1]

    def add_transaction(self, tx: Transaction) -> bool:
        # minimal checks: signature present and valid
        if tx.sender != "SYSTEM":
            message = tx.to_json().encode()
            if not tx.signature or not Wallet.verify(tx.sender, message, tx.signature):
                return False
        self.mempool.append(tx.to_dict())
        return True

    def proof_of_work(self, block: Block) -> str:
        target = "0" * self.difficulty
        while not block.calculate_hash().startswith(target):
            block.nonce += 1
            block.hash = block.calculate_hash()
        return block.hash

    def mine(self, miner_address: str):
        if not self.mempool:
            return None
        new_block = Block(self.last_block().index + 1, self.mempool.copy(), self.last_block().hash)
        self.proof_of_work(new_block)
        self.chain.append(new_block)
        # reward
        reward = Transaction("SYSTEM", miner_address, 1.0)
        self.mempool = [reward.to_dict()]
        return new_block

    def is_valid_chain(self, chain: List[Dict]) -> bool:
        # chain is list of block dicts
        imported = [Block.from_dict(b) for b in chain]
        for i in range(1, len(imported)):
            cur = imported[i]
            prev = imported[i-1]
            if cur.previous_hash != prev.hash:
                return False
            if cur.calculate_hash() != cur.hash:
                return False
            # validate transactions signatures
            for tx in cur.transactions:
                if tx["sender"] == "SYSTEM":
                    continue
                if not tx.get("signature"):
                    return False
                message = Transaction(tx["sender"], tx["recipient"], tx["amount"]).to_json().encode()
                if not Wallet.verify(tx["sender"], message, tx["signature"]):
                    return False
        return True

    def replace_chain(self, new_chain: List[Dict]) -> bool:
        if len(new_chain) <= len(self.chain):
            return False
        if not self.is_valid_chain(new_chain):
            return False
        self.chain = [Block.from_dict(b) for b in new_chain]
        return True
