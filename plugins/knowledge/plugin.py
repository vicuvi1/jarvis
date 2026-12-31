"""Unified personal knowledge search across all local Jarvis databases, Obsidian/Markdown vaults,
and connected cloud sources (Notion, Google Drive)."""
import asyncio
import time
from pathlib import Path

from core import knowledge
from core.plugin import BasePlugin, Tool, ToolResult

SYNC_START_SECS = 45
SYNC_EVERY_SECS = 15 * 60
DEBOUNCE_SYNC_SECS = 5.0
STALE_SECS = 60
DEFAULT_LIMIT = 8
MAX_LIMIT = 15
CLOUD_SOURCES = {"notion", "drive"}


class KnowledgePlugin(BasePlugin):
    """Maintains one unified hybrid knowledge index and exposes knowledge__search / sync."""

    async def setup(self):
        knowledge.init_db(self.ctx.store)
        # Without a wait for the disk after every row: the index can be made again, and WAL keeps it whole.
        self.ctx.store.execute("PRAGMA synchronous = NORMAL")
        self.last_sync = 0.0
        self.sync_lock = asyncio.Lock()
        self.debounce_task: asyncio.Task | None = None
        self._need_vault_sync = True
        self.unsubscribe = [
            self.ctx.bus.subscribe("reply", self._on_reply),
            self.ctx.bus.subscribe("knowledge_dirty", self._on_dirty),
        ]
        self.syncing: asyncio.Task | None = asyncio.create_task(self._background_sync())

    async def teardown(self):
        for unsub in getattr(self, "unsubscribe", ()):
            unsub()
        if self.debounce_task:
            self.debounce_task.cancel()
            self.debounce_task = None
        if self.syncing:
            self.syncing.cancel()
            self.syncing = None

    async def _on_reply(self, _event=None):
        """Schedule a fast DB-only incremental sync after a reply without re-walking vaults."""
        if self.ctx.is_private():
            return
        if self.debounce_task and not self.debounce_task.done():
            return
        self.debounce_task = asyncio.create_task(self._debounced_sync())

    async def _on_dirty(self, _event=None):
        """Schedule a debounced full incremental sync when facts, notes, or vaults changed."""
        if self.ctx.is_private():
            return
        self._need_vault_sync = True
        if self.debounce_task and not self.debounce_task.done():
            return
        self.debounce_task = asyncio.create_task(self._debounced_sync())

    async def _debounced_sync(self):
        try:
            await asyncio.sleep(DEBOUNCE_SYNC_SECS)
            if not self.ctx.is_private():
                await self.sync_now()
        except asyncio.CancelledError:
            return
        except Exception as error:  # noqa: BLE001
            self.ctx.log.warning(f"Knowledge live sync failed: {type(error).__name__}")

    def vault_folders(self) -> list[Path]:
        """The folders the user chose, also one that isn't there now (a cloud drive that starts later)."""
        raw = [str(self.ctx.settings.get("vault_folder") or "")]
        mem_folder = str(self.ctx.settings.app_settings.get("plugin.memory.folder", "") or "")
        if mem_folder:
            raw.append(mem_folder)
        folders: list[Path] = []
        seen: set[Path] = set()
        for entry in raw:
            for part in entry.split(";"):
                cleaned = part.strip()
                if not cleaned:
                    continue
                path = Path(cleaned).expanduser()
                resolved = path.resolve()
                if resolved not in seen:
                    seen.add(resolved)
                    folders.append(path)
        return folders

    def _api_key(self) -> str:
        from core.settings import env_var

        return (env_var("OPENAI_API_KEY") or "").strip()

    async def sync_now(self, *, include_vaults: bool | None = None, embed: bool = True) -> knowledge.SyncStats:
        async with self.sync_lock:
            store_dir = Path(self.ctx.plugin_store_dir) if self.ctx.plugin_store_dir else None
            include_conv = bool(self.ctx.settings.get("index_conversations")) and bool(
                self.ctx.settings.app_settings.get("keep_history", True)
            )
            scan_vaults = self._need_vault_sync if include_vaults is None else include_vaults
            self._need_vault_sync = False
            stats = await asyncio.to_thread(
                knowledge.sync_local,
                self.ctx.store,
                store_dir,
                self.ctx.main_db,
                self.vault_folders() if scan_vaults else (),
                include_conv,
                include_vaults=scan_vaults,
                include_files=scan_vaults,
            )
            if embed and self.ctx.settings.get("semantic_embeddings") and (key := self._api_key()):
                try:
                    await asyncio.to_thread(knowledge.populate_embeddings, self.ctx.store, key)
                except Exception as error:  # noqa: BLE001 - optional cloud embeddings never fail sync
                    self.ctx.log.warning(f"Knowledge embeddings skipped: {type(error).__name__}")
            self.last_sync = time.monotonic()
            return stats

    def recall(self, query: str) -> str:
        """Fast synchronous local-only recall snippet for pre-turn context injection."""
        if self.ctx.is_private() or not query:
            return ""
        return knowledge.relevant_context(self.ctx.store, query)

    async def _background_sync(self):
        try:
            await asyncio.sleep(SYNC_START_SECS)
            while True:
                if not self.ctx.is_private():
                    try:
                        self._need_vault_sync = True
                        await self.sync_now()
                    except Exception as error:  # noqa: BLE001
                        self.ctx.log.warning(f"Knowledge background sync failed: {type(error).__name__}")
                await asyncio.sleep(SYNC_EVERY_SECS)
        except asyncio.CancelledError:
            return

    def tools(self) -> list[Tool]:
        return [
            Tool(
                name="search",
                description=(
                    "Search across all of the user's personal knowledge in one call: memories, notes, "
                    "projects, people, meetings, journal, goals, past conversations, indexed local "
                    "files, Obsidian/Markdown vault, plus connected Notion and Google Drive. "
                    "Optional sources filter: memory, note, project, person, meeting, journal, goal, "
                    "conversation, file, obsidian, notion, drive."
                ),
                input_schema={
                    "type": "object",
                    "required": ["query"],
                    "properties": {
                        "query": {"type": "string", "minLength": 1, "maxLength": 300},
                        "sources": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Optional list of source names to restrict the search.",
                        },
                        "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIMIT, "default": DEFAULT_LIMIT},
                        "include_cloud": {
                            "type": "boolean",
                            "default": True,
                            "description": "Also check connected Notion and Google Drive when available.",
                        },
                    },
                },
                handler=self.search_tool,
            ),
            Tool(
                name="sync",
                description="Refresh the unified personal knowledge index from all local stores and vaults now.",
                input_schema={"type": "object", "properties": {}},
                handler=self.sync_tool,
            ),
        ]

    async def _search_cloud(self, query: str, wanted: set[str] | None) -> list[tuple[str, str]]:
        if not (self.ctx.run_tool and self.ctx.safe_tools):
            return []
        available = self.ctx.safe_tools()
        tasks: list[tuple[str, asyncio.Future | asyncio.Task]] = []
        if (not wanted or "notion" in wanted) and "notion__search" in available:
            tasks.append(("notion", asyncio.create_task(
                self.ctx.run_tool("notion__search", {"query": query, "limit": 3, "background": True})
            )))
        if (not wanted or "drive" in wanted) and "google__drive_search" in available:
            tasks.append(("drive", asyncio.create_task(
                self.ctx.run_tool("google__drive_search", {"query": query, "limit": 3, "background": True})
            )))
        found: list[tuple[str, str]] = []
        for source, task in tasks:
            try:
                result = await task
            except Exception as error:  # noqa: BLE001
                self.ctx.log.warning(f"Knowledge {source} search skipped: {type(error).__name__}")
                continue
            if not result.is_error and not result.empty and result.content.strip():
                found.append((source, result.content.strip()))
        return found

    async def search_tool(self, args: dict) -> ToolResult:
        if self.ctx.is_private():
            return ToolResult("Personal knowledge search is paused in private mode.", is_error=True)
        query = str(args.get("query") or "").strip()
        if not query:
            return ToolResult("Tell me what to search for.", is_error=True)

        if self.last_sync == 0.0:
            await self.sync_now(include_vaults=True, embed=False)
        elif time.monotonic() - self.last_sync > STALE_SECS and not self.sync_lock.locked():
            self._need_vault_sync = True
            asyncio.create_task(self.sync_now())

        raw_sources = args.get("sources") or []
        wanted = {str(s).strip().lower() for s in raw_sources if str(s).strip()} or None
        local_sources = sorted(wanted - CLOUD_SOURCES) if wanted else None
        limit = max(1, min(int(args.get("limit") or DEFAULT_LIMIT), MAX_LIMIT))

        q_emb = None
        if self.ctx.settings.get("semantic_embeddings") and (key := self._api_key()):
            try:
                vecs = await asyncio.to_thread(knowledge.embed_texts, [query], key)
                q_emb = vecs[0] if vecs else None
            except Exception:  # noqa: BLE001
                q_emb = None

        hits: list[knowledge.Hit] = []
        if wanted is None or local_sources:
            hits = await asyncio.to_thread(
                knowledge.search, self.ctx.store, query, local_sources, limit, q_emb
            )

        cloud_hits: list[tuple[str, str]] = []
        if args.get("include_cloud", True) and (wanted is None or wanted & CLOUD_SOURCES):
            cloud_hits = await self._search_cloud(query, wanted)

        if not hits and not cloud_hits:
            return ToolResult("Nothing found in your personal knowledge for that.", empty=True)

        lines: list[str] = []
        has_untrusted = bool(cloud_hits)
        for hit in hits:
            if hit.trust != "trusted":
                has_untrusted = True
            where = f" ({hit.uri})" if hit.uri and not hit.uri.startswith("jarvis://") else ""
            lines.append(f"[{hit.source}] {hit.title}{where}\n{hit.snippet}")
        for source, text in cloud_hits:
            lines.append(f"[{source}]\n{text}")

        return ToolResult("\n\n".join(lines), untrusted=has_untrusted)

    async def sync_tool(self, args: dict) -> ToolResult:
        if self.ctx.is_private():
            return ToolResult("Knowledge indexing is paused in private mode.", is_error=True)
        stats = await self.sync_now()
        return ToolResult(
            f"Knowledge index updated: {stats.total} items indexed "
            f"({stats.added} added, {stats.updated} updated, {stats.removed} removed)."
        )
