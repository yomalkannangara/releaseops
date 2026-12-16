import webbrowser
from .config import CFG

def main():
    if not CFG.discord_app:
        print('Set DISCORD_APPLICATION_ID in .env (same DOD Setup Helper application).')
        return
    url=f'https://discord.com/oauth2/authorize?client_id={CFG.discord_app}&scope=bot%20applications.commands&permissions=68608&guild_id={CFG.discord_guild}&disable_guild_select=true'
    print('Open this link to install/update the existing bot with commands and scoped permissions:\n'+url)
    webbrowser.open(url)

if __name__=='__main__':main()
