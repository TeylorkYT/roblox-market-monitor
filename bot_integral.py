import discord
from discord import app_commands
from discord.ext import tasks, commands
import aiohttp
import asyncio
import time
import json
import os
import sqlite3
import numpy as np
from dotenv import load_dotenv
from typing import Optional, cast

# Cargar variables de entorno
load_dotenv()

# ================= CONFIGURACIÓN DE IDENTIDADES =================
TOKEN_BOT = os.getenv("DISCORD_TOKEN")
ID_SERVIDOR = int(os.getenv("GUILD_ID", 0))
CANAL_ID = int(os.getenv("CHANNEL_ID", 0))
USUARIOS = os.getenv("USER_IDS", "").split(",")

# VARIABLES DINÁMICAS (Ajustables vía /configurar)
config = {
    "presupuesto_max": 700000,
    "descuento_min": 1,  # 15% es un buen balance para empezar
    "demanda_min": 2,     # 2 o 3 para asegurar reventa
    "intervalo": 60       # segundos
}
# ================================================================

class PriceDatabase:
    def __init__(self, db_path="price_history.db"):
        self.conn = sqlite3.connect(db_path)
        self.create_tables()
    
    def create_tables(self):
        self.conn.execute('''
            CREATE TABLE IF NOT EXISTS price_history (
                item_id INTEGER,
                price REAL,
                timestamp INTEGER,
                volume INTEGER DEFAULT 1
            )
        ''')
        self.conn.execute('CREATE INDEX IF NOT EXISTS idx_item_time ON price_history(item_id, timestamp)')
        self.conn.commit()
    
    def add_price_point(self, item_id, price, volume=1):
        self.conn.execute(
            'INSERT INTO price_history VALUES (?, ?, ?, ?)',
            (item_id, price, int(time.time()), volume)
        )
        self.conn.commit()
    
    def get_history(self, item_id, days=7):
        cutoff = int(time.time()) - (days * 24 * 60 * 60)
        cursor = self.conn.execute(
            'SELECT price, timestamp FROM price_history WHERE item_id = ? AND timestamp > ? ORDER BY timestamp',
            (item_id, cutoff)
        )
        return [{'p': row[0], 't': row[1]} for row in cursor.fetchall()]
    
    def get_all_items(self):
        cursor = self.conn.execute('SELECT DISTINCT item_id FROM price_history')
        return [row[0] for row in cursor.fetchall()]

class RateLimiter:
    def __init__(self, max_calls_per_minute=60):
        self.calls = []
        self.max_calls = max_calls_per_minute
    
    def can_make_call(self):
        now = time.time()
        self.calls = [call for call in self.calls if now - call < 60]
        return len(self.calls) < self.max_calls
    
    def record_call(self):
        self.calls.append(time.time())

