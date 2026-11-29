# Copied from slug (https://github.com/slug-discord/slug), MIT License,
# Copyright (c) 2026 slug. Imports adapted to Alfred.
from __future__ import annotations

import asyncio
import discord
from discord import (
    Embed,
    Interaction,
    app_commands,
)
from discord.ui import (
    Button,
    Modal,
    TextInput,
    View,
    button,
)

from bot.slug.compat import colors
from bot.slug.compat import COLORS, EMOJIS


choice = [app_commands.Choice(name=k, value=k) for k in list(colors.keys())[:22]] + [
    app_commands.Choice(
        name="random",
        value="random",
    ),
    app_commands.Choice(
        name="blurple",
        value="blurple",
    ),
    app_commands.Choice(
        name="invisible",
        value="invisible",
    ),
]


async def color_autocomplete(interaction, current: str) -> list[app_commands.Choice[str]]:
    options = list(colors.keys()) + ["random", "blurple", "invisible"]
    matches = [opt for opt in options if current.lower() in opt.lower()]
    if not matches and current:
        matches = [current]
    return [app_commands.Choice(name=m, value=m) for m in matches[:25]]


emoji_types = [
    app_commands.Choice(name="neutral", value="neutral"),
    app_commands.Choice(name="warn", value="warn"),
    app_commands.Choice(name="error", value="error"),
    app_commands.Choice(name="success", value="success"),
]

language_choices = [
    app_commands.Choice(name="English", value="en-US"),
    app_commands.Choice(name="العربية (Arabic)", value="ar-SA"),
    app_commands.Choice(name="العربية (Arabic Romanized)", value="ar-Latn"),
    app_commands.Choice(name="Español (Spanish)", value="es-Latn"),
    app_commands.Choice(name="Română (Romanian)", value="ro-RO"),
    app_commands.Choice(name="Tagalog", value="tl-PH"),
    app_commands.Choice(name="हिन्दी (Hindi)", value="hi-IN"),
    app_commands.Choice(name="اردو (Urdu)", value="ur-PK"),
    app_commands.Choice(name="Français (French)", value="fr-FR"),
    app_commands.Choice(name="日本語 (Japanese)", value="ja-JP"),
    app_commands.Choice(name="中文 (Chinese)", value="zh-CN"),
    app_commands.Choice(name="한국어 (Korean)", value="ko-KR"),
    app_commands.Choice(name="Deutsch (German)", value="de-DE"),
]


def _extract_invite_code(link_or_code: str) -> str:
    s = link_or_code.strip().split("?")[0].split("#")[0]
    if "/" in s:
        s = s.rstrip("/").split("/")[-1]
    return s


class RevokeSingleModal(Modal):
    def __init__(
        self,
        author_id: int,
    ) -> None:
        super().__init__(
            title="Revoke Single Invite",
        )
        self.author_id = author_id
        self.invite_input = TextInput(
            label="Invite Link or Code",
            placeholder="https://discord.gg/code or unique code",
            required=True,
            max_length=200,
        )
        self.add_item(
            self.invite_input,
        )

    async def on_submit(
        self,
        interaction: Interaction,
    ) -> None:
        await interaction.response.defer(ephemeral=True)
        if interaction.user.id != self.author_id:
            return await interaction.followup.send(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: You are not authorized to use this modal.",
                    color=COLORS.WARN,
                ),
                ephemeral=True,
            )

        code = _extract_invite_code(
            self.invite_input.value,
        )

        if not code:
            return await interaction.followup.send(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: Invalid invite link or code provided.",
                    color=COLORS.WARN,
                ),
                ephemeral=True,
            )

        guild = interaction.guild
        if not guild:
            return await interaction.followup.send(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: This action can only be executed within a server.",
                    color=COLORS.WARN,
                ),
                ephemeral=True,
            )

        try:
            inv = await interaction.client.fetch_invite(code)
            if not inv.guild or inv.guild.id != guild.id:
                return await interaction.followup.send(
                    embed=Embed(
                        description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: Invite `{code}` does not belong to this server.",
                        color=COLORS.WARN,
                    ),
                    ephemeral=True,
                )

            await inv.delete(
                reason=f"Invite revoked by {interaction.user} ({interaction.user.id})",
            )
            return await interaction.followup.send(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.APPROVE} {interaction.user.mention}: Successfully revoked invite `{code}`.",
                    color=COLORS.APPROVE,
                ),
                ephemeral=True,
            )
        except discord.NotFound:
            return await interaction.followup.send(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: Invite `{code}` was not found or has already been revoked.",
                    color=COLORS.WARN,
                ),
                ephemeral=True,
            )
        except discord.Forbidden:
            return await interaction.followup.send(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: I don't have permission to revoke this invite.",
                    color=COLORS.WARN,
                ),
                ephemeral=True,
            )
        except discord.HTTPException as e:
            import logging

            logging.getLogger("slug.invites").warning(
                "Failed to revoke invite %s: HTTP %s: %s", code, getattr(e, "status", None), e
            )
            return await interaction.followup.send(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: Discord returned an HTTP error while revoking `{code}` (`{getattr(e, 'status', 'HTTPError')}`).",
                    color=COLORS.WARN,
                ),
                ephemeral=True,
            )
        except Exception as e:
            import logging

            logging.getLogger("slug.invites").exception("Unexpected error revoking invite %s", code)
            return await interaction.followup.send(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: Unexpected error while revoking invite `{code}`.",
                    color=COLORS.WARN,
                ),
                ephemeral=True,
            )


