# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
"""Lavalink connection supervisor.

Owns the reconnect loop for all configured nodes. Exposes a single async
entry point — `start()` — that schedules the watcher task and returns.
The watcher reconnects dropped nodes with exponential backoff and
health-checks connected nodes every 30s.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any, Optional

import fluxwave
from fluxwave import Node, NodeStatus

from bot.slug.compat import log
from bot.slug.compat import LAVALINK

if TYPE_CHECKING:
    from bot.slug.compat import Slug


class LavalinkManager:
    min_delay: int = 5
    max_delay: int = 60
    health_interval: int = 30

    def __init__(self, bot: "Slug") -> None:
        self.bot = bot
        self.pool: fluxwave.NodePool = bot.flux
        self._task: Optional[asyncio.Task] = None
        self._stop = asyncio.Event()

    @staticmethod
    def _uri(cfg: dict) -> str:
        scheme = "https" if cfg.get("secure", False) else "http"
        return f"{scheme}://{cfg['host']}:{cfg['port']}"

    async def start(self) -> None:
        if self._task and not self._task.done():
            return
        self._stop.clear()
        self._task = asyncio.create_task(self._watch(), name="lavalink-watcher")
        self._task.add_done_callback(self._on_done)
        log.info("[lavalink] watcher started")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
        for identifier, node in list(self.pool.nodes.items()):
            try:
                await node.close()
            except Exception:
                pass
            self.pool._nodes.pop(identifier, None)

    def _on_done(self, task: asyncio.Task) -> None:
        if task.cancelled():
            return
        if exc := task.exception():
            log.error(f"[lavalink] watcher died: {type(exc).__name__}: {exc}")

    def status(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for cfg in LAVALINK.NODES:
            identifier = cfg["identifier"]
            node = self.pool.nodes.get(identifier)
            stats = getattr(node, "stats", None) if node else None
            connected = bool(node and node.status is NodeStatus.CONNECTED)
            out.append(
                {
                    "identifier": identifier,
                    "host": cfg["host"],
                    "port": cfg["port"],
                    "connected": connected,
                    "players": getattr(stats, "playing_players", 0) or 0,
                    "total_players": getattr(stats, "players", 0) or 0,
                    "memory_used_mb": round((stats.memory.used or 0) / 1024 / 1024, 1)
                    if stats
                    else 0,
                    "cpu_load": round((stats.cpu.lavalink_load or 0) * 100, 1) if stats else 0,
                }
            )
        return out

    async def reconnect(self, identifier: Optional[str] = None) -> dict[str, bool]:
        """Force reconnect. If `identifier` is None, reconnects every node."""
        targets = (
            [cfg for cfg in LAVALINK.NODES if cfg["identifier"] == identifier]
            if identifier
            else LAVALINK.NODES
        )
        results: dict[str, bool] = {}
        for cfg in targets:
            name = cfg["identifier"]
            existing = self.pool.nodes.get(name)
            if existing:
                try:
                    await existing.close()
                except Exception:
                    pass
                self.pool._nodes.pop(name, None)
            results[name] = await self._connect_one(cfg)
        return results

    async def _connect_one(self, cfg: dict) -> bool:
        name = cfg["identifier"]
        try:
            log.info(f"[lavalink] connecting {name} ({cfg['host']}:{cfg['port']})")
            node = Node(
                uri=self._uri(cfg),
                password=cfg["password"],
                user_id=self.bot.user.id,
                identifier=name,
                # Alfred: no bot.session here. That one refuses private addresses (it's for
                # user-supplied URLs), and Lavalink is on the internal Docker network.
                client_name="Alfred",
                validate_version=False,
            )
            await self.pool.connect(node)
            return True
        except Exception as exc:
            log.warning(f"[lavalink] {name} connect failed: {type(exc).__name__}: {exc}")
            self.pool._nodes.pop(name, None)
            return False

    async def _watch(self) -> None:
        await self.bot.wait_until_ready()
        delay = self.min_delay

        while not self._stop.is_set() and not self.bot.is_closed():
            all_ok = True
            for cfg in LAVALINK.NODES:
                name = cfg["identifier"]
                node = self.pool.nodes.get(name)
                if node and node.status is NodeStatus.CONNECTED:
                    continue
                all_ok = False
                if node:
                    try:
                        await node.close()
                    except Exception:
                        pass
                    self.pool._nodes.pop(name, None)
                await self._connect_one(cfg)

            if all_ok:
                delay = self.min_delay
                await asyncio.sleep(self.health_interval)
            else:
                await asyncio.sleep(delay)
                delay = min(delay * 2, self.max_delay)
