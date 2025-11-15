import asyncio
import websockets
import json
import time
import hashlib
import argparse
import secrets
import traceback
from dataclasses import dataclass, asdict
from typing import Set


# ---------------------------- WALLET ----------------------------

def generate_keypair():
    private = secrets.token_hex(32)
    public = secrets.token_hex(64)
    return public, private


# ---------------------------- BLOCKCHAIN ----------------------------

@dataclass
class Transaction:
    sender: str
    recipient: str
    amount: int
    timestamp: float

    def to_dict(self):
        return asdict(self)


@dataclass
class Block:
    index: int
    previous_hash: str
    timestamp: float
    transactions: list
    nonce: int
    hash: str


class Blockchain:
    def __init__(self):
        self.chain: list[Block] = []
        self.mempool: list[Transaction] = []
        self.create_genesis_block()

    def create_genesis_block(self):
        genesis = Block(
            index=0,
            previous_hash="0",
            timestamp=time.time(),
            transactions=[],
            nonce=0,
            hash="GENESIS",
        )
        self.chain.append(genesis)

    def add_transaction(self, tx: Transaction):
        self.mempool.append(tx)

    def compute_hash(self, block: Block) -> str:
        block_data = json.dumps(
            {
                "index": block.index,
                "previous_hash": block.previous_hash,
                "timestamp": block.timestamp,
                "transactions": [tx.to_dict() for tx in block.transactions],
                "nonce": block.nonce,
            },
            sort_keys=True,
        ).encode()
        return hashlib.sha256(block_data).hexdigest()

    def mine_block(self) -> Block | None:
        if not self.mempool:
            return None

        new_block = Block(
            index=len(self.chain),
            previous_hash=self.chain[-1].hash,
            timestamp=time.time(),
            transactions=self.mempool.copy(),
            nonce=0,
            hash="",
        )

        # Simple POW (difficulty '000' prefix)
        while True:
            new_hash = self.compute_hash(new_block)
            if new_hash.startswith("000"):
                new_block.hash = new_hash
                break
            new_block.nonce += 1

        self.chain.append(new_block)
        self.mempool.clear()
        return new_block


# ---------------------------- P2P NODE ----------------------------