class RevokeInviteView(View):
    def __init__(
        self,
        author_id: int,
        timeout: float = 60.0,
    ) -> None:
        super().__init__(
            timeout=timeout,
        )
        self.author_id = author_id

    async def interaction_check(
        self,
        interaction: Interaction,
    ) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                embed=Embed(
                    description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: You cannot use these buttons.",
                    color=COLORS.WARN,
                ),
                ephemeral=True,
            )
            return False
        return True

    @button(
        label="Clear All",
        style=discord.ButtonStyle.secondary,
    )
    async def clear_all(
        self,
        interaction: Interaction,
        btn: Button,
    ) -> None:
        await interaction.response.defer()
        guild = interaction.guild
        if not guild:
            return

        if not interaction.user.guild_permissions.manage_guild:
            embed = Embed(
                description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: You need **Manage Server** permissions to clear all invites.",
                color=COLORS.WARN,
            )
            return await interaction.followup.send(embed=embed, ephemeral=True)

        try:
            invites = await guild.invites()
            active_invites = [inv for inv in invites if not getattr(inv, "vanity", False)]
            if not active_invites:
                embed = Embed(
                    description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: There are no active invites in this server to revoke.",
                    color=COLORS.WARN,
                )
                return await interaction.edit_original_response(
                    embed=embed,
                    view=None,
                )

            # Immediately disable buttons and show loading message
            for item in self.children:
                item.disabled = True

            total_invites = len(active_invites)
            loading_embed = Embed(
                description=f"{EMOJIS.SYSTEM.LOADING} Deleting **{total_invites}** invite{'s' if total_invites != 1 else ''}...",
                color=COLORS.NEUTRAL,
            )
            await interaction.edit_original_response(
                embed=loading_embed,
                view=None,
            )

            count = 0
            failed = 0
            for inv in active_invites:
                deleted = False
                # Try up to 3 attempts for gateway errors (e.g. 502 Bad Gateway)
                for attempt in range(3):
                    try:
                        await inv.delete(
                            reason=f"Bulk invite clear by {interaction.user} ({interaction.user.id})",
                        )
                        deleted = True
                        count += 1
                        break
                    except discord.HTTPException as http_exc:
                        if http_exc.status in (500, 502, 503, 504) and attempt < 2:
                            await asyncio.sleep(0.5 * (attempt + 1))
                            continue
                        import logging

                        logging.getLogger("slug.invites").warning(
                            "Failed to delete invite %s (status %s): %s",
                            getattr(inv, "code", inv),
                            getattr(http_exc, "status", None),
                            http_exc,
                        )
                        break
                    except Exception as del_exc:
                        import logging

                        logging.getLogger("slug.invites").warning(
                            "Failed to delete invite %s: %s", getattr(inv, "code", inv), del_exc
                        )
                        break

                if not deleted:
                    failed += 1

            if count > 0:
                msg = f"{EMOJIS.CONTEXT.APPROVE} {interaction.user.mention}: Successfully revoked **{count}** invite{'s' if count != 1 else ''} from the server."
                color = COLORS.APPROVE
            else:
                msg = f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: Failed to revoke invites. Ensure the bot has **Manage Server** permissions."
                color = COLORS.WARN

            embed = Embed(
                description=msg,
                color=color,
            )
            await interaction.edit_original_response(
                embed=embed,
                view=None,
            )
        except Exception as e:
            import logging

            logging.getLogger("slug.invites").error(
                "Failed to clear server invites: %s", e, exc_info=True
            )
            embed = Embed(
                description=f"{EMOJIS.CONTEXT.WARN} {interaction.user.mention}: Failed to clear server invites: `{e}`",
                color=COLORS.WARN,
            )
            try:
                await interaction.edit_original_response(
                    embed=embed,
                    view=None,
                )
            except Exception:
                await interaction.followup.send(embed=embed, ephemeral=True)

    @button(
        label="Revoke Specific",
        style=discord.ButtonStyle.secondary,
    )
    async def single_invite(
        self,
        interaction: Interaction,
        btn: Button,
    ) -> None:
        await interaction.response.send_modal(
            RevokeSingleModal(
                author_id=self.author_id,
            ),
        )
