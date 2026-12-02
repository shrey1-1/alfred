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
    "Info": "Server info",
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
    return f"`{prefix}{cmd.qualified_name}` — {summary(cmd)}"


def every(cmds) -> list[commands.Command]:
    """The commands and all their subcommands, every level deep, each under its parent."""
    out = []
    for c in visible(cmds):
        out.append(c)
        if isinstance(c, commands.Group):
            out += every(c.commands)
    return out


def pack(lines: list[str], limit: int) -> list[list[str]]:
    """Group lines into pages of at most PER_PAGE lines and `limit` characters."""
    pages, page, size = [], [], 0
    for text in lines:
        text = text[: limit - 1]
        if page and (len(page) == PER_PAGE or size + len(text) + 1 > limit):
            pages.append(page)
            page, size = [], 0
        page.append(text)
        size += len(text) + 1
    return pages + [page] if page else pages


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


CHUNK = 25  # Discord's limit for options in one dropdown


def subcount(cmd: commands.Command) -> int:
    return len(every(cmd.commands)) if isinstance(cmd, commands.Group) else 0


def category_page(name: str, prefix: str, cmds, page: int) -> discord.Embed:
    """One page of a category: up to 25 main commands, matching the command dropdown."""
    pages = max(1, -(-len(cmds) // CHUNK))
    lines = []
    for c in cmds[page * CHUNK : (page + 1) * CHUNK]:
        n = subcount(c)
        lines.append((line(prefix, c) + (f" *(+{n} subcommands)*" if n else ""))[:160])
    e = discord.Embed(title=name, description="\n".join(lines), color=discord.Color.blurple())
    e.set_footer(text=f"Page {page + 1}/{pages} · pick a command below to see all its subcommands")
    return e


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
    subs = every(cmd.commands) if isinstance(cmd, commands.Group) else []
    if not subs:
        return [head]
    pages = []
    for i, chunk in enumerate(pack([line(prefix, c) for c in subs], 1024)):
        e = head.copy() if i == 0 else discord.Embed(title=head.title, color=head.color)
        e.add_field(name="Subcommands", value="\n".join(chunk), inline=False)
        pages.append(e)
    for n, e in enumerate(pages, 1):
        e.set_footer(text=f"Page {n}/{len(pages)}")
    return pages


class HelpView(discord.ui.View):
    """Pick a category, then one of its main commands, then page through everything
    under it. Only the person who asked can use it."""

    def __init__(self, bot, author_id: int, prefix: str):
        super().__init__(timeout=300)
        self.bot, self.author_id, self.prefix = bot, author_id, prefix
        self.category: str | None = None
        self.cmds: list[commands.Command] = []
        self.page = 0  # which 25 main commands the category shows
        self.command: commands.Command | None = None
        self.pages = [overview(bot, prefix)]
        self.index = 0

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author_id:
            await interaction.response.send_message(
                "Run `help` yourself to browse.", ephemeral=True
            )
            return False
        return True

    # --- where we are ---------------------------------------------------------

    def open_overview(self) -> None:
        self.category, self.cmds, self.command = None, [], None
        self.pages, self.index = [overview(self.bot, self.prefix)], 0

    def open_category(self, name: str, page: int = 0) -> None:
        self.category = name
        self.cmds = next(c for n, _, c in categories(self.bot) if n == name)
        self.page, self.command = page, None
        self.pages, self.index = [category_page(name, self.prefix, self.cmds, page)], 0

    def open_command(self, cmd: commands.Command) -> None:
        root = cmd.root_parent or cmd
        name = next((n for n, cog, _ in categories(self.bot) if cog is root.cog), None)
        if name and name != self.category:
            self.open_category(name)
        if self.cmds and root in self.cmds:
            self.page = self.cmds.index(root) // CHUNK
        self.command = cmd
        self.pages, self.index = command_pages(self.prefix, cmd), 0

    # --- what's on screen -------------------------------------------------------

    def render(self) -> discord.Embed:
        self.clear_items()
        self.add_item(CategoryPicker(self))
        if self.category:
            self.add_item(CommandPicker(self))
        if self.command:
            self._button("◀", self.index > 0, lambda: setattr(self, "index", self.index - 1))
            self._button(
                "▶",
                self.index < len(self.pages) - 1,
                lambda: setattr(self, "index", self.index + 1),
            )
            self._button(
                f"Back to {self.category}",
                True,
                lambda: self.open_category(self.category, self.page),
            )
        elif self.category and len(self.cmds) > CHUNK:
            last = (len(self.cmds) - 1) // CHUNK
            self._button(
                "◀", self.page > 0, lambda: self.open_category(self.category, self.page - 1)
            )
            self._button(
                "▶", self.page < last, lambda: self.open_category(self.category, self.page + 1)
            )
        return self.pages[self.index]

    def _button(self, label: str, enabled: bool, action) -> None:
        button = discord.ui.Button(
            label=label, style=discord.ButtonStyle.grey, row=2, disabled=not enabled
        )

        async def callback(interaction: discord.Interaction):
            action()
            await self.update(interaction)

        button.callback = callback
        self.add_item(button)

    async def update(self, interaction: discord.Interaction) -> None:
        await interaction.response.edit_message(embed=self.render(), view=self)


class CategoryPicker(discord.ui.Select):
    def __init__(self, view: HelpView):
        options = [
            discord.SelectOption(label="Overview", value=OVERVIEW, default=view.category is None)
        ]
        options += [
            discord.SelectOption(
                label=name,
                value=name,
                description=f"{total(cmds)} commands",
                default=name == view.category,
            )
            for name, _, cmds in categories(view.bot)
        ]
        super().__init__(placeholder="Pick a category", options=options[:CHUNK], row=0)

    async def callback(self, interaction: discord.Interaction):
        view: HelpView = self.view
        if self.values[0] == OVERVIEW:
            view.open_overview()
        else:
            view.open_category(self.values[0])
        await view.update(interaction)


class CommandPicker(discord.ui.Select):
    def __init__(self, view: HelpView):
        start = view.page * CHUNK
        chunk = view.cmds[start : start + CHUNK]
        options = [
            discord.SelectOption(
                label=c.name[:100],
                value=c.qualified_name,
                description=(f"+{subcount(c)} subcommands · " if subcount(c) else "")
                + summary(c)[:70],
                default=view.command is not None
                and (view.command.root_parent or view.command) is c,
            )
            for c in chunk
        ]
        span = (
            f" ({start + 1}-{start + len(chunk)} of {len(view.cmds)})"
            if len(view.cmds) > CHUNK
            else ""
        )
        super().__init__(placeholder=f"Pick a command{span}", options=options, row=1)

    async def callback(self, interaction: discord.Interaction):
        view: HelpView = self.view
        view.open_command(view.bot.get_command(self.values[0]))
        await view.update(interaction)


async def send_help(ctx: commands.Context, query: str | None) -> None:
    bot = ctx.bot
    prefix = ctx.clean_prefix
    if ctx.interaction or prefix.startswith("@") or not prefix:
        prefix = (
            ctx.guild and await bot.settings.get(ctx.guild.id, "prefix")
        ) or bot.DEFAULT_PREFIX

    view = HelpView(bot, ctx.author.id, prefix)
    if query:
        query = query.strip().removeprefix(prefix)
        cmd = bot.get_command(query)
        if cmd is not None and not cmd.hidden:
            view.open_command(cmd)
        else:
            # A category name works too: "help moderation".
            match = next((n for n, _, _ in categories(bot) if n.lower() == query.lower()), None)
            if match is None:
                return await ctx.send(f"No command or category called `{query}`.", ephemeral=True)
            view.open_category(match)
    await ctx.send(embed=view.render(), view=view, ephemeral=True)
