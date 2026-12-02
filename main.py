
import os
import time
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta, timezone

import discord
from discord import app_commands
from discord.ext import commands, tasks

# ================= CONFIGURAÇÃO =================

TOKEN = os.getenv("DISCORD_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "0"))
LOG_CHANNEL_ID = int(os.getenv("LOG_CHANNEL_ID", "0"))

DB_PATH = os.getenv("DB_PATH", "clex.db")

if not TOKEN:
    raise RuntimeError("Configure DISCORD_TOKEN no Railway.")

# Corrige o erro SQLite: cria a pasta do banco se ela não existir.
db_file = Path(DB_PATH)
if str(db_file.parent) not in ("", "."):
    db_file.parent.mkdir(parents=True, exist_ok=True)

db = sqlite3.connect(DB_PATH, check_same_thread=False)
db.execute("PRAGMA journal_mode=WAL")

db.executescript("""
CREATE TABLE IF NOT EXISTS pedidos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER,
    produto TEXT,
    preco TEXT,
    status TEXT DEFAULT 'Pendente',
    criado TEXT
);

CREATE TABLE IF NOT EXISTS paineis (
    tipo TEXT PRIMARY KEY,
    canal_id INTEGER,
    mensagem_id INTEGER
);

CREATE TABLE IF NOT EXISTS hospedagens (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER,
    servico TEXT,
    expiracao TEXT,
    status TEXT DEFAULT 'Ativa'
);

CREATE TABLE IF NOT EXISTS avaliacoes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    usuario_id INTEGER,
    estrelas INTEGER,
    comentario TEXT
);
""")
db.commit()

inicio = time.time()

# ================= PRODUTOS =================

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

COR = discord.Color.from_rgb(112, 55, 190)

def embed_base(titulo, descricao):
    e = discord.Embed(
        title=f"⚜️ CLEX CLOUD | {titulo}",
        description=descricao,
        color=COR
    )
    e.set_footer(text="CLEX CLOUD • Sistema Oficial")
    return e

def is_admin(member):
    return member.guild_permissions.administrator or member.id == OWNER_ID

async def enviar_log(guild, mensagem):
    if not LOG_CHANNEL_ID:
        return
    canal = guild.get_channel(LOG_CHANNEL_ID)
    if canal:
        try:
            await canal.send(mensagem)
        except discord.HTTPException:
            pass

# ================= CANAIS PRIVADOS =================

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
        lambda c: c.topic
        and f"usuario={usuario.id}" in c.topic
        and c.name.startswith(tipo),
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
        )
    }

    # Bot
    if guild.me:
        overwrites[guild.me] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            manage_channels=True,
            read_message_history=True
        )

    # Todos os administradores
    for membro in guild.members:
        if membro.guild_permissions.administrator:
            overwrites[membro] = discord.PermissionOverwrite(
                view_channel=True,
                send_messages=True,
                read_message_history=True,
                manage_channels=True
            )

    # Cargo de suporte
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
        topic=f"usuario={usuario.id} | produto={produto or tipo}"
    )

    return canal, True

# ================= FECHAR CANAL =================

class FecharView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Fechar canal",
        emoji="🔒",
        style=discord.ButtonStyle.danger,
        custom_id="clex:fechar"
    )
    async def fechar(self, interaction, button):
        if not is_admin(interaction.user):
            await interaction.response.send_message(
                "Somente a equipe pode fechar este canal.",
                ephemeral=True
            )
            return

        await interaction.response.send_message(
            "Canal será fechado em alguns segundos."
        )
        await enviar_log(
            interaction.guild,
            f"🔒 Canal {interaction.channel.name} fechado por "
            f"{interaction.user.mention}"
        )
        await interaction.channel.delete(
            reason=f"Fechado por {interaction.user}"
        )

# ================= PAINEL DE PRODUTOS =================

class ProdutoSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(
                label=nome[:100],
                description=f"Valor: {preco}"[:100]
            )
            for nome, preco in PRODUTOS.items()
        ]

        super().__init__(
            placeholder="🛍️ Escolha o produto que deseja comprar",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="clex:produto_select"
        )

    async def callback(self, interaction):
        produto = self.values[0]
        await interaction.response.defer(ephemeral=True)

        canal, criado = await criar_canal_privado(
            interaction.guild,
            interaction.user,
            "pedido",
            produto
        )

        if criado:
            cursor = db.execute(
                """INSERT INTO pedidos
                (usuario_id, produto, preco, status, criado)
                VALUES (?, ?, ?, ?, ?)""",
                (
                    interaction.user.id,
                    produto,
                    PRODUTOS[produto],
                    "Pendente",
                    datetime.now(timezone.utc).isoformat()
                )
            )
            db.commit()
            pedido_id = cursor.lastrowid

            await canal.send(
                content=interaction.user.mention,
                embed=embed_base(
                    f"PEDIDO #{pedido_id}",
                    f"**Cliente:** {interaction.user.mention}\n"
                    f"**Produto:** {produto}\n"
                    f"**Valor:** {PRODUTOS[produto]}\n"
                    f"**Status:** 🟡 Aguardando pagamento\n\n"
                    "A equipe enviará as instruções de pagamento.\n"
                    "A aprovação é feita manualmente após conferência."
                ),
                view=FecharView()
            )

            await enviar_log(
                interaction.guild,
                f"🛒 Pedido #{pedido_id} criado por "
                f"{interaction.user.mention}: {produto}"
            )

        await interaction.followup.send(
            f"Seu pedido está no canal {canal.mention}",
            ephemeral=True
        )

class ProdutosView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(ProdutoSelect())

# ================= PAINEL DE TICKET =================

class TicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Abrir Ticket",
        emoji="🎫",
        style=discord.ButtonStyle.primary,
        custom_id="clex:abrir_ticket"
    )
    async def abrir_ticket(self, interaction, button):
        await interaction.response.defer(ephemeral=True)

        canal, criado = await criar_canal_privado(
            interaction.guild,
            interaction.user,
            "ticket"
        )

        if criado:
            await canal.send(
                content=interaction.user.mention,
                embed=embed_base(
                    "NOVO ATENDIMENTO",
                    "Olá! Descreva sua dúvida ou solicitação.\n\n"
                    "Nossa equipe irá atender você assim que possível."
                ),
                view=FecharView()
            )

            await enviar_log(
                interaction.guild,
                f"🎫 Ticket aberto por {interaction.user.mention}"
            )

        await interaction.followup.send(
            f"Seu atendimento: {canal.mention}",
            ephemeral=True
        )

# ================= BOT =================

intents = discord.Intents.default()
intents.members = True

class ClexBot(commands.Bot):
    async def setup_hook(self):
        self.add_view(ProdutosView())
        self.add_view(TicketView())
        self.add_view(FecharView())

        await self.tree.sync()

bot = ClexBot(command_prefix="!", intents=intents)

@bot.event
async def on_ready():
    print(f"CLEX CLOUD conectado como {bot.user}")

# ================= PUBLICAR PAINÉIS =================

async def publicar_painel(interaction, tipo, titulo, descricao, view):
    await interaction.response.defer(ephemeral=True)

    mensagem_id = None
    canal_id = interaction.channel_id

    registro = db.execute(
        "SELECT canal_id, mensagem_id FROM paineis WHERE tipo=?",
        (tipo,)
    ).fetchone()

    # Atualiza o painel anterior se estiver no mesmo canal
    if registro and registro[0] == canal_id:
        try:
            canal = interaction.guild.get_channel(registro[0])
            mensagem = await canal.fetch_message(registro[1])
            await mensagem.edit(
                embed=embed_base(titulo, descricao),
                view=view
            )
            await interaction.followup.send(
                "Painel permanente atualizado!",
                ephemeral=True
            )
            return
        except (discord.NotFound, discord.HTTPException):
            pass

    mensagem = await interaction.channel.send(
        embed=embed_base(titulo, descricao),
        view=view
    )
    mensagem_id = mensagem.id

    db.execute(
        """INSERT OR REPLACE INTO paineis
        (tipo, canal_id, mensagem_id) VALUES (?, ?, ?)""",
        (tipo, canal_id, mensagem_id)
    )
    db.commit()

    await interaction.followup.send(
        "Painel publicado neste canal!",
        ephemeral=True
    )

@bot.tree.command(name="painel", description="Publicar painel principal da loja")
@app_commands.checks.has_permissions(administrator=True)
async def painel(interaction: discord.Interaction):
    await publicar_painel(
        interaction,
        "loja",
        "LOJA OFICIAL",
        "☁️ Bem-vindo à CLEX CLOUD!\n\n"
        "Escolha abaixo o produto que deseja comprar.\n"
        "O bot criará um canal privado para seu pedido.\n\n"
        "🔒 Atendimento privado\n"
        "💳 Pagamento conferido manualmente\n"
        "⚡ Suporte da equipe",
        ProdutosView()
    )

