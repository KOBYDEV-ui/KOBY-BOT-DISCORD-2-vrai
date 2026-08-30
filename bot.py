import os
import sqlite3
import threading
import discord
from discord.ext import commands
from fastapi import FastAPI, Query
import uvicorn

# --- CONFIGURATION DE L'API WEB (POUR LE SCRIPT DE JEU) ---
app = FastAPI()

# Le script protégé final qui sera envoyé au jeu si la clé est valide
SECRET_SCRIPT = '''
print("Script exécuté avec succès via ton système maison !")
-- Mets ton vrai code de script ici --
'''.strip()

def get_db():
    return sqlite3.connect("database.db", check_same_thread=False)

# Initialisation de la base de données
def init_db():
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS keys (
            key TEXT PRIMARY KEY,
            status TEXT DEFAULT 'unused',
            discord_id TEXT DEFAULT NULL,
            hwid TEXT DEFAULT NULL
        )
    """)
    conn.commit()
    conn.close()

init_db()

# Route Web API (Ton script Lua appellera cette URL)
@app.get("/api/get-script")
def api_get_script(key: str = Query(...), hwid: str = Query(...)):
    conn = get_db()
    cursor = conn.cursor()
    
    cursor.execute("SELECT status, hwid FROM keys WHERE key = ?", (key,))
    row = cursor.fetchone()
    
    if not row:
        conn.close()
        return {"success": False, "message": "Clé invalide ou introuvable."}
        
    status, db_hwid = row
    
    if status != "used":
        conn.close()
        return {"success": False, "message": "Cette clé n'a pas encore été activée sur Discord."}
        
    # Vérification et verrouillage du HWID (Anti-leak)
    if db_hwid is None:
        cursor.execute("UPDATE keys SET hwid = ? WHERE key = ?", (hwid, key))
        conn.commit()
    elif db_hwid != hwid:
        conn.close()
        return {"success": False, "message": "HWID invalide ! Cette clé est liée à un autre PC."}
        
    conn.close()
    return {"success": True, "script": SECRET_SCRIPT}

def run_fastapi():
    port = int(os.getenv("PORT", 8080))
    uvicorn.run(app, host="0.0.0.0", port=port)


# --- CONFIGURATION DU BOT DISCORD ---
intents = discord.Intents.all()
bot = commands.Bot(command_prefix='/', intents=intents)
M_COLOR = discord.Color.from_rgb(244, 197, 56)

class RedeemModal(discord.ui.Modal, title="Redeem Key"):
    key_input = discord.ui.TextInput(label="Entre ta clé", placeholder="Colle ta clé ici...", required=True)

    async def on_submit(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        user_id = str(interaction.user.id)
        key = self.key_input.value.strip()
        
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("SELECT status, discord_id FROM keys WHERE key = ?", (key,))
        row = cursor.fetchone()
        
        if not row:
            conn.close()
            await interaction.followup.send("❌ Cette clé n'existe pas.", ephemeral=True)
            return
            
        status, bound_user = row
        if status == "used" and bound_user != user_id:
            conn.close()
            await interaction.followup.send("❌ Cette clé est déjà utilisée par un autre utilisateur.", ephemeral=True)
            return
            
        cursor.execute("UPDATE keys SET status = 'used', discord_id = ? WHERE key = ?", (user_id, key))
        conn.commit()
        conn.close()
        
        await interaction.followup.send(f"✅ Clé `{key}` activée et liée à ton compte avec succès !", ephemeral=True)

class WhitelistView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Redeem Key", style=discord.ButtonStyle.success, custom_id="custom_redeem")
    async def redeem(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.send_modal(RedeemModal())

    @discord.ui.button(label="Reset Hwid", style=discord.ButtonStyle.danger, custom_id="custom_reset")
    async def reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.defer(ephemeral=True)
        user_id = str(interaction.user.id)
        
        conn = get_db()
        cursor = conn.cursor()
        cursor.execute("UPDATE keys SET hwid = NULL WHERE discord_id = ?", (user_id,))
        conn.commit()
        conn.close()
        
        await interaction.followup.send("🔄 Ton HWID a été réinitialisé avec succès !", ephemeral=True)

@bot.event
async def on_ready():
    print(f"Bot connecté : {bot.user}")
    await bot.tree.sync()
    bot.add_view(WhitelistView())

@bot.tree.command(name="panel", description="Affiche le panneau de whitelist")
async def panel(interaction: discord.Interaction):
    embed = discord.Embed(
        title="Panel de Whitelist",
        description="Utilise les boutons ci-dessous pour gérer ta clé.",
        color=M_COLOR
    )
    await interaction.response.send_message(embed=embed, view=WhitelistView())

@bot.tree.command(name="genkey", description="Générer une clé (Admin)")
async def genkey(interaction: discord.Interaction, key_name: str):
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("INSERT INTO keys (key) VALUES (?)", (key_name,))
        conn.commit()
        success = True
    except sqlite3.IntegrityError:
        success = False
    conn.close()
    
    if success:
        await interaction.response.send_message(f"✅ Clé générée avec succès : `{key_name}`", ephemeral=True)
    else:
        await interaction.response.send_message("❌ Cette clé existe déjà.", ephemeral=True)


# --- LANCEMENT SIMULTANÉ (WEB API + BOT DISCORD) ---
if __name__ == "__main__":
    # Lance l'API Web en arrière-plan
    threading.Thread(target=run_fastapi, daemon=True).start()
    
    # Lance le bot Discord en principal
    TOKEN = os.getenv("TOKEN")
    if TOKEN:
        bot.run(TOKEN)
    else:
        print("Erreur : Le Token Discord est manquant dans les variables d'environnement.")
  
