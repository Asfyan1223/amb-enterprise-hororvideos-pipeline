"""
discord_bridge.py — AMB ENTERPRISE Pipeline
Discord bot that:
  1. Sends the generated video title to a target channel.
  2. Listens for a reply containing an image attachment.
  3. Downloads the thumbnail image and fires an on_thumbnail_received callback.

The bot runs in a background asyncio thread to avoid blocking the GUI.
"""

import asyncio
import os
import threading
from typing import Callable, Optional

try:
    import discord
    from discord.ext import commands
except ImportError:
    discord = None
    commands = None


# ---------------------------------------------------------------------------
# Bot definition
# ---------------------------------------------------------------------------

class _ThumbnailBot:
    """Internal Discord bot class. Use DiscordBridge as the public interface."""

    def __init__(
        self,
        token: str,
        channel_id: int,
        on_thumbnail_received: Callable[[str], None],
        output_dir: str = "output/thumbnails",
        log: Optional[Callable[[str], None]] = None,
    ):
        if discord is None:
            raise RuntimeError("discord.py is not installed. Run dependencies.py first.")

        self.token = token
        self.channel_id = channel_id
        self.on_thumbnail_received = on_thumbnail_received
        self.output_dir = output_dir
        self.log = log or print

        # State
        self._waiting_for_thumbnail = False
        self._sent_message_id: Optional[int] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._client: Optional[discord.Client] = None
        self.current_title = ""

    def _build_client(self) -> "discord.Client":
        intents = discord.Intents.default()
        intents.message_content = True
        intents.messages = True
        client = discord.Client(intents=intents)

        @client.event
        async def on_ready():
            self.log(f"[DISCORD] Bot connected as {client.user} (ID: {client.user.id})")

        @client.event
        async def on_message(message: "discord.Message"):
            # Ignore messages from the bot itself
            if message.author == client.user:
                return

            # Only listen in our target channel
            if message.channel.id != self.channel_id:
                return

            # Check if we're waiting for a thumbnail
            if not self._waiting_for_thumbnail:
                return

            # Check for image attachments
            image_attachments = [
                a for a in message.attachments
                if a.content_type and a.content_type.startswith("image/")
            ]

            if not image_attachments:
                self.log("[DISCORD] Reply received but no image attachment found. Still waiting...")
                return

            attachment = image_attachments[0]
            self.log(f"[DISCORD] Thumbnail received: {attachment.filename} ({attachment.content_type})")

            # Download the image using title slug
            os.makedirs(self.output_dir, exist_ok=True)
            if self.current_title:
                from main import _safe_title
                safe = _safe_title(self.current_title).replace(" ", "_")
                ext = os.path.splitext(attachment.filename)[1] or ".png"
                save_path = os.path.abspath(os.path.join(self.output_dir, f"{safe}{ext}"))
            else:
                save_path = os.path.abspath(os.path.join(self.output_dir, attachment.filename))

            await attachment.save(save_path)
            self.log(f"[DISCORD] Thumbnail saved to: {save_path}")

            self._waiting_for_thumbnail = False

            # Fire callback in a thread-safe way (GUI may be on main thread)
            threading.Thread(
                target=self.on_thumbnail_received,
                args=(save_path,),
                daemon=True,
            ).start()

        return client

    async def _check_history_for_thumbnail(self, title: str) -> Optional[str]:
        """
        Scan recent channel history.
        1. Find bot's own embed message for this video title.
        2. Find any subsequent message that replies to it or follows it containing an image.
        3. If found, download the image, save it using title slug, and return path.
        """
        channel = self._client.get_channel(self.channel_id)
        if channel is None:
            channel = await self._client.fetch_channel(self.channel_id)

        bot_msg = None
        # Scan last 100 messages
        async for message in channel.history(limit=100):
            if message.author == self._client.user and message.embeds:
                embed = message.embeds[0]
                if embed.title == "🎬 New Horror Video Ready" and title in (embed.description or ""):
                    bot_msg = message
                    break

        if bot_msg is None:
            return None

        # Find a reply to bot_msg
        reply_msg = None
        async for message in channel.history(limit=50, after=bot_msg):
            if message.author == self._client.user:
                continue
            if message.reference and message.reference.message_id == bot_msg.id:
                image_attachments = [
                    a for a in message.attachments
                    if a.content_type and a.content_type.startswith("image/")
                ]
                if image_attachments:
                    reply_msg = message
                    break
        
        # Fallback: search for any message containing an image from another user within 10 messages after
        if reply_msg is None:
            async for message in channel.history(limit=10, after=bot_msg):
                if message.author == self._client.user:
                    continue
                image_attachments = [
                    a for a in message.attachments
                    if a.content_type and a.content_type.startswith("image/")
                ]
                if image_attachments:
                    reply_msg = message
                    break

        if reply_msg:
            attachment = [
                a for a in reply_msg.attachments
                if a.content_type and a.content_type.startswith("image/")
            ][0]
            self.log(f"[DISCORD] Found existing thumbnail reply in history: {attachment.filename}")
            
            os.makedirs(self.output_dir, exist_ok=True)
            from main import _safe_title
            safe = _safe_title(title).replace(" ", "_")
            ext = os.path.splitext(attachment.filename)[1] or ".png"
            save_path = os.path.abspath(os.path.join(self.output_dir, f"{safe}{ext}"))
            await attachment.save(save_path)
            self.log(f"[DISCORD] History thumbnail saved to: {save_path}")
            return save_path

        return None

    async def _send_title_async(self, title: str):
        self.current_title = title

        # Check history first
        self.log(f"[DISCORD] Checking channel history for existing thumbnail...")
        history_path = await self._check_history_for_thumbnail(title)
        if history_path:
            self.log(f"[DISCORD] Using thumbnail found in history.")
            threading.Thread(
                target=self.on_thumbnail_received,
                args=(history_path,),
                daemon=True,
            ).start()
            return

        channel = self._client.get_channel(self.channel_id)
        if channel is None:
            channel = await self._client.fetch_channel(self.channel_id)

        embed = discord.Embed(
            title="🎬 New Horror Video Ready",
            description=f"**{title}**",
            color=0x8B0000,  # Dark red
        )
        embed.set_footer(text="AMB ENTERPRISE Pipeline — Reply with a thumbnail image to continue assembly.")

        msg = await channel.send(embed=embed)
        self._sent_message_id = msg.id
        self._waiting_for_thumbnail = True
        self.log(f"[DISCORD] Title sent to channel {self.channel_id}. Waiting for thumbnail reply...")

    def send_title(self, title: str):
        """Send the video title embed. Must be called after the bot is started."""
        self.current_title = title
        if self._loop is None or self._client is None:
            raise RuntimeError("Bot is not running. Call start() first.")
        asyncio.run_coroutine_threadsafe(
            self._send_title_async(title),
            self._loop,
        )

    def start(self):
        """Start the bot in a background thread. Non-blocking."""
        self._client = self._build_client()

        def _run():
            self._loop = asyncio.new_event_loop()
            asyncio.set_event_loop(self._loop)
            self._loop.run_until_complete(self._client.start(self.token))

        thread = threading.Thread(target=_run, daemon=True, name="DiscordBotThread")
        thread.start()
        self.log("[DISCORD] Bot thread started.")

    def stop(self):
        """Gracefully disconnect the bot."""
        if self._loop and self._client:
            asyncio.run_coroutine_threadsafe(self._client.close(), self._loop)
            self.log("[DISCORD] Bot disconnected.")