@bot.tree.command(name="produtos", description="Publicar catálogo permanente")
@app_commands.checks.has_permissions(administrator=True)
async def produtos(interaction: discord.Interaction):
    texto = "\n".join(
        f"**{nome}** — {preco}"
        for nome, preco in PRODUTOS.items()
    )

    await publicar_painel(
        interaction,
        "produtos",
        "CATÁLOGO DE PRODUTOS",
        texto + "\n\nSelecione um produto no menu abaixo para comprar.",
        ProdutosView()
    )

@bot.tree.command(name="ticket", description="Publicar painel permanente de suporte")
@app_commands.checks.has_permissions(administrator=True)
async def ticket(interaction: discord.Interaction):
    await publicar_painel(
        interaction,
        "ticket",
        "CENTRAL DE SUPORTE",
        "Precisa de ajuda?\n\n"
        "Clique no botão abaixo para abrir um atendimento privado "
        "com a equipe CLEX CLOUD.",
        TicketView()
    )

# ================= PEDIDOS =================

@bot.tree.command(name="pedido", description="Criar pedido de compra")
@app_commands.describe(produto="Produto exatamente como aparece no catálogo")
async def pedido(interaction: discord.Interaction, produto: str):
    if produto not in PRODUTOS:
        await interaction.response.send_message(
            "Produto não encontrado. Consulte /produtos.",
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
        cursor = db.execute(
            """INSERT INTO pedidos
            (usuario_id, produto, preco, status, criado)
            VALUES (?, ?, ?, ?, ?)""",
            (
                interaction.user.id,
                produto,
                PRODUTOS[produto],
                "Pendente",
                datetime.now(timezone.utc).isoformat()
            )
        )
        db.commit()
        pedido_id = cursor.lastrowid

        await canal.send(
            content=interaction.user.mention,
            embed=embed_base(
                f"PEDIDO #{pedido_id}",
                f"**Produto:** {produto}\n"
                f"**Valor:** {PRODUTOS[produto]}\n"
                "**Status:** Pendente de pagamento\n\n"
                "Aguarde as instruções da equipe."
            ),
            view=FecharView()
        )

    await interaction.followup.send(
        f"Seu pedido está em {canal.mention}",
        ephemeral=True
    )

# ================= APROVAR / ENTREGAR =================

@bot.tree.command(name="aprovar", description="Aprovar pagamento conferido")
@app_commands.checks.has_permissions(administrator=True)
async def aprovar(interaction: discord.Interaction):
    canal = interaction.channel

    if not canal.topic or "usuario=" not in canal.topic:
        await interaction.response.send_message(
            "Use este comando dentro do canal do pedido.",
            ephemeral=True
        )
        return

    usuario_id = int(canal.topic.split("usuario=")[1].split("|")[0].strip())

    db.execute(
        "UPDATE pedidos SET status='Pago' WHERE usuario_id=? AND status='Pendente'",
        (usuario_id,)
    )
    db.commit()

    await interaction.response.send_message(
        embed=embed_base(
            "PAGAMENTO APROVADO",
            "Pagamento conferido pela administração.\n"
            "A equipe pode iniciar a entrega."
        )
    )

    await enviar_log(
        interaction.guild,
        f"💳 Pagamento aprovado no canal {canal.mention}"
    )

@bot.tree.command(name="entregar", description="Marcar pedido como entregue")
@app_commands.checks.has_permissions(administrator=True)
async def entregar(interaction: discord.Interaction):
    canal = interaction.channel

    if not canal.topic or "usuario=" not in canal.topic:
        await interaction.response.send_message(
            "Use este comando dentro do canal do pedido.",
            ephemeral=True
        )
        return

    usuario_id = int(canal.topic.split("usuario=")[1].split("|")[0].strip())

    db.execute(
        "UPDATE pedidos SET status='Entregue' WHERE usuario_id=?",
        (usuario_id,)
    )
    db.commit()

    await interaction.response.send_message(
        embed=embed_base(
            "PEDIDO ENTREGUE",
            "O pedido foi marcado como entregue pela equipe."
        )
    )

    await enviar_log(
        interaction.guild,
        f"📦 Pedido entregue no canal {canal.mention}"
    )

# ================= CLIENTE / HISTÓRICO =================

@bot.tree.command(name="cliente", description="Consultar histórico de cliente")
@app_commands.checks.has_permissions(administrator=True)
async def cliente(
    interaction: discord.Interaction,
    membro: discord.Member
):
    registros = db.execute(
        "SELECT produto, preco, status FROM pedidos WHERE usuario_id=?",
        (membro.id,)
    ).fetchall()

    texto = "\n".join(
        f"• {produto} — {preco} — {status}"
        for produto, preco, status in registros
    ) or "Nenhum pedido registrado."

    await interaction.response.send_message(
        embed=embed_base(
            f"CLIENTE: {membro.display_name}",
            texto
        ),
        ephemeral=True
    )

# ================= CARGOS DE PLANOS =================

@bot.tree.command(name="cargo", description="Conceder cargo de plano")
@app_commands.describe(
    membro="Cliente",
    plano="Basic, Premium ou Elite"
)
@app_commands.checks.has_permissions(administrator=True)
async def cargo(
    interaction: discord.Interaction,
    membro: discord.Member,
    plano: str
):
    planos = {
        "basic": "☁️ Cliente Basic",
        "premium": "⭐ Cliente Premium",
        "elite": "👑 Cliente Elite"
    }

    nome = planos.get(plano.lower())
    if not nome:
        await interaction.response.send_message(
            "Plano inválido. Use Basic, Premium ou Elite.",
            ephemeral=True
        )
        return

    role = discord.utils.get(interaction.guild.roles, name=nome)
    if role is None:
        role = await interaction.guild.create_role(name=nome)

    await membro.add_roles(role)

    await interaction.response.send_message(
        f"Cargo {role.mention} concedido a {membro.mention}."
    )

# ================= HOSPEDAGEM =================

@bot.tree.command(name="hospedagem", description="Registrar hospedagem de cliente")
@app_commands.describe(
    membro="Cliente",
    servico="Nome do serviço",
    horas="Duração em horas"
)
@app_commands.checks.has_permissions(administrator=True)
async def hospedagem(
    interaction: discord.Interaction,
    membro: discord.Member,
    servico: str,
    horas: int
):
    if horas < 1:
        await interaction.response.send_message(
            "A duração precisa ser maior que zero.",
            ephemeral=True
        )
        return

    expiracao = datetime.now(timezone.utc) + timedelta(hours=horas)

    db.execute(
        """INSERT INTO hospedagens
        (usuario_id, servico, expiracao, status)
        VALUES (?, ?, ?, 'Ativa')""",
        (membro.id, servico, expiracao.isoformat())
    )
    db.commit()

    await interaction.response.send_message(
        embed=embed_base(
            "HOSPEDAGEM REGISTRADA",
            f"Cliente: {membro.mention}\n"
            f"Serviço: {servico}\n"
            f"Duração: {horas} horas\n"
            f"Expira em: {expiracao.strftime('%d/%m/%Y %H:%M UTC')}"
        )
    )

# ================= AVALIAÇÕES =================

@bot.tree.command(name="avaliar", description="Avaliar atendimento")
@app_commands.describe(estrelas="Nota de 1 a 5", comentario="Comentário")
async def avaliar(
    interaction: discord.Interaction,
    estrelas: app_commands.Range[int, 1, 5],
    comentario: str
):
    db.execute(
        "INSERT INTO avaliacoes (usuario_id, estrelas, comentario) VALUES (?, ?, ?)",
        (interaction.user.id, estrelas, comentario[:500])
    )
    db.commit()

    await interaction.response.send_message(
        "Obrigado pela avaliação! ⭐",
        ephemeral=True
    )

    await enviar_log(
        interaction.guild,
        f"⭐ Avaliação de {interaction.user.mention}: "
        f"{estrelas}/5 — {comentario[:300]}"
    )

# ================= ANÚNCIO =================

@bot.tree.command(name="anunciar", description="Enviar anúncio oficial")
@app_commands.describe(mensagem="Texto do anúncio")
@app_commands.checks.has_permissions(administrator=True)
async def anunciar(interaction: discord.Interaction, mensagem: str):
    await interaction.response.send_message(
        embed=embed_base("ANÚNCIO OFICIAL", mensagem)
    )

# ================= STATUS =================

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

# ================= ERROS =================

@bot.tree.error
async def erro_comando(interaction, error):
    if isinstance(error, app_commands.MissingPermissions):
        mensagem = "Você precisa ser administrador para usar esse comando."
    else:
        print("Erro de comando:", repr(error))
        mensagem = "Ocorreu um erro. Confira os logs do Railway."

    if interaction.response.is_done():
        await interaction.followup.send(mensagem, ephemeral=True)
    else:
        await interaction.response.send_message(mensagem, ephemeral=True)

bot.run(TOKEN)