class P2PNode:
    def __init__(self, host: str, port: int, peers: list[str]):
        # Use host "0.0.0.0" if you want server to bind to all interfaces.
        self.host = host
        self.port = port
        self.peers = peers
        self.connections: Set[websockets.WebSocketClientProtocol] = set()
        self.blockchain = Blockchain()
        self.public_key, self.private_key = generate_keypair()
        # lock for connection set mutation
        self._conn_lock = asyncio.Lock()

    async def handler(self, websocket, path):
        """Handler for incoming connections (server side)."""
        async with self._conn_lock:
            self.connections.add(websocket)
        print(f"🔥 Incoming peer connected: {getattr(websocket, 'remote_address', websocket)}")

        try:
            async for message in websocket:
                try:
                    data = json.loads(message)
                except Exception:
                    print("⚠️ Received non-json message.")
                    continue
                await self.handle_message(data)
        except websockets.ConnectionClosedOK:
            pass
        except Exception as e:
            print("⚠️ Exception in handler:", e)
            traceback.print_exc()
        finally:
            async with self._conn_lock:
                if websocket in self.connections:
                    self.connections.remove(websocket)
            print("❌ Peer disconnected (server side).")

    async def connect_to_peers(self, retry=5, delay=0.6):
        """Try to connect to known peers with retries."""
        for peer in self.peers:
            connected = False
            for attempt in range(retry):
                try:
                    # ssl=None avoids some windows/ssl auto-detection quirks for ws://
                    ws = await websockets.connect(peer, ping_interval=None, ssl=None)
                    async with self._conn_lock:
                        self.connections.add(ws)
                    print(f"🔌 Connected to peer {peer}")
                    # start background listener for this outbound socket
                    asyncio.create_task(self.listen_peer(ws, peer))
                    connected = True
                    break
                except Exception as e:
                    if attempt == 0:
                        print(f"⚠️ Could not connect to peer {peer}: {e}")
                    # small delay before retry
                    await asyncio.sleep(delay)
            if not connected:
                print(f"⚠️ Failed to connect to {peer} after {retry} attempts.")

    async def listen_peer(self, ws, peer_name="<peer>"):
        """Read loop for outbound connections created by connect_to_peers."""
        try:
            async for message in ws:
                try:
                    data = json.loads(message)
                except Exception:
                    print("⚠️ Received non-json from peer.")
                    continue
                await self.handle_message(data)
        except websockets.ConnectionClosedOK:
            pass
        except Exception as e:
            print(f"⚠️ listen_peer error for {peer_name}: {e}")
        finally:
            async with self._conn_lock:
                if ws in self.connections:
                    self.connections.remove(ws)
            print(f"💔 Outbound peer connection closed: {peer_name}")

    async def safe_send(self, ws, msg: str):
        """Send and remove dead peers on failure."""
        try:
            await ws.send(msg)
            return True
        except Exception as e:
            print(f"⚠️ Send failed: {e}")
            try:
                await ws.close()
            except Exception:
                pass
            async with self._conn_lock:
                if ws in self.connections:
                    self.connections.remove(ws)
            return False

    async def broadcast(self, data: dict):
        """Broadcast message to all known connections (inbound and outbound)."""
        async with self._conn_lock:
            targets = list(self.connections)
        if not targets:
            print("⚠️ No peers to broadcast.")
            return

        msg = json.dumps(data)
        # run sends concurrently but resilient to failures
        await asyncio.gather(*(self.safe_send(ws, msg) for ws in targets), return_exceptions=True)
        # note: we don't print successful sends here to avoid spamming

    async def handle_message(self, data: dict):
        t = data.get("type")
        if t == "transaction":
            try:
                tx = Transaction(**data["tx"])
                self.blockchain.add_transaction(tx)
                print("📨 Received transaction (added to mempool).")
            except Exception as e:
                print("⚠️ Bad transaction format:", e)

        elif t == "block":
            try:
                block_dict = data["block"]
                # Rebuild block without trusting provided hash; recompute and verify
                blk = Block(
                    index=block_dict["index"],
                    previous_hash=block_dict["previous_hash"],
                    timestamp=block_dict["timestamp"],
                    transactions=[Transaction(**tx) for tx in block_dict["transactions"]],
                    nonce=block_dict["nonce"],
                    hash=""  # will be computed below
                )
                computed = self.blockchain.compute_hash(blk)
                if computed != block_dict["hash"]:
                    print("🚫 Received block rejected: hash mismatch.")
                    return

                # verify previous_hash
                last = self.blockchain.chain[-1]
                if blk.previous_hash != last.hash:
                    print("⚠️ Received block rejected: previous hash mismatch. Request sync (not implemented).")
                    return

                # set computed hash and append
                blk.hash = computed
                self.blockchain.chain.append(blk)
                # remove transactions included from mempool (simple filtering by equality)
                txs_in_block = [tx.to_dict() for tx in blk.transactions]
                self.blockchain.mempool = [m for m in self.blockchain.mempool if m.to_dict() not in txs_in_block]
                print(f"🧱 Received block {blk.index} and appended to local chain.")
            except Exception as e:
                print("⚠️ Error handling incoming block:", e)
                traceback.print_exc()
        else:
            print("⚠️ Unknown message type:", t)

    # ------------------------ REPL ------------------------

    async def repl(self):
        print("Start REPL (tx, mine, chain, mempool, peers, keys, exit)")
        loop = asyncio.get_event_loop()
        while True:
            # use executor for blocking input() so we don't block event loop
            cmd_line = await loop.run_in_executor(None, input, ">> ")
            parts = cmd_line.strip().split()
            if not parts:
                continue

            cmd = parts[0]

            if cmd == "keys":
                print("Public key:", self.public_key)
                print("Private key:", self.private_key)

            elif cmd == "tx":
                if len(parts) != 3:
                    print("Usage: tx <recipient_pub_hex> <amount>")
                    continue
                recipient = parts[1]
                try:
                    amount = int(parts[2])
                except ValueError:
                    print("Amount must be an integer.")
                    continue

                tx = Transaction(
                    sender=self.public_key,
                    recipient=recipient,
                    amount=amount,
                    timestamp=time.time(),
                )

                self.blockchain.add_transaction(tx)
                await self.broadcast({"type": "transaction", "tx": tx.to_dict()})
                print("✅ Transaction broadcasted.")

            elif cmd == "mine":
                block = self.blockchain.mine_block()
                if not block:
                    print("⚠️ Nothing to mine.")
                    continue
                # broadcast block using block dict (transactions as dicts)
                block_dict = {
                    "index": block.index,
                    "previous_hash": block.previous_hash,
                    "timestamp": block.timestamp,
                    "transactions": [tx.to_dict() for tx in block.transactions],
                    "nonce": block.nonce,
                    "hash": block.hash,
                }
                await self.broadcast({"type": "block", "block": block_dict})
                print(f"🏆 Mined block {block.index} | hash={block.hash[:12]}...")

            elif cmd == "chain":
                print(json.dumps([asdict(b) for b in self.blockchain.chain], indent=2))

            elif cmd == "mempool":
                print([tx.to_dict() for tx in self.blockchain.mempool])

            elif cmd == "peers":
                async with self._conn_lock:
                    peers_list = [getattr(p, "remote_address", str(p)) for p in self.connections]
                print(peers_list)

            elif cmd == "exit":
                print("🔻 Shutting down.")
                async with self._conn_lock:
                    for ws in list(self.connections):
                        try:
                            await ws.close()
                        except Exception:
                            pass
                return

            else:
                print("Unknown command.")

# --------------------------------------------------------------

async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1", help="Host to bind server on (use 0.0.0.0 for all interfaces)")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--peers", nargs="*", default=[])
    args = parser.parse_args()

    node = P2PNode(args.host, args.port, args.peers)

    # start server: pass ping args to avoid aggressive pings/timeouts on Windows
    server = await websockets.serve(node.handler, node.host, node.port, ping_interval=None, ping_timeout=None)
    print(f"✅ Node running at ws://{node.host}:{node.port}")

    # tiny wait so OS finishes binding the socket
    await asyncio.sleep(0.15)

    # try connecting to peers (with retries inside)
    await node.connect_to_peers()

    # start repl (this runs until user exits)
    await node.repl()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("Interrupted.")