class SniperPro(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        super().__init__(command_prefix="!", intents=intents)
        self.db = PriceDatabase()
        self.rate_limiter = RateLimiter()

    async def setup_hook(self):
        self.tree.copy_global_to(guild=discord.Object(id=ID_SERVIDOR))
        await self.tree.sync(guild=discord.Object(id=ID_SERVIDOR))
        self.tracker_loop.start()

    async def on_ready(self):
        print(f"✅ SISTEMA ONLINE: {self.user}")
        print(f"📊 Monitoreando canal: {CANAL_ID}")
        
        canal = self.get_channel(CANAL_ID)
        if isinstance(canal, discord.TextChannel):
            await canal.send(f"✅ **Bot Iniciado**\nBuscando ofertas con >{config['descuento_min']}% de descuento...")
            print("   > Mensaje de prueba enviado a Discord correctamente.")
        else:
            print(f"⚠️ [ERROR] No se encontró el canal {CANAL_ID} o no es un canal de texto. El bot no podrá enviar alertas.")

    @tasks.loop(seconds=60)
    async def tracker_loop(self):
        # Actualizar intervalo dinámicamente
        loop_task = cast(tasks.Loop, self.tracker_loop)
        if loop_task.seconds != config["intervalo"]:
            loop_task.change_interval(seconds=config["intervalo"])

        canal = self.get_channel(CANAL_ID)
        if not isinstance(canal, discord.TextChannel):
            print(f"⚠️ [ERROR] No se encontró el canal {CANAL_ID} o no es un canal de texto. Revisa el ID o permisos.")
            return

        if not self.rate_limiter.can_make_call():
            await asyncio.sleep(1)
            return

        self.rate_limiter.record_call()

        try:
            # Petición a Rolimons con aiohttp
            async with aiohttp.ClientSession() as session:
                headers = {'User-Agent': 'Mozilla/5.0'}
                async with session.get("https://www.rolimons.com/itemapi/itemdetails", headers=headers) as response:
                    data = await response.json()
                    items = data['items']
                    ts_actual = int(time.time())

            print(f"🔎 [{time.strftime('%H:%M:%S')}] Escaneando {len(items)} ítems...")
            alertas_enviadas = 0
            items_analizados = 0
            mejor_descuento_ciclo = 0
            mejor_item_nombre = "N/A"

            for item_id, info in items.items():
                # Info: [nombre, acronimo, rap, value, default_value, demanda, trend, is_projected...]
                nombre = info[0]
                rap = info[2]
                value = info[3]
                demanda = info[5]
                is_projected = info[7]

                # 1. FILTROS DE SEGURIDAD Y PREFERENCIAS
                if is_projected == 1 or rap <= 0 or demanda < config["demanda_min"]: continue
                
                # Definir precio de referencia (si no tiene 'value' usamos su RAP)
                precio_ref = value if value > 0 else rap
                if precio_ref > config["presupuesto_max"]: continue

                items_analizados += 1

                # 2. ACTUALIZAR HISTORIAL (7 DÍAS)
                self.db.add_price_point(item_id, rap)

                # 3. ANÁLISIS DE OPORTUNIDAD
                precios_semana = self.db.get_history(item_id, 7)
                precios_vals = [d['p'] for d in precios_semana]
                if len(precios_vals) < 2: continue
                
                precio_estable = np.mean(precios_vals)
                volatilidad = np.std(precios_vals) / precio_estable if precio_estable > 0 else 0
                descuento = ((precio_estable - rap) / precio_estable) * 100 if precio_estable > rap else 0
                
                # GANANCIA NETA: Consideramos vender al Precio Estable (menos el 30% de Roblox)
                ganancia_neta = (precio_estable * 0.70) - rap

                # Registro para consola (feedback visual)
                if descuento > mejor_descuento_ciclo:
                    mejor_descuento_ciclo = descuento
                    mejor_item_nombre = nombre

                # 4. DISPARO DE ALERTA
                if descuento >= config["descuento_min"] and ganancia_neta > 0:
                    prioridad = "alta" if descuento > 20 else "media" if descuento > 10 else "baja"
                    color = discord.Color.red() if prioridad == "alta" else discord.Color.orange() if prioridad == "media" else discord.Color.yellow()
                    
                    menciones = " ".join([f"<@{u}>" for u in USUARIOS])
                    
                    embed = discord.Embed(
                        title=f"🔥 SNIPE DETECTADO ({prioridad.upper()}): {nombre}",
                        url=f"https://www.roblox.com/catalog/{item_id}/",
                        color=color
                    )
                    embed.add_field(name="💰 Precio Ahora", value=f"**{rap:,} R$**", inline=True)
                    embed.add_field(name="🏛️ Valor Estable", value=f"{int(precio_estable):,} R$", inline=True)
                    embed.add_field(name="📉 Descuento", value=f"**{descuento:.1f}%**", inline=True)
                    embed.add_field(name="💸 Profit Neto", value=f"**+{int(ganancia_neta):,} R$**", inline=True)
                    embed.add_field(name="📊 Demanda", value=f"Nivel {demanda}", inline=True)
                    embed.add_field(name="📈 Volatilidad", value=f"{volatilidad:.2%}", inline=True)
                    embed.set_footer(text="Cálculo basado en promedio de 7 días, tax de Roblox y volatilidad.")
                    
                    await canal.send(content=f"🚨 {menciones} ¡Oportunidad encontrada!", embed=embed)
                    alertas_enviadas += 1

            print(f"   ℹ️  Items filtrados para análisis: {items_analizados}")
            print(f"   👀 Mejor oportunidad del ciclo: {mejor_item_nombre} ({mejor_descuento_ciclo:.2f}%)")

            if alertas_enviadas == 0:
                print("   > Ninguna oferta cumplió los criterios de alerta.")
            else:
                print(f"   > Se enviaron {alertas_enviadas} alertas.")

        except Exception as e:
            print(f"❌ Error crítico: {e}")

# --- COMANDOS SLASH ---

bot = SniperPro()

@bot.tree.command(name="configurar", description="Cambia los filtros del bot instantáneamente")
async def configurar(interaction: discord.Interaction, presupuesto: Optional[int] = None, descuento: Optional[int] = None, demanda: Optional[int] = None, segundos: Optional[int] = None):
    if presupuesto: config["presupuesto_max"] = presupuesto
    if descuento: config["descuento_min"] = descuento
    if demanda: config["demanda_min"] = demanda
    if segundos: config["intervalo"] = segundos
    
    embed = discord.Embed(title="⚙️ Configuración Actualizada", color=discord.Color.blue())
    for k, v in config.items(): embed.add_field(name=k, value=f"{v}", inline=True)
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="limpiar", description="Borra mensajes del canal")
async def limpiar(interaction: discord.Interaction, cantidad: int):
    if not isinstance(interaction.user, discord.Member) or not interaction.user.guild_permissions.manage_messages:
        return await interaction.response.send_message("Permisos insuficientes.", ephemeral=True)
    
    if not isinstance(interaction.channel, discord.TextChannel):
        return await interaction.response.send_message("Este comando solo puede usarse en canales de texto.", ephemeral=True)
        
    await interaction.response.defer(ephemeral=True)
    await interaction.channel.purge(limit=cantidad)
    await interaction.followup.send(f"Limpieza de {cantidad} mensajes completada.", ephemeral=True)

