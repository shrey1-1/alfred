"""Help: an overview with a category picker, paged category lists, and command
details that list every subcommand. Works for prefix and slash invocations."""

import discord
from discord.ext import commands

PER_PAGE = 15
OVERVIEW = "overview"  # select values must be 1-100 characters
NAMES = {  # cog class name -> what users see
    "Core": "General",
    "Moderation": "Moderation",
    "ModTools": "Server tools",
    "Setup": "Server setup",
}


def visible(cmds) -> list[commands.Command]:
    return sorted((c for c in cmds if not c.hidden), key=lambda c: c.name)


def summary(cmd: commands.Command) -> str:
    # Not short_doc: slug sets `brief` to a usage example, which short_doc prefers.
    for text in (cmd.description, cmd.help):
        if text and text.strip():
            return text.strip().split("\n")[0][:100]
    return "No description."


def line(prefix: str, cmd: commands.Command) -> str:
    subs = len(visible(cmd.commands)) if isinstance(cmd, commands.Group) else 0
    more = f" *(+{subs} subcommands)*" if subs else ""
    return f"`{prefix}{cmd.qualified_name}` — {summary(cmd)}{more}"


def categories(bot: commands.Bot) -> list[tuple[str, commands.Cog, list]]:
    out = []
    for cog_name, cog in bot.cogs.items():
        cmds = visible(cog.get_commands())
        if cmds:
            out.append((NAMES.get(cog_name, cog_name), cog, cmds))
    return sorted(out, key=lambda c: c[0])


def total(cmds) -> int:
    return sum(1 + total(c.commands) if isinstance(c, commands.Group) else 1 for c in cmds)


def overview(bot, prefix: str) -> discord.Embed:
    e = discord.Embed(
        title="Alfred help",
        description=(
            f"Prefix here: `{prefix}`. Alfred's own commands also work as `/` slash commands.\n"
            f"Pick a category below, or `{prefix}help <command>` for details "
            f"(e.g. `{prefix}help jail`, `{prefix}help emoji add`)."
        ),
        color=discord.Color.blurple(),
    )
    for name, cog, cmds in categories(bot):
        about = (cog.description or "").strip().split("\n")[0][:100]
        e.add_field(name=f"{name} · {total(cmds)} commands", value=about or "—", inline=False)
    return e


def category_pages(name: str, prefix: str, cmds) -> list[discord.Embed]:
    lines = [line(prefix, c) for c in cmds]
    chunks = [lines[i : i + PER_PAGE] for i in range(0, len(lines), PER_PAGE)]
    pages = []
    for i, chunk in enumerate(chunks, 1):
        e = discord.Embed(title=name, description="\n".join(chunk), color=discord.Color.blurple())
        e.set_footer(text=f"Page {i}/{len(chunks)} · {prefix}help <command> for subcommands")
        pages.append(e)
    return pages


def command_pages(prefix: str, cmd: commands.Command) -> list[discord.Embed]:
    usage = f"{prefix}{cmd.qualified_name} {cmd.signature}".strip()
    head = discord.Embed(
        title=f"{prefix}{cmd.qualified_name}",
        description=(cmd.help or cmd.description or "No description.").strip()[:2000],
        color=discord.Color.blurple(),
    )
    head.add_field(name="Usage", value=f"`{usage}`", inline=False)
    if cmd.aliases:
        head.add_field(name="Aliases", value=", ".join(f"`{a}`" for a in cmd.aliases), inline=False)
    if getattr(cmd, "brief", None):
        head.add_field(
            name="Example", value=f"`{prefix}{cmd.qualified_name} {cmd.brief}`", inline=False
        )
    subs = visible(cmd.commands) if isinstance(cmd, commands.Group) else []
    if not subs:
        return [head]
    lines = [line(prefix, c) for c in subs]
    pages = []
    for i in range(0, len(lines), PER_PAGE):
        e = head.copy() if i == 0 else discord.Embed(title=head.title, color=head.color)
        e.add_field(
            name="Subcommands", value="\n".join(lines[i : i + PER_PAGE])[:1024], inline=False
        )
        pages.append(e)
    for n, e in enumerate(pages, 1):
        e.set_footer(text=f"Page {n}/{len(pages)}")
    return pages


class HelpView(discord.ui.View):
    """Category dropdown plus page buttons. Only the person who asked can use it."""

    def __init__(self, bot, author_id: int, prefix: str, pages: list[discord.Embed], picker: bool):
        super().__init__(timeout=300)
        self.bot, self.author_id, self.prefix = bot, author_id, prefix
        self.pages, self.index = pages, 0
        if picker:
            self.add_item(CategoryPicker(bot))
        self._sync()

    def _sync(self):
        multi = len(self.pages) > 1
        self.prev.disabled = not multi or self.index == 0
        self.next.disabled = not multi or self.index == len(self.pages) - 1

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Run `help` yourself to browse.", ephemeral=True
            )
            return False
        return True

    async def show(self, interaction: discord.Interaction, pages=None):
        if pages is not None:
            self.pages, self.index = pages, 0
        self._sync()
        await interaction.response.edit_message(embed=self.pages[self.index], view=self)

    @discord.ui.button(label="◀", style=discord.ButtonStyle.grey, row=1)
    async def prev(self, interaction: discord.Interaction, _):
        self.index -= 1
        await self.show(interaction)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.grey, row=1)
    async def next(self, interaction: discord.Interaction, _):
        self.index += 1
        await self.show(interaction)


class CategoryPicker(discord.ui.Select):
    def __init__(self, bot):
        options = [discord.SelectOption(label="Overview", value=OVERVIEW)]
        options += [
            discord.SelectOption(label=name, value=name, description=f"{total(cmds)} commands")
            for name, _, cmds in categories(bot)
        ]
        super().__init__(placeholder="Pick a category", options=options[:25], row=0)

    async def callback(self, interaction: discord.Interaction):
        view: HelpView = self.view
        choice = self.values[0]
        if choice == OVERVIEW:
            return await view.show(interaction, [overview(view.bot, view.prefix)])
        cmds = next(c for n, _, c in categories(view.bot) if n == choice)
        await view.show(interaction, category_pages(choice, view.prefix, cmds))


async def send_help(ctx: commands.Context, query: str | None) -> None:
    bot = ctx.bot
    prefix = ctx.clean_prefix
    if ctx.interaction or prefix.startswith("@") or not prefix:
        prefix = (
            ctx.guild and await bot.settings.get(ctx.guild.id, "prefix")
        ) or bot.DEFAULT_PREFIX

    if query:
        query = query.strip().removeprefix(prefix)
        cmd = bot.get_command(query)
        if cmd is None or cmd.hidden:
            # A category name works too: "help moderation".
            match = next((c for c in categories(bot) if c[0].lower() == query.lower()), None)
            if match is None:
                return await ctx.send(f"No command or category called `{query}`.", ephemeral=True)
            pages, picker = category_pages(match[0], prefix, match[2]), True
        else:
            pages, picker = command_pages(prefix, cmd), False
    else:
        pages, picker = [overview(bot, prefix)], True

    view = HelpView(bot, ctx.author.id, prefix, pages, picker)
    if not picker and len(pages) == 1:
        view = None  # a single command page needs no controls
    await ctx.send(embed=pages[0], view=view, ephemeral=True) if view else await ctx.send(
        embed=pages[0], ephemeral=True
    )
