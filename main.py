
import os
import time
import sqlite3
import discord
from discord import app_commands
from discord.ext import commands

TOKEN = os.getenv("DISCORD_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
DB_PATH = os.getenv("DB_PATH", "clex.db")

if not TOKEN:
    raise RuntimeError("Configure DISCORD_TOKEN no Railway.")

db = sqlite3.connect(DB_PATH)
db.execute("""
CREATE TABLE IF NOT EXISTS pedidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER,
    produto TEXT,
    status TEXT
)
""")
db.commit()

inicio = time.time()

PRODUTOS = {
    "Site - 5 horas": "R$ 10,00",
    "Site - 10 horas": "R$ 17,00",
    "Site - 24 horas": "R$ 38,99",
    "Site - Vitalício": "R$ 119,90",
    "Bot - 5 horas": "R$ 5,00",
    "Bot - 10 horas": "R$ 8,00",
    "Bot - 24 horas": "R$ 25,00",
    "Bot - Vitalício": "R$ 79,90",
    "Bot para Telegram": "R$ 15,90",
    "Bot para Discord": "R$ 9,90",
    "Pack 150 códigos": "R$ 49,90",
    "Domínio - 72 horas": "R$ 49,90",
    "Domínio - Vitalício": "R$ 179,90"
}

def embed_base(titulo, descricao):
    e = discord.Embed(
        title=f"⚜️ CLEX CLOUD | {titulo}",
        description=descricao,
        color=discord.Color.from_rgb(112, 55, 190)
    )
    e.set_footer(text="CLEX CLOUD • Sistema Oficial")
    return e

async def categoria_atendimento(guild):
    categoria = discord.utils.get(
        guild.categories, name="🎫 ATENDIMENTO"
    )
    if categoria is None:
        categoria = await guild.create_category("🎫 ATENDIMENTO")
    return categoria

async def criar_canal_privado(guild, usuario, tipo, produto=None):
    categoria = await categoria_atendimento(guild)

    existente = discord.utils.find(
        lambda c: c.topic and
        f"usuario={usuario.id}" in c.topic and
        c.name.startswith(tipo),
        guild.text_channels
    )

    if existente:
        return existente, False

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(
            view_channel=False
        ),
        usuario: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
            attach_files=True
        ),
        guild.me: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            manage_channels=True,
            read_message_history=True
        )
    }

    suporte = discord.utils.get(guild.roles, name="🛠️ Suporte")
    if suporte:
        overwrites[suporte] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True
        )

    nome = f"{tipo}-{usuario.name}".lower()[:90]
    canal = await guild.create_text_channel(
        name=nome,
        category=categoria,
        overwrites=overwrites,
        topic=f"usuario={usuario.id} | produto={produto or 'Atendimento'}"
    )

    db.execute(
        "INSERT INTO pedidos (usuario_id, produto, status) VALUES (?, ?, ?)",
        (usuario.id, produto or tipo, "Pendente")
    )
    db.commit()

    return canal, True

class PainelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Abrir atendimento",
        emoji="🎫",
        style=discord.ButtonStyle.primary,
        custom_id="clex:ticket"
    )
    async def ticket(self, interaction, button):
        await interaction.response.defer(ephemeral=True)

        canal, criado = await criar_canal_privado(
            interaction.guild,
            interaction.user,
            "ticket"
        )

        if criado:
            await canal.send(
                embed=embed_base(
                    "ATENDIMENTO",
                    f"Olá {interaction.user.mention}!\n\n"
                    "Explique o que você precisa. Nossa equipe irá atender você."
                )
            )

        await interaction.followup.send(
            f"Seu atendimento: {canal.mention}",
            ephemeral=True
        )

    @discord.ui.button(
        label="Ver produtos",
        emoji="🛍️",
        style=discord.ButtonStyle.success,
        custom_id="clex:produtos"
    )
    async def produtos(self, interaction, button):
        texto = "\n".join(
            f"**{nome}** — {preco}"
            for nome, preco in PRODUTOS.items()
        )
        await interaction.response.send_message(
            embed=embed_base("CATÁLOGO", texto),
            ephemeral=True
        )

class ClexBot(commands.Bot):
    async def setup_hook(self):
        self.add_view(PainelView())
        await self.tree.sync()

intents = discord.Intents.default()
bot = ClexBot(command_prefix="!", intents=intents)

def somente_dono(interaction):
    return interaction.user.id == OWNER_ID

@bot.event
async def on_ready():
    print(f"CLEX CLOUD conectado como {bot.user}")

@bot.tree.command(name="painel", description="Publicar painel oficial")
@app_commands.checks.has_permissions(administrator=True)
async def painel(interaction: discord.Interaction):
    await interaction.response.send_message(
        embed=embed_base(
            "CENTRAL DE ATENDIMENTO",
            "☁️ Bem-vindo à CLEX CLOUD!\n\n"
            "🎫 Abra um atendimento.\n"
            "🛍️ Consulte nossos produtos.\n\n"
            "Nossa equipe está pronta para ajudar."
        ),
        view=PainelView()
    )