@bot.tree.command(name="analisis_semanal", description="Genera un reporte semanal de analíticas de precios")
async def analisis_semanal(interaction: discord.Interaction):
    await interaction.response.defer()
    
    items = bot.db.get_all_items()
    reportes = []
    
    for item_id in items[:10]:  # Limitar a 10 para no sobrecargar
        history = bot.db.get_history(item_id, 7)
        if len(history) < 7: continue
        
        precios = [d['p'] for d in history]
        avg_price = np.mean(precios)
        min_price = min(precios)
        max_price = max(precios)
        volatility = np.std(precios) / avg_price if avg_price > 0 else 0
        
        reportes.append({
            'id': item_id,
            'avg': avg_price,
            'min': min_price,
            'max': max_price,
            'vol': volatility
        })
    
    if not reportes:
        await interaction.followup.send("No hay suficientes datos para generar el reporte semanal.")
        return
    
    embed = discord.Embed(title="📊 Reporte Semanal de Analíticas", color=discord.Color.blue())
    for r in reportes[:5]:  # Top 5
        embed.add_field(
            name=f"Item {r['id']}",
            value=f"Promedio: {int(r['avg']):,} R$\nMín: {int(r['min']):,} | Máx: {int(r['max']):,}\nVolatilidad: {r['vol']:.2%}",
            inline=False
        )
    
    await interaction.followup.send(embed=embed)

if __name__ == "__main__":
    if not TOKEN_BOT:
        print("❌ ERROR DE SEGURIDAD: No se encontró el token.")
        print("   > Crea un archivo .env y añade: DISCORD_TOKEN=tu_token_aqui")
        exit()
    bot.run(TOKEN_BOT)