# ---------------------------------------------------------------------------
# Public interface
# ---------------------------------------------------------------------------

class DiscordBridge:
    """
    Public interface for the Discord thumbnail pipeline.

    Usage:
        bridge = DiscordBridge(token, channel_id, output_dir)
        bridge.start()
        bridge.send_title("My Horror Video Title", on_thumbnail_received=callback)
        # When a user replies with an image, callback(path) is fired automatically.
        bridge.stop()
    """

    def __init__(
        self,
        token: str,
        channel_id: int,
        output_dir: str = "output/thumbnails",
        log: Optional[Callable[[str], None]] = None,
    ):
        self.token = token
        self.channel_id = channel_id
        self.output_dir = output_dir
        self.log = log or print
        self._bot: Optional[_ThumbnailBot] = None

    def start(self):
        """Connect the Discord bot (non-blocking)."""
        # Placeholder: bot will be initialized when send_title is called
        # so we have the callback available.
        self.log("[DISCORD] Bridge initialized. Bot will start on first send_title() call.")

    def send_title(
        self,
        title: str,
        on_thumbnail_received: Callable[[str], None],
    ):
        """
        Send the video title and start listening for a thumbnail reply.

        Args:
            title:                  The YouTube video title.
            on_thumbnail_received:  Callback(path: str) fired when thumbnail is downloaded.
        """
        if self._bot is None:
            self._bot = _ThumbnailBot(
                token=self.token,
                channel_id=self.channel_id,
                on_thumbnail_received=on_thumbnail_received,
                output_dir=self.output_dir,
                log=self.log,
            )
            self._bot.start()

            # Give the bot a moment to connect before sending
            import time
            self.log("[DISCORD] Waiting for bot to connect...")
            time.sleep(5)

        self._bot.send_title(title)

    def stop(self):
        """Disconnect the bot."""
        if self._bot:
            self._bot.stop()


# ---------------------------------------------------------------------------
# Module-level convenience
# ---------------------------------------------------------------------------

def send_title_and_wait(
    title: str,
    token: str,
    channel_id: int,
    on_thumbnail_received: Callable[[str], None],
    output_dir: str = "output/thumbnails",
    log: Optional[Callable[[str], None]] = None,
):
    """
    Convenience function: creates a DiscordBridge, sends the title,
    and registers the thumbnail callback.
    """
    bridge = DiscordBridge(
        token=token,
        channel_id=channel_id,
        output_dir=output_dir,
        log=log,
    )
    bridge.send_title(title, on_thumbnail_received=on_thumbnail_received)
    return bridge  # Caller must call bridge.stop() when done


if __name__ == "__main__":
    import json
    import os
    import time
    from dotenv import load_dotenv
    load_dotenv()

    settings_path = os.path.join(os.path.dirname(__file__), "config", "settings.json")
    with open(settings_path) as f:
        cfg = json.load(f)

    token = os.getenv("DISCORD_TOKEN", "")

    def on_thumb(path):
        print(f"[TEST] Thumbnail downloaded: {path}")

    bridge = send_title_and_wait(
        title="The House That Whispers Back",
        token=token,
        channel_id=int(cfg["discord_channel_id"]),
        on_thumbnail_received=on_thumb,
    )

    print("Waiting 60 seconds for a reply...")
    time.sleep(60)
    bridge.stop()
