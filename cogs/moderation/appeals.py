"""Ban appeals through Discord: a button in the ban DM opens a form, the appeal
goes to the server's appeals channel, and a moderator accepts (unban) or denies.

Buttons are DynamicItems keyed by ids in their custom_id, so they keep working
after restarts without storing views.
"""

import logging
from contextlib import suppress

import discord

from . import cases

log = logging.getLogger(__name__)
NONE = discord.AllowedMentions.none()


async def open_ban_case(pool, guild_id: int, user_id: int):
    rows = await cases.for_target(pool, guild_id, user_id, "ban", active_only=True, limit=1)
    return rows[0] if rows else None


class AppealButton(
    discord.ui.DynamicItem[discord.ui.Button], template=r"appeal:(?P<g>\d+):(?P<u>\d+)"
):
    """In the ban DM. Only the banned user can use it."""

    def __init__(self, guild_id: int, user_id: int):
        super().__init__(
            discord.ui.Button(
                label="Appeal this ban",
                style=discord.ButtonStyle.primary,
                custom_id=f"appeal:{guild_id}:{user_id}",
            )
        )
        self.guild_id, self.user_id = guild_id, user_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["g"]), int(match["u"]))

    async def callback(self, interaction: discord.Interaction):
        bot = interaction.client
        if interaction.user.id != self.user_id:
            return await interaction.response.send_message(
                "This isn't your appeal.", ephemeral=True
            )
        guild = bot.get_guild(self.guild_id)
        channel_id = guild and await bot.settings.get(guild.id, "appeal_channel_id")
        if not guild or not guild.get_channel(channel_id or 0):
            return await interaction.response.send_message(
                "That server isn't taking appeals right now.", ephemeral=True
            )
        case = await open_ban_case(bot.pool, guild.id, self.user_id)
        if case is None:
            return await interaction.response.send_message(
                "You're not banned there anymore.", ephemeral=True
            )
        if await bot.pool.fetchval(
            "SELECT 1 FROM appeals WHERE guild_id = $1 AND case_id = $2", guild.id, case["case_id"]
        ):
            return await interaction.response.send_message(
                "You've already appealed this ban.", ephemeral=True
            )
        await interaction.response.send_modal(AppealForm(guild, case["case_id"]))


class AppealForm(discord.ui.Modal, title="Ban appeal"):
    text = discord.ui.TextInput(
        label="Why should you be unbanned?",
        style=discord.TextStyle.paragraph,
        min_length=20,
        max_length=1500,
    )

    def __init__(self, guild: discord.Guild, case_id: int):
        super().__init__()
        self.guild, self.case_id = guild, case_id

    async def on_submit(self, interaction: discord.Interaction):
        bot = interaction.client
        appeal_id = await bot.pool.fetchval(
            "INSERT INTO appeals (guild_id, case_id, user_id, text) VALUES ($1, $2, $3, $4)"
            " ON CONFLICT (guild_id, case_id) DO NOTHING RETURNING id",
            self.guild.id, self.case_id, interaction.user.id, self.text.value,
        )  # fmt: skip
        if appeal_id is None:
            return await interaction.response.send_message(
                "You've already appealed this ban.", ephemeral=True
            )
        channel = self.guild.get_channel(
            await bot.settings.get(self.guild.id, "appeal_channel_id") or 0
        )
        case = await cases.get(bot.pool, self.guild.id, self.case_id)
        e = discord.Embed(
            title=f"Appeal #{appeal_id} · case #{self.case_id}", color=discord.Color.blurple()
        )
        e.add_field(name="User", value=f"{interaction.user} (`{interaction.user.id}`)")
        e.add_field(name="Ban reason", value=(case and case["reason"]) or "No reason given")
        e.add_field(name="Appeal", value=self.text.value, inline=False)
        view = discord.ui.View(timeout=None)
        view.add_item(AppealDecision(appeal_id, "accept"))
        view.add_item(AppealDecision(appeal_id, "deny"))
        try:
            await channel.send(embed=e, view=view, allowed_mentions=NONE)
        except (AttributeError, discord.HTTPException):
            await bot.pool.execute("DELETE FROM appeals WHERE id = $1", appeal_id)
            return await interaction.response.send_message(
                "Your appeal couldn't be delivered. Try again later.", ephemeral=True
            )
        await interaction.response.send_message(
            "Your appeal was sent to the moderators.", ephemeral=True
        )


class AppealDecision(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"appealdecide:(?P<id>\d+):(?P<d>accept|deny)",
):
    """In the appeals channel. Needs Ban Members."""

    def __init__(self, appeal_id: int, decision: str):
        accept = decision == "accept"
        super().__init__(
            discord.ui.Button(
                label="Accept (unban)" if accept else "Deny",
                style=discord.ButtonStyle.green if accept else discord.ButtonStyle.red,
                custom_id=f"appealdecide:{appeal_id}:{decision}",
            )
        )
        self.appeal_id, self.decision = appeal_id, decision

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]), match["d"])

    async def callback(self, interaction: discord.Interaction):
        bot = interaction.client
        member = interaction.user
        if not isinstance(member, discord.Member) or not member.guild_permissions.ban_members:
            return await interaction.response.send_message("You need Ban Members.", ephemeral=True)
        status = "accepted" if self.decision == "accept" else "denied"
        # Claim the appeal atomically so two moderators can't both decide it.
        appeal = await bot.pool.fetchrow(
            "UPDATE appeals SET status = $3, decided_by = $4, decided_at = now()"
            " WHERE id = $1 AND guild_id = $2 AND status = 'open' RETURNING *",
            self.appeal_id, member.guild.id, status, member.id,
        )  # fmt: skip
        if appeal is None:
            return await interaction.response.send_message("Already decided.", ephemeral=True)

        guild, user = member.guild, discord.Object(appeal["user_id"])
        note = f"Appeal #{appeal['id']} {status} by {member}"
        if status == "accepted":
            with suppress(discord.NotFound):  # unbanned by hand meanwhile
                await guild.unban(user, reason=note)
            await cases.deactivate(bot.pool, guild.id, appeal["user_id"], "ban")
            mod = bot.get_cog("Moderation")
            if mod:
                await mod.log(guild, "unban", appeal["user_id"], member.id, note)
        target = bot.get_user(appeal["user_id"]) or await bot.fetch_user(appeal["user_id"])
        with suppress(discord.HTTPException):
            await target.send(f"Your appeal to **{guild}** was {status}.")

        embed = interaction.message.embeds[0] if interaction.message.embeds else discord.Embed()
        embed.color = discord.Color.green() if status == "accepted" else discord.Color.red()
        embed.set_footer(text=f"{status.title()} by {member}")
        await interaction.response.edit_message(embed=embed, view=None)


def ban_dm_view(guild_id: int, user_id: int) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(AppealButton(guild_id, user_id))
    return view