@bot.tree.command(name="produtos", description="Mostrar catálogo")
async def produtos(interaction: discord.Interaction):
    texto = "\n".join(
        f"**{nome}** — {preco}"
        for nome, preco in PRODUTOS.items()
    )
    await interaction.response.send_message(
        embed=embed_base("CATÁLOGO", texto),
        ephemeral=True
    )

@bot.tree.command(name="ticket", description="Abrir atendimento privado")
async def ticket(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    canal, criado = await criar_canal_privado(
        interaction.guild, interaction.user, "ticket"
    )
    if criado:
        await canal.send(
            f"{interaction.user.mention}",
            embed=embed_base(
                "NOVO ATENDIMENTO",
                "Descreva sua dúvida ou solicitação."
            )
        )
    await interaction.followup.send(
        f"Atendimento: {canal.mention}", ephemeral=True
    )

@bot.tree.command(name="pedido", description="Criar pedido de compra")
@app_commands.describe(produto="Nome do produto que deseja comprar")
async def pedido(interaction: discord.Interaction, produto: str):
    if produto not in PRODUTOS:
        await interaction.response.send_message(
            "Produto não encontrado. Use /produtos para consultar o catálogo.",
            ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)
    canal, criado = await criar_canal_privado(
        interaction.guild,
        interaction.user,
        "pedido",
        produto
    )

    if criado:
        await canal.send(
            embed=embed_base(
                "NOVO PEDIDO",
                f"**Cliente:** {interaction.user.mention}\n"
                f"**Produto:** {produto}\n"
                f"**Valor:** {PRODUTOS[produto]}\n\n"
                "Aguarde as instruções oficiais de pagamento da equipe.\n"
                "A aprovação será feita manualmente após a conferência."
            )
        )

    await interaction.followup.send(
        f"Seu pedido está em {canal.mention}",
        ephemeral=True
    )

@bot.tree.command(name="aprovar", description="Aprovar pedido conferido")
@app_commands.describe(cliente="Cliente que realizou a compra")
@app_commands.checks.has_permissions(administrator=True)
async def aprovar(
    interaction: discord.Interaction,
    cliente: discord.Member
):
    if not interaction.channel.topic or f"usuario={cliente.id}" not in interaction.channel.topic:
        await interaction.response.send_message(
            "Este canal não corresponde ao pedido desse cliente.",
            ephemeral=True
        )
        return

    role = discord.utils.get(
        interaction.guild.roles, name="☁️ Cliente"
    )

    if role is None:
        role = await interaction.guild.create_role(name="☁️ Cliente")

    await cliente.add_roles(role)

    await interaction.response.send_message(
        embed=embed_base(
            "PEDIDO APROVADO",
            f"Pedido de {cliente.mention} aprovado pela administração.\n"
            "Cargo de cliente concedido."
        )
    )

    try:
        await cliente.send(
            "⚜️ Seu pedido na CLEX CLOUD foi aprovado! "
            "A equipe irá orientar você sobre a entrega."
        )
    except discord.Forbidden:
        pass

@bot.tree.command(name="anunciar", description="Enviar anúncio")
@app_commands.describe(mensagem="Texto do anúncio")
@app_commands.checks.has_permissions(administrator=True)
async def anunciar(interaction: discord.Interaction, mensagem: str):
    await interaction.response.send_message(
        embed=embed_base("ANÚNCIO", mensagem)
    )

@bot.tree.command(name="status", description="Ver status do bot")
async def status(interaction: discord.Interaction):
    segundos = int(time.time() - inicio)
    horas, resto = divmod(segundos, 3600)
    minutos, segundos = divmod(resto, 60)

    await interaction.response.send_message(
        embed=embed_base(
            "STATUS DO SISTEMA",
            f"🟢 Bot online\n"
            f"⚡ Latência: {round(bot.latency * 1000)} ms\n"
            f"🌐 Servidores: {len(bot.guilds)}\n"
            f"⏱️ Ativo há: {horas}h {minutos}m {segundos}s"
        ),
        ephemeral=True
    )

@bot.tree.command(name="cliente", description="Consultar cliente")
@app_commands.checks.has_permissions(administrator=True)
async def cliente(
    interaction: discord.Interaction,
    membro: discord.Member
):
    registros = db.execute(
        "SELECT produto, status FROM pedidos WHERE usuario_id = ?",
        (membro.id,)
    ).fetchall()

    texto = "\n".join(
        f"• {produto} — {status}"
        for produto, status in registros
    ) or "Nenhum pedido registrado."

    await interaction.response.send_message(
        embed=embed_base(
            f"CLIENTE: {membro.display_name}",
            texto
        ),
        ephemeral=True
    )

@painel.error
@aprovar.error
@anunciar.error
@cliente.error
async def erro_admin(interaction, error):
    if isinstance(error, app_commands.MissingPermissions):
        mensagem = "Você precisa ser administrador para usar esse comando."
    else:
        mensagem = "Ocorreu um erro ao executar o comando."
    if interaction.response.is_done():
        await interaction.followup.send(mensagem, ephemeral=True)
    else:
        await interaction.response.send_message(mensagem, ephemeral=True)

bot.run(TOKEN)